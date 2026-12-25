"""Moteur de masque IA (SAM 2) - processus permanent piloté par l'application.

Protocole : une commande JSON par ligne sur stdin, réponses sur stdout en
lignes préfixées par "@" (JSON). Commandes :
  charger   {segments, dossier}          -> décode les clips en images allégées
                                            segments : [{video, debut, nb}, ...] mis
                                            bout à bout (sans video = images noires)
  apercu    {frame, points}              -> masque instantané sur une image
  propager  {frame, points, sortie}      -> suit le sujet sur tout le clip et
                                            écrit détourage (alpha) + cache N&B
Pendant le travail, des lignes {progres, etape, image, vue} donnent l'image en cours et
une vue à afficher (fichier). Créer le fichier "annuler" dans le dossier arrête le travail.
Points : [[x, y, 1 = garder / 0 = exclure], ...] et boite [x0, y0, x1, y1] (optionnelle),
en pixels de l'image d'origine.

Si une clé fal.ai est enregistrée dans .env (bouton Paramètres), SAM 2 tourne sur l'API
fal.ai au lieu de la carte graphique. La clé est relue à chaque commande.
"""
import base64
import io
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
from fractions import Fraction

import av
import numpy as np
import torch
from PIL import Image, ImageFilter

MODELE = "facebook/sam2.1-hiera-base-plus"
LARGEUR_PROXY = 960   # images envoyées à SAM 2 (il travaille en 1024 de toute façon)
PAQUET = 120          # images par paquet de propagation (limite la mémoire)
# bfloat16 : RTX 30 et plus récentes ; float16 sur les cartes plus anciennes
TYPE = torch.bfloat16 if torch.cuda.is_available() and torch.cuda.is_bf16_supported() else torch.float16


def dire(**kw):
    print("@" + json.dumps(kw, ensure_ascii=False), flush=True)


ENV = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")


def cle_api():
    """Clé fal.ai lue dans .env (vide = mode local)."""
    if os.path.exists(ENV):
        with open(ENV, encoding="utf-8") as f:
            for ligne in f:
                k, _, v = ligne.partition("=")
                if k.strip() == "FAL_KEY":
                    return v.strip().strip('"')
    return ""


def http(url, cle, corps=None, methode=None, entetes=None):
    """Appel fal.ai : JSON en entrée / sortie (ou octets bruts si corps est déjà des octets)."""
    h = {"Authorization": f"Key {cle}"} if cle else {}
    if isinstance(corps, (dict, list)):
        corps = json.dumps(corps).encode()
        h["Content-Type"] = "application/json"
    h.update(entetes or {})
    req = urllib.request.Request(url, data=corps, headers=h, method=methode)
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            donnees = r.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"API fal.ai ({e.code}) : {e.read().decode('utf-8', 'replace')[:300]}") from None
    try:
        return json.loads(donnees)
    except ValueError:
        return donnees


def prompts_api(pts, lab, b, frame=None):
    """Points / cadre (coordonnées des images allégées) -> format fal.ai."""
    f = {} if frame is None else {"frame_index": frame}
    d = {"prompts": [dict(x=int(p[0]), y=int(p[1]), label=int(l), **f) for p, l in zip(pts, lab)]
         if pts is not None else []}
    if b is not None:
        d["box_prompts"] = [dict(x_min=int(b[0]), y_min=int(b[1]), x_max=int(b[2]), y_max=int(b[3]), **f)]
    return d


def masque_depuis(img):
    """Image de masque renvoyée par l'API (blanc ou couleur sur noir) -> 0/255."""
    return ((np.asarray(img.convert("RGB")).max(axis=2) > 127) * 255).astype(np.uint8)


# Gris de l'image -> nuances de rubis (une table par couche : bien plus rapide que numpy)
FILM = [[round(c * (0.10 + 0.60 * v / 255)) for v in range(256)] for c in (214, 58, 50)]


def pellicule(img, m):
    """Vue « film de masquage » : sujet intact, reste sous un film rouge rubis, contour clair."""
    masque = Image.fromarray((m * 255).astype(np.uint8))
    gris = img.convert("L")
    vue = Image.composite(img, Image.merge("RGB", [gris.point(t) for t in FILM]), masque)
    vue.paste((255, 236, 230), mask=masque.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v else 0))
    return vue


def damier(w, h, pas=16):
    """Fond en damier gris : la transparence du sujet détouré."""
    y, x = np.indices((h, w)) // pas
    return Image.fromarray(np.where((x + y) % 2, 58, 46).astype(np.uint8)).convert("RGB")


class Annule(Exception):
    pass


class Moteur:
    def __init__(self):
        self.derniere_vue = 0
        self._modeles = None
        self.clip = None
        if not cle_api():
            self.modeles()  # mode local : chargé dès le départ, comme avant

    def modeles(self):
        """SAM 2 local, chargé seulement quand on en a besoin (inutile en mode API)."""
        if self._modeles is None:
            from sam2.sam2_image_predictor import SAM2ImagePredictor
            from sam2.sam2_video_predictor import SAM2VideoPredictor
            dire(etat="chargement du modèle")
            self._modeles = (SAM2ImagePredictor.from_pretrained(MODELE),
                             SAM2VideoPredictor.from_pretrained(MODELE))
        return self._modeles

    @property
    def image(self):
        return self.modeles()[0]

    @property
    def video(self):
        return self.modeles()[1]

    # -- progression visible -------------------------------------------------------
    def verifier_annulation(self):
        if os.path.exists(os.path.join(self.clip["dossier"], "annuler")):
            raise Annule("annulé")

    def montrer(self, etape, progres, image, vue=None, delai=0.1):
        """Annonce l'image en cours, au plus toutes les `delai` s. vue : fonction -> image PIL."""
        self.verifier_annulation()
        if time.time() - self.derniere_vue < delai:
            return
        chemin = None
        if vue:
            chemin = os.path.join(self.clip["dossier"], "vues", f"{image:05d}.jpg")
            vue().save(chemin, quality=85)
        dire(progres=progres, etape=etape, image=image, vue=chemin)
        self.derniere_vue = time.time()

    # -- lecture du clip --------------------------------------------------------
    @staticmethod
    def fps_de(video):
        with av.open(video) as conteneur:
            flux = conteneur.streams.video[0]
            return flux.average_rate or flux.guessed_rate or Fraction(25)

    @staticmethod
    def lire(video, fps, debut, nb):
        """Images [debut, debut + nb) d'un fichier, en pleine résolution (PIL RGB)."""
        with av.open(video) as conteneur:
            flux = conteneur.streams.video[0]
            flux.thread_type = "AUTO"
            conteneur.seek(int(debut / fps / flux.time_base), stream=flux, backward=True)
            rendu = 0
            for image in conteneur.decode(flux):
                idx = round(image.time * fps) if image.time is not None else None
                if idx is not None and idx < debut:
                    continue
                yield image.to_image()
                rendu += 1
                if rendu >= nb:
                    return

    def images(self):
        """Toutes les images des segments bout à bout, à la taille du 1er clip.
        Renvoie (image, vide) : vide = trou entre deux clips (image noire)."""
        c = self.clip
        for seg in c["segments"]:
            rendu = 0
            if seg.get("video"):
                for img in self.lire(seg["video"], seg["fps"], seg["debut"], seg["nb"]):
                    if img.size != (c["w"], c["h"]):
                        img = img.resize((c["w"], c["h"]), Image.BILINEAR)
                    yield img, False
                    rendu += 1
            # trou, ou fichier plus court que prévu : on complète en noir pour rester calé
            while rendu < seg["nb"]:
                yield Image.new("RGB", (c["w"], c["h"])), True
                rendu += 1

    def charger(self, segments, dossier):
        segments = [dict(s, debut=int(s.get("debut", 0)), nb=int(s["nb"])) for s in segments]
        fps = None
        for seg in segments:
            if seg.get("video"):
                f = self.fps_de(seg["video"])
                seg["fps"] = float(f)
                fps = fps or f
        if fps is None:
            raise ValueError("Aucun fichier vidéo dans la sélection")
        premier = next(s for s in segments if s.get("video"))
        nb = sum(s["nb"] for s in segments)
        self.clip = {"video": premier["video"], "segments": segments, "nb": nb,
                     "fps": float(fps), "fps_frac": fps, "dossier": dossier}
        # taille de référence : la 1re image du 1er clip réel
        img0 = next(self.lire(premier["video"], premier["fps"], premier["debut"], 1))
        self.clip["w"], self.clip["h"] = img0.size
        self.clip["pw"] = LARGEUR_PROXY
        self.clip["ph"] = round(img0.size[1] * LARGEUR_PROXY / img0.size[0] / 2) * 2
        proxy = os.path.join(dossier, "proxy")
        shutil.rmtree(proxy, ignore_errors=True)
        os.makedirs(proxy)
        for d in ("vues", "rendu"):
            os.makedirs(os.path.join(dossier, d), exist_ok=True)
        dire(clip=dict(n=nb, w=self.clip["w"], h=self.clip["h"], proxy=proxy))
        n = 0
        for i, (img, _trou) in enumerate(self.images()):
            img.resize((self.clip["pw"], self.clip["ph"]), Image.BILINEAR).save(
                os.path.join(proxy, f"{i:05d}.jpg"), quality=92)
            n = i + 1
            self.montrer("chargement", round(100 * n / max(1, nb)), i, delai=0.06)
        self.clip["nb"] = n
        return {"n": n, "w": self.clip["w"], "h": self.clip["h"], "proxy": proxy}

    def proxy(self, i):
        return os.path.join(self.clip["dossier"], "proxy", f"{i:05d}.jpg")

    def points_proxy(self, points, boite=None):
        """Points et cadre (pixels d'origine) -> coordonnées des images allégées.
        Renvoie None à la place des points s'il n'y en a pas (cadre seul)."""
        e = self.clip["pw"] / self.clip["w"]
        pts = lab = None
        if points:
            pts = np.array([[p[0] * e, p[1] * e] for p in points], dtype=np.float32)
            lab = np.array([int(p[2]) for p in points], dtype=np.int32)
        b = np.array([v * e for v in boite], dtype=np.float32) if boite else None
        return pts, lab, b

    # -- aperçu sur une image ------------------------------------------------------
    def apercu(self, frame, points, boite=None):
        img = Image.open(self.proxy(frame)).convert("RGB")
        pts, lab, b = self.points_proxy(points, boite)
        cle = cle_api()
        if cle:
            with open(self.proxy(frame), "rb") as f:
                uri = "data:image/jpeg;base64," + base64.b64encode(f.read()).decode()
            rep = http("https://fal.run/fal-ai/sam2/image", cle,
                       dict(image_url=uri, sync_mode=True, **prompts_api(pts, lab, b)))
            m = masque_depuis(self.telecharger(rep["image"]["url"]).resize(img.size)) > 0
        else:
            with torch.inference_mode(), torch.autocast("cuda", dtype=TYPE):
                self.image.set_image(np.array(img))
                masques, scores, _ = self.image.predict(point_coords=pts, point_labels=lab,
                                                        box=b, multimask_output=False)
            m = masques[0] > 0.5
        sortie = os.path.join(self.clip["dossier"], "apercu.png")
        pellicule(img, m).save(sortie)
        return {"image": sortie}

    # -- API fal.ai ----------------------------------------------------------------
    @staticmethod
    def telecharger(url):
        """URL ou data URI -> image PIL."""
        if url.startswith("data:"):
            donnees = base64.b64decode(url.split(",", 1)[1])
        else:
            with urllib.request.urlopen(url, timeout=600) as r:
                donnees = r.read()
        return Image.open(io.BytesIO(donnees))

    def envoyer_fichier(self, chemin, cle, type_mime):
        """Dépose un fichier sur le stockage fal.ai et renvoie son URL."""
        init = http("https://rest.alpha.fal.ai/storage/upload/initiate?storage_type=fal-cdn-v3", cle,
                    {"file_name": os.path.basename(chemin), "content_type": type_mime})
        with open(chemin, "rb") as f:
            http(init["upload_url"], None, f.read(), "PUT", {"Content-Type": type_mime})
        return init["file_url"]

    def segmenter_api(self, frame, pts, lab, b, cle, resultats):
        """Suivi du sujet par l'API : envoie le clip allégé (MP4), récupère la vidéo du masque."""
        c = self.clip
        mp4 = os.path.join(c["dossier"], "proxy_api.mp4")
        with av.open(mp4, "w") as cont:
            flux = cont.add_stream("libx264", rate=c["fps_frac"])
            flux.width, flux.height, flux.pix_fmt = c["pw"], c["ph"], "yuv420p"
            flux.options = {"crf": "18"}
            for i in range(c["nb"]):
                vf = av.VideoFrame.from_image(Image.open(self.proxy(i)).convert("RGB"))
                for paquet in flux.encode(vf):
                    cont.mux(paquet)
            for paquet in flux.encode():
                cont.mux(paquet)
        dire(progres=5, etape="envoi")
        url = self.envoyer_fichier(mp4, cle, "video/mp4")
        file_attente = http("https://queue.fal.run/fal-ai/sam2/video", cle,
                            dict(video_url=url, **prompts_api(pts, lab, b, frame)))
        attente = 10
        while True:  # file d'attente fal.ai : on interroge jusqu'à la fin
            etat = http(file_attente["status_url"], cle)
            if etat.get("status") == "COMPLETED":
                break
            self.verifier_annulation()
            dire(progres=min(70, attente), etape="suivi (API)")
            attente += 2
            time.sleep(2)
        rep = http(file_attente["response_url"], cle)
        if "video" not in rep:
            raise RuntimeError(f"Réponse inattendue de fal.ai : {str(rep)[:300]}")
        sortie = os.path.join(c["dossier"], "masque_api.mp4")
        with urllib.request.urlopen(rep["video"]["url"], timeout=600) as r, open(sortie, "wb") as f:
            shutil.copyfileobj(r, f)
        with av.open(sortie) as cont:
            for i, image in enumerate(cont.decode(video=0)):
                if i >= c["nb"]:
                    break
                img = image.to_image().resize((c["pw"], c["ph"]), Image.NEAREST)
                resultats[i] = m = masque_depuis(img)
                self.montrer("suivi", round(100 * (i + 1) / c["nb"]), i, lambda: pellicule(
                    Image.open(self.proxy(i)).convert("RGB"), m > 127))

    # -- propagation sur tout le clip -------------------------------------------
    def segmenter(self, ordre, pts, lab, b, resultats, total, fait):
        """Propage dans l'ordre donné (avant ou arrière) par paquets.
        Chaque paquet repart du masque de la dernière image du précédent."""
        dossier = os.path.join(self.clip["dossier"], "paquet")
        masque_prec = None
        debut = 0
        while debut < len(ordre):
            morceau = ordre[debut:debut + PAQUET]
            shutil.rmtree(dossier, ignore_errors=True)
            os.makedirs(dossier)
            for j, g in enumerate(morceau):
                cible = os.path.join(dossier, f"{j:05d}.jpg")
                try:
                    os.link(self.proxy(g), cible)
                except OSError:
                    shutil.copy(self.proxy(g), cible)
            with torch.inference_mode(), torch.autocast("cuda", dtype=TYPE):
                etat = self.video.init_state(video_path=dossier, offload_video_to_cpu=True)
                if masque_prec is None:
                    self.video.add_new_points_or_box(etat, frame_idx=0, obj_id=1,
                                                     points=pts, labels=lab, box=b)
                else:
                    self.video.add_new_mask(etat, frame_idx=0, obj_id=1, mask=masque_prec)
                for j, _ids, logits in self.video.propagate_in_video(etat):
                    l = logits[0, 0].float()
                    proba = torch.sigmoid(l).mul(255).byte().cpu().numpy()
                    resultats[morceau[j]] = proba
                    if j == len(morceau) - 1:
                        masque_prec = (l > 0).cpu().numpy()
                    fait[0] += 1
                    g = morceau[j]
                    self.montrer("suivi", round(100 * fait[0] / total), g, lambda: pellicule(
                        Image.open(self.proxy(g)).convert("RGB"), proba > 127))
                self.video.reset_state(etat)
                del etat
            torch.cuda.empty_cache()
            if debut + PAQUET >= len(ordre):
                break
            debut += PAQUET - 1  # la dernière image sert de départ au paquet suivant

    def propager(self, frame, points, sortie, boite=None):
        c = self.clip
        pts, lab, b = self.points_proxy(points, boite)
        resultats = {}
        cle = cle_api()
        if cle:
            self.segmenter_api(frame, pts, lab, b, cle, resultats)
        else:
            # avant + arrière ; chaque paquet suivant refait 1 image
            total = sum(n + (n - 2) // (PAQUET - 1) for n in (c["nb"] - frame, frame + 1) if n > 1) or 1
            fait = [0]
            self.segmenter(list(range(frame, c["nb"])), pts, lab, b, resultats, total, fait)
            if frame > 0:
                self.segmenter(list(range(frame, -1, -1)), pts, lab, b, resultats, total, fait)

        # Écriture pleine résolution : détourage ProRes 4444 (alpha) + cache N&B ProRes 422
        os.makedirs(sortie, exist_ok=True)
        nom = os.path.splitext(os.path.basename(c["video"]))[0]
        if len({s.get("video") for s in c["segments"] if s.get("video")}) > 1:
            nom += "_multi"  # plusieurs clips réunis dans un seul masque
        f_detour = os.path.join(sortie, f"{nom}_detourage.mov")
        f_cache = os.path.join(sortie, f"{nom}_cache.mov")
        w, h = c["w"] - c["w"] % 2, c["h"] - c["h"] % 2
        sorties = []
        for chemin, profil, fmt in ((f_detour, "4", "yuva444p10le"), (f_cache, "2", "yuv422p10le")):
            cont = av.open(chemin, "w")
            flux = cont.add_stream("prores_ks", rate=c["fps_frac"])
            flux.width, flux.height, flux.pix_fmt = w, h, fmt
            flux.options = {"profile": profil, "vendor": "apl0"}
            sorties.append((cont, flux, fmt))
        vide = np.zeros((c["ph"], c["pw"]), np.uint8)
        try:
            self.ecrire(sorties, resultats, vide, w, h)
        except Annule:
            for (cont, _flux, _fmt), chemin in zip(sorties, (f_detour, f_cache)):
                cont.close()
                os.remove(chemin)  # fichier incomplet
            raise
        return {"detourage": f_detour, "cache": f_cache, "n": c["nb"],
                "rendu": os.path.join(c["dossier"], "rendu")}

    def ecrire(self, sorties, resultats, vide, w, h):
        """Écrit les deux vidéos ; garde chaque image détourée dans rendu/ pour la relecture."""
        c = self.clip
        fond = damier(c["pw"], c["ph"])
        for i, (img, trou) in enumerate(self.images()):
            img = img.crop((0, 0, w, h))
            # dans un trou entre deux clips : rien à garder
            alpha = Image.fromarray(vide if trou else resultats.get(i, vide)).resize((w, h), Image.BILINEAR)
            alpha = alpha.filter(ImageFilter.GaussianBlur(0.8))
            rgba = img.copy()
            rgba.putalpha(alpha)
            cache = Image.merge("RGB", (alpha, alpha, alpha))
            for (cont, flux, fmt), image in zip(sorties, (rgba, cache)):
                # from_ndarray : from_image convertirait le RGBA en RVB (perte de l'alpha)
                vf = av.VideoFrame.from_ndarray(np.asarray(image),
                                                format="rgba" if image.mode == "RGBA" else "rgb24")
                vf = vf.reformat(format=fmt)
                for paquet in flux.encode(vf):
                    cont.mux(paquet)
            vue = os.path.join(c["dossier"], "rendu", f"{i:05d}.jpg")
            masque = Image.fromarray(vide if trou else resultats.get(i, vide))
            Image.composite(Image.open(self.proxy(i)).convert("RGB"), fond, masque).save(vue, quality=85)
            self.verifier_annulation()
            if time.time() - self.derniere_vue > 0.1:
                dire(progres=round(100 * (i + 1) / max(1, c["nb"])), etape="écriture", image=i, vue=vue)
                self.derniere_vue = time.time()
        for cont, flux, _ in sorties:
            for paquet in flux.encode():
                cont.mux(paquet)
            cont.close()


def main():
    # UTF-8 quel que soit le lanceur (sinon cp1252 sous Windows : accents illisibles)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdin.reconfigure(encoding="utf-8")
    moteur = Moteur()
    dire(etat="pret")
    for ligne in sys.stdin:
        if not ligne.strip():
            continue
        req = json.loads(ligne)
        cmd = req.pop("cmd")
        try:
            dire(ok=True, cmd=cmd, **getattr(moteur, cmd)(**req))
        except Annule:
            dire(ok=False, cmd=cmd, annule=True, erreur="annulé")
        except Exception as e:  # on renvoie l'erreur sans tuer le moteur
            dire(ok=False, cmd=cmd, erreur=f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
