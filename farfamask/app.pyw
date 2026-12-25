"""farfamask - masque IA pour DaVinci Resolve gratuit (SAM 2)."""
import json
import os
import queue
import subprocess
import sys
import threading
import time

DOSSIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, DOSSIER)

import customtkinter as ctk

import interface as ui
from scene import Pellicule, Scene, ouvrir

PYTHON = os.path.join(DOSSIER, "venv", "Scripts", "python.exe")
MOTEUR = os.path.join(DOSSIER, "mask.py")
TRAVAIL = os.path.join(DOSSIER, "work")
ETAPES = {"chargement": "Lecture du clip", "envoi": "Envoi du clip à fal.ai",
          "suivi": "Suivi du sujet", "suivi (API)": "Suivi du sujet chez fal.ai",
          "écriture": "Export du détourage"}


class Annule(Exception):
    pass


class MoteurMasque:
    """Processus SAM 2 permanent (garde le modèle en mémoire graphique)."""

    def __init__(self, sur_progres):
        os.makedirs(TRAVAIL, exist_ok=True)
        self.sur_progres = sur_progres
        self.reponses = queue.Queue()
        self.journal = open(os.path.join(TRAVAIL, "masque_journal.txt"), "w", encoding="utf-8")
        env = dict(os.environ, HF_HUB_DISABLE_SYMLINKS_WARNING="1", PYTHONIOENCODING="utf-8")
        self.p = subprocess.Popen(
            [PYTHON, MOTEUR], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self.journal, text=True, encoding="utf-8", errors="replace", env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.pret = threading.Event()
        threading.Thread(target=self._lire, daemon=True).start()

    def _lire(self):
        for ligne in self.p.stdout:
            if not ligne.startswith("@"):
                continue
            d = json.loads(ligne[1:])
            if d.get("etat") == "pret":
                self.pret.set()
            elif "ok" in d:
                self.reponses.put(d)
            else:
                self.sur_progres(d)
        self.reponses.put({"ok": False, "erreur": "le moteur s'est arrêté (voir work/masque_journal.txt)"})
        self.pret.set()

    def vivant(self):
        return self.p.poll() is None

    def requete(self, cmd, **kw):
        self.pret.wait()
        if not self.vivant():
            raise RuntimeError("le moteur ne tourne pas (voir work/masque_journal.txt)")
        self.p.stdin.write(json.dumps({"cmd": cmd, **kw}) + "\n")
        self.p.stdin.flush()
        d = self.reponses.get()
        if d.get("annule"):
            raise Annule
        if not d.get("ok"):
            raise RuntimeError(d.get("erreur", "erreur inconnue"))
        return d


class App(ui.Fenetre):
    def __init__(self):
        super().__init__()
        self.moteur = None
        self.clip = None          # infos du clip DaVinci + dimensions
        self.dossier = None       # dossier de travail du clip en cours
        self.points = []          # [x, y, 1 garder / 0 exclure] en pixels d'origine
        self.boite = None         # cadre [x0, y0, x1, y1] en pixels d'origine
        self.image_k = 0
        self.rendu = None         # images détourées à relire une fois le masque fini
        self.lecture = None       # relecture automatique en cours
        self.apercu_en_cours = False
        self.poser = ctk.BooleanVar(value=True)
        self.entre_io = ctk.BooleanVar(value=False)

        # --- Pied : options et actions, ou suivi du travail --------------------------
        pied = ui.cadre(self, height=76)
        pied.pack(side="bottom", fill="x", padx=24, pady=(10, 18))
        pied.pack_propagate(False)
        self.suivi = ui.Suivi(pied)
        self.actions = ui.cadre(pied)
        self.actions.pack(side="right")
        self.suivi.pack(side="left", fill="both", expand=True, padx=(0, 20), pady=12)
        self.b_annuler = ui.bouton(self.actions, "Annuler", self.annuler, width=110, height=42)
        self.b_effacer = ui.bouton(self.actions, "Effacer la sélection", self.effacer, width=150, height=42)
        self.b_clip = ui.bouton(self.actions, "Changer de clip", self.recuperer, width=140, height=42)
        self.b_creer = ui.bouton(self.actions, "Créer le masque", self.lancer, principal=True, width=170)

        # --- Pellicule et légende --------------------------------------------------------
        ligne = ui.cadre(self)
        ligne.pack(side="bottom", fill="x", padx=24, pady=(6, 0))
        self.l_image = ctk.CTkLabel(ligne, text="", font=ui.police(13, titre=True), text_color=ui.DOUX)
        self.l_image.pack(side="left")
        self.l_aide = ctk.CTkLabel(ligne, text="", font=ui.police(13), text_color=ui.DOUX)
        self.l_aide.pack(side="right")
        self.pellicule = Pellicule(self, self.deplacer)
        self.pellicule.pack(side="bottom", fill="x", padx=24, pady=(10, 0))

        # --- Scène, et choix du clip quand elle est vide ----------------------------------
        self.scene = Scene(self, self.ajouter_point, self.encadrer)
        self.scene.pack(fill="both", expand=True, padx=24)
        self.accueil = ctk.CTkFrame(self.scene, fg_color="#0e0e0e", corner_radius=0)
        self.b_recuperer = ui.bouton(self.accueil, "Récupérer les clips", self.recuperer,
                                     principal=True, width=220)
        self.b_recuperer.pack(pady=(0, 20))
        ui.case(self.accueil, "Seulement entre les points I et O", self.entre_io).pack(anchor="w", pady=4)
        ui.case(self.accueil, "Poser le sujet détouré sur la timeline", self.poser).pack(anchor="w", pady=4)

        self.etat("accueil")

    # -- états de la fenêtre ----------------------------------------------------------------
    def etat(self, nom):
        """accueil, selection, travail ou fini : montre seulement ce qui sert."""
        self.etat_nom = nom
        self.occupe = nom == "travail"
        self.arreter_lecture()
        for b in (self.b_annuler, self.b_effacer, self.b_clip, self.b_creer):
            b.pack_forget()
        visibles = {"selection": (self.b_effacer, self.b_clip, self.b_creer),
                    "travail": (self.b_annuler,), "fini": (self.b_clip,)}.get(nom, ())
        for b in visibles:
            b.pack(side="left", padx=(8, 0))
        self.b_annuler.configure(state="normal")
        self.b_clip.configure(text="Autre clip" if nom == "fini" else "Changer de clip")
        self.scene.activer(nom in ("selection", "fini"))
        self.pellicule.actif = nom in ("selection", "fini")
        self.pellicule.configure(cursor="sb_h_double_arrow" if self.pellicule.actif else "")
        self.l_aide.configure(text={
            "selection": "Clic : garder   ·   Glisser : encadrer   ·   Clic droit : exclure",
            "fini": "Clique sur l'image pour corriger la sélection"}.get(nom, ""))
        if nom == "accueil":
            self.clip = None
            self.l_image.configure(text="")
            self.pellicule.n = 0
            self.pellicule.dessiner()
            self.accueil.place(relx=0.5, rely=0.5, y=28, anchor="n")
            self.pont_change()
        else:
            self.accueil.place_forget()

    def pont_change(self):
        if self.etat_nom != "accueil":
            return
        if self.relie is False:
            self.scene.vider("Ouvre DaVinci pour commencer",
                             "Puis, dans DaVinci : Espace de travail > Scripts > farfamask")
        else:
            self.scene.vider("Quel sujet veux-tu détourer ?",
                             "Sélectionne un ou plusieurs clips sur la timeline de DaVinci. "
                             "Ils formeront un seul masque.")
        self.b_recuperer.configure(state="disabled" if self.relie is False else "normal",
                                   fg_color=ui.CHAMP if self.relie is False else ui.ACCENT)

    def erreur(self, e, retour):
        self.etat(retour)
        self.suivi.dire("Ça n'a pas marché", str(e), ui.ERREUR)

    # -- progression envoyée par le moteur --------------------------------------------------
    def progres(self, d):
        self.ui(self._progres, d)

    def _progres(self, d):
        if self.etat_nom != "travail":
            return  # message arrivé après une annulation
        if "clip" in d:
            c = d["clip"]
            self.proxy = c["proxy"]
            self.scene.taille = (c["w"], c["h"])
            self.pellicule.commencer(c["n"])
        elif "etat" in d:
            self.suivi.dire("Préparation de l'IA", "Le tout premier lancement télécharge le modèle (320 Mo).")
        elif "progres" in d:
            etape, i = d["etape"], d.get("image")
            if etape != self.etape_vue:
                if etape != "chargement" and not etape.endswith("(API)"):
                    self.pellicule.passe(gris=etape == "suivi")
                self.etape_vue = etape
            detail = ""
            if i is not None:
                chemin = d.get("vue") or os.path.join(self.proxy, f"{i:05d}.jpg")
                self.scene.montrer(chemin)
                self.pellicule.avancer(i, self.scene.img)
                detail = f"Image {i + 1} sur {self.pellicule.n}"
            self.suivi.avancer(ETAPES.get(etape, etape), d["progres"] / 100, detail)

    def travailler(self, f):
        self.etape_vue = None
        self.etat("travail")
        self.l_image.configure(text="")
        self.fond(f)

    def annuler(self):
        self.b_annuler.configure(state="disabled")
        self.suivi.dire("Annulation…")
        if self.dossier:
            open(os.path.join(self.dossier, "annuler"), "w").close()

    def permettre_annulation(self, oui):
        self.ui(self.b_annuler.configure, state="normal" if oui else "disabled")

    # -- 1. récupérer le clip -------------------------------------------------------------------
    def recuperer(self):
        self.dossier = None
        self.scene.vider("", "")
        self.pellicule.n = 0
        self.pellicule.dessiner()
        self.travailler(self._recuperer)
        self.suivi.dire("Lecture de la sélection dans DaVinci…")
        self.b_annuler.configure(state="disabled")

    def _recuperer(self):
        import bridge
        try:
            info = bridge.envoyer("clip_courant", range="inout" if self.entre_io.get() else "all")
            if self.moteur is None or not self.moteur.vivant():
                self.ui(self.suivi.dire, "Démarrage de l'IA…", "Quelques secondes la première fois.")
                self.moteur = MoteurMasque(self.progres)
            self.dossier = os.path.join(TRAVAIL, f"masque_{int(time.time())}")
            os.makedirs(self.dossier, exist_ok=True)
            self.permettre_annulation(True)
            # clips sélectionnés mis bout à bout (sans fichier = trou entre deux clips)
            segments = []
            for i in range(1, int(info["nb_segments"]) + 1):
                k = f"seg{i}_"
                seg = {"nb": int(info[k + "duree"])}
                if info.get(k + "fichier"):
                    seg.update(video=info[k + "fichier"], debut=int(info[k + "source_debut"]))
                segments.append(seg)
            res = self.moteur.requete("charger", segments=segments, dossier=self.dossier)
            info.update(n=res["n"], w=res["w"], h=res["h"], proxy=res["proxy"])
            self.ui(self._clip_pret, info)
        except Annule:
            self.ui(self.etat, "accueil")
            self.ui(self.suivi.dire, "")
        except Exception as e:
            self.ui(self.erreur, e, "accueil")

    def _clip_pret(self, info):
        self.clip = info
        self.rendu = None
        self.pellicule.terminer_passe()
        self.vers_selection(min(max(0, int(float(info.get("tete", 0)))), info["n"] - 1))
        nb = int(info.get("nb_clips", 1))
        nom = info["nom"] if nb == 1 else f"{nb} clips réunis"
        if info.get("origine") == "tête de lecture":
            nom += " (clip sous la tête de lecture)"
        self.suivi.dire("Montre le sujet sur l'image", f"{nom}  ·  {info['w']} × {info['h']}")

    # -- 2. choisir le sujet ----------------------------------------------------------------------
    def vers_selection(self, k):
        self.points, self.boite, self.rendu = [], None, None
        self.etat("selection")
        self.aller(k)
        self.maj_creer()

    def aller(self, k):
        self.image_k = k
        dossier = self.rendu or self.clip["proxy"]
        self.scene.montrer(os.path.join(dossier, f"{k:05d}.jpg"), self.points, self.boite)
        self.pellicule.placer(k)
        self.l_image.configure(text=f"Image {k + 1} sur {self.clip['n']}")

    def deplacer(self, k):
        self.arreter_lecture()
        if k != self.image_k:
            if self.etat_nom == "selection":
                self.points, self.boite = [], None  # ils valent pour une image précise
                self.maj_creer()
            self.aller(k)

    def effacer(self):
        self.points, self.boite = [], None
        self.aller(self.image_k)
        self.maj_creer()

    def maj_creer(self):
        choisi = bool(self.boite) or any(p[2] for p in self.points)
        self.b_creer.configure(state="normal" if choisi else "disabled",
                               fg_color=ui.ACCENT if choisi else ui.CHAMP)
        self.b_effacer.configure(state="normal" if self.points or self.boite else "disabled")

    def ajouter_point(self, p):
        if self.etat_nom == "fini":
            self.vers_selection(self.image_k)
        self.points.append(p)
        self.selection_changee()

    def encadrer(self, boite):
        if self.etat_nom == "fini":
            self.vers_selection(self.image_k)
        self.boite = boite
        self.selection_changee()

    def selection_changee(self):
        self.aller(self.image_k)
        self.maj_creer()
        self.suivi.dire("Vérifie le contour, puis crée le masque",
                        "Tout ce qui est sous le film rouge sera retiré. "
                        "Clic gauche ou droit pour ajuster.")
        if not self.apercu_en_cours:
            self.apercu_en_cours = True
            self.fond(self._apercu)

    def _apercu(self):
        try:
            while True:
                pts, boite, k = list(self.points), self.boite, self.image_k
                if not pts and not boite:
                    break
                res = self.moteur.requete("apercu", frame=k, points=pts, boite=boite)
                if (pts, boite, k) == (self.points, self.boite, self.image_k):
                    self.ui(self._montrer_apercu, res["image"], pts, boite, k)
                    break
        except Exception as e:
            self.ui(self.suivi.dire, "L'aperçu n'a pas marché", str(e), ui.ERREUR)
        self.apercu_en_cours = False

    def _montrer_apercu(self, chemin, pts, boite, k):
        if self.etat_nom == "selection" and (pts, boite, k) == (self.points, self.boite, self.image_k):
            self.scene.montrer(chemin, pts, boite)

    # -- 3. suivre le sujet, exporter, renvoyer dans DaVinci -----------------------------------------
    def lancer(self):
        annulation = os.path.join(self.dossier, "annuler")
        if os.path.exists(annulation):
            os.remove(annulation)
        self.travailler(self._suivre)
        self.suivi.dire("Suivi du sujet", "Démarrage…")

    def _suivre(self):
        import bridge
        c = self.clip
        res = None
        try:
            res = self.moteur.requete("propager", frame=self.image_k, points=self.points,
                                      boite=self.boite, sortie=os.path.join(self.dossier, "sortie"))
            self.permettre_annulation(False)
            self.ui(self.pellicule.terminer_passe)
            self.ui(self.suivi.dire, "Envoi dans DaVinci…")
            r = bridge.envoyer("add_mask", timeout=300, detourage=res["detourage"],
                               cache=res["cache"], n=str(res["n"]), debut=c["debut"],
                               poser="1" if self.poser.get() else "0")
            detail = "Détourage et cache sont dans le chutier « Masques IA »."
            if r.get("pose") == "true":
                detail = f"Le sujet est posé sur la piste vidéo {r.get('piste')}. " + detail
            self.ui(self._fini, res["rendu"], "Masque terminé", detail)
        except Annule:
            self.ui(self._reprendre)
        except Exception as e:
            if res:  # le masque existe : seule la pose dans DaVinci a échoué
                self.ui(self._fini, res["rendu"], "Masque créé, mais pas envoyé dans DaVinci",
                        f"{e}. Les fichiers sont ici : {os.path.dirname(res['detourage'])}", ui.ERREUR)
            else:
                self.ui(self._reprendre)
                self.ui(self.suivi.dire, "Ça n'a pas marché", str(e), ui.ERREUR)

    def _reprendre(self):
        """Retour à la sélection telle qu'elle était, avec la pellicule d'origine."""
        self.etat("selection")
        p = self.pellicule
        p.commencer(p.n)
        for k in range(p.cases):
            i = k * p.n // p.cases
            p.avancer(i, ouvrir(os.path.join(self.clip["proxy"], f"{i:05d}.jpg")))
        p.terminer_passe()
        self.suivi.dire("Montre le sujet sur l'image")
        self.maj_creer()
        self.aller(self.image_k)
        if self.points or self.boite:
            self.selection_changee()

    def _fini(self, rendu, titre, detail, couleur=ui.TEXTE):
        self.etat("fini")
        self.points, self.boite, self.rendu = [], None, rendu
        self.suivi.dire(titre, detail, couleur)
        self.lire(0)

    # -- relecture du résultat ----------------------------------------------------------------------
    def lire(self, k):
        """Rejoue le sujet détouré en boucle jusqu'au premier geste."""
        self.aller(k)
        self.lecture = self.after(round(1000 / 24), self.lire, (k + 1) % self.clip["n"])

    def arreter_lecture(self):
        if self.lecture:
            self.after_cancel(self.lecture)
            self.lecture = None


if __name__ == "__main__":
    ui.demarrer(App, 47824, PYTHON)
