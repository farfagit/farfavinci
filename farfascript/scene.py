"""Partie visuelle de farfascript : l'aperçu du style, puis la voix qui devient du texte."""
import math
import time
import tkinter as tk
from tkinter import font as tkfont

import interface as ui

ECRAN = "#0e0e0e"
EXEMPLE = "On voyait toute la vallée"
SUITE = "jusqu'au lac, en contrebas."


def minutes(s):
    return f"{int(s) // 60}:{int(s) % 60:02d}"


def adoucir(t):
    return 1 - (1 - min(1, max(0, t))) ** 3


def ressort(t):
    """Même courbe que le pont DaVinci : dépasse un peu, puis se stabilise."""
    return 1 if t >= 1 else 1 - math.exp(-6 * t) * math.cos(9 * t)


class Scene(tk.Canvas):
    """apercu : une phrase d'exemple avec le style choisi.
    attente / ecoute / pose : l'onde de la voix, les phrases trouvées, leur pose dans DaVinci.
    fini : relecture des phrases (molette ou clic sur l'onde)."""

    def __init__(self, parent, style):
        super().__init__(parent, bg=ECRAN, highlightthickness=0)
        self.style = style          # fonction -> réglages du style (dict)
        self.ech = ui.ctk.ScalingTracker.get_window_scaling(parent.winfo_toplevel())
        self.mode = "apercu"
        self.depart = time.time()
        self.recommencer()
        self.bind("<MouseWheel>", lambda e: self._choisir(self.choix - (1 if e.delta > 0 else -1)))
        self.bind("<Button-1>", self._clic)
        self._boucle()

    # -- données -------------------------------------------------------------------
    def recommencer(self):
        self.niveaux, self.duree = [], 0
        self.phrases = []           # {"s", "e", "t"} dans l'ordre
        self.part = 0               # avancement réel de l'étape, 0..1
        self.part_vue = 0           # avancement affiché (rattrape le réel en douceur)
        self.choix = 0              # phrase mise en avant
        self.arrivee = 0

    def changer(self, mode):
        self.mode = mode
        self.part = self.part_vue = 0
        self.depart = time.time()

    def rejouer(self):
        """Un réglage a changé : l'aperçu repart du début."""
        self.depart = time.time()

    def ajouter(self, phrase):
        self.phrases.append(phrase)
        self.choix = len(self.phrases) - 1
        self.arrivee = time.time()

    def _choisir(self, i):
        if self.mode == "fini" and self.phrases:
            self.choix = min(len(self.phrases) - 1, max(0, i))

    def _clic(self, e):
        if self.mode == "fini" and self.duree and self.phrases:
            m = 40 * self.ech
            t = (e.x - m) / max(1, self.winfo_width() - 2 * m) * self.duree
            self._choisir(min(range(len(self.phrases)), key=lambda i: abs(
                (self.phrases[i]["s"] + self.phrases[i]["e"]) / 2 - t)))

    # -- dessin --------------------------------------------------------------------------
    def _boucle(self):
        if self.winfo_viewable():
            self.part_vue += (self.part - self.part_vue) * 0.18
            self.delete("all")
            l, h = self.winfo_width(), self.winfo_height()
            if l > 50 and h > 50:
                self._apercu(l, h) if self.mode == "apercu" else self._voix(l, h)
        self.after(33, self._boucle)

    def texte(self, x, y, t, taille, couleur=ui.TEXTE, police=ui.COURANT, gras=False, **kw):
        return self.create_text(x, y, text=t, fill=couleur, font=(
            police, -max(1, round(taille * self.ech)), "bold" if gras else "normal"), **kw)

    # -- aperçu du style --------------------------------------------------------------------
    def _apercu(self, l, h):
        st = self.style()
        # image 16:9 centrée, comme dans la visionneuse de DaVinci
        w = min(l - 48 * self.ech, (h - 90 * self.ech) * 16 / 9)
        k = w * 9 / 16
        x0, y0 = (l - w) / 2, (h - k) / 2 - 12 * self.ech
        self.create_rectangle(x0, y0, x0 + w, y0 + k, fill="#232322", outline="")
        self.texte(l / 2, y0 + k + 22 * self.ech, st["legende"], 13, ui.DOUX)

        lignes = [EXEMPLE.split()] if st["mode"] != "bloc" else [EXEMPLE.split(), SUITE.split()]
        mots = [m for ligne in lignes for m in ligne]
        pas = 0.38
        total = len(mots) * pas + 1.0
        t = (time.time() - self.depart) % (total + 0.5)
        courant = min(len(mots) - 1, int(t / pas))
        if st["mode"] == "mot":
            lignes, debuts = [[mots[courant]]], {0: courant * pas}
            fin = (courant + 1) * pas if courant < len(mots) - 1 else total
        else:
            debuts = {i: i * pas if st["par_mot"] else 0 for i in range(len(mots))}
            fin = total
        if t > fin + 0.02:
            return
        # Fusion mesure la taille par rapport à la largeur de l'image
        corps = max(8, st["taille"] * w * 0.82)
        f = tkfont.Font(font=(st["police"], -round(corps), st["graisse"]))
        lignes = self._couper(lignes, f, w * 0.85)
        espace, inter = f.measure(" "), corps * 1.25
        i, y = 0, y0 + k * 0.72 - (len(lignes) - 1) * inter / 2
        for ligne in lignes:
            x = l / 2 - (sum(f.measure(m) for m in ligne) + espace * (len(ligne) - 1)) / 2
            for m in ligne:
                larg = f.measure(m)
                self._mot(st, m, x + larg / 2, y, larg, corps, t - debuts[i], fin - t,
                          st["karaoke"] and (st["mode"] == "mot" or i == courant))
                x += larg + espace
                i += 1
            y += inter

    @staticmethod
    def _couper(lignes, f, largeur):
        res = []
        for ligne in lignes:
            cur = []
            for m in ligne:
                if cur and f.measure(" ".join(cur + [m])) > largeur:
                    res.append(cur)
                    cur = []
                cur.append(m)
            res.append(cur)
        return res

    def _mot(self, st, m, x, y, larg, corps, depuis, reste, actif):
        """Un mot, à son instant : depuis = s après son apparition, reste = s avant la fin."""
        anim, d = st["anim"], {"Rebond": 0.5, "Pop": 0.25, "Fondu": 0.3, "Glissement": 0.35}.get(st["anim"], 0)
        if depuis < 0:
            return
        entree = depuis / d if d and st["sens"] != 1 else 1
        sortie = 1 - reste / d if d and st["sens"] != 0 else 0
        opacite = min(adoucir(entree / 0.6), 1 - adoucir(sortie))
        echelle = 1
        if anim == "Rebond":
            echelle = 0.5 + 0.5 * ressort(entree)
        elif anim == "Pop":
            echelle = 0.8 + 0.2 * adoucir(entree)
        elif anim == "Glissement":
            y += corps * 0.6 * (1 - adoucir(entree))
        if opacite <= 0.02:
            return
        fond = "#232322"
        police = (st["police"], -max(1, round(corps * echelle)), st["graisse"])

        def ecrire(dx, dy, c, force=1.0):
            self.create_text(x + dx, y + dy, text=m, font=police, fill=ui.melange(fond, c, opacite * force))

        def entourer(r, c, force=1.0):
            for a in range(8):
                ecrire(r * math.cos(a * math.pi / 4), r * math.sin(a * math.pi / 4), c, force)

        couleur = "#ffffff"
        if actif and st["effet"] == "Bulle":
            a, b, r = larg / 2 + corps * 0.14, corps * 0.62, corps * 0.2
            self.create_polygon(x - a + r, y - b, x + a - r, y - b, x + a, y - b, x + a, y - b + r,
                                x + a, y + b - r, x + a, y + b, x + a - r, y + b, x - a + r, y + b,
                                x - a, y + b, x - a, y + b - r, x - a, y - b + r, x - a, y - b,
                                smooth=True, fill=ui.melange(fond, st["couleur"], opacite))
        elif actif and st["effet"] == "Lueur":
            entourer(corps * 0.13, st["couleur"], 0.16)
            entourer(corps * 0.06, st["couleur"], 0.45)
        elif actif and st["effet"] == "Contour":
            entourer(corps * 0.05, st["couleur"])
        elif actif:
            couleur = st["couleur"]
        if st["contour"] and not (actif and st["effet"] == "Contour"):
            entourer(max(1, corps * 0.035), "#000000")
        ecrire(0, 0, couleur)

    # -- la voix qui devient du texte ----------------------------------------------------------
    def _voix(self, l, h):
        e, marge = self.ech, 40 * self.ech
        haut_onde = 84 * e
        axe = h - 102 * e
        x0, x1 = marge, l - marge
        self._onde(x0, x1, axe, haut_onde / 2)
        self._etiquettes(x0, x1, axe + haut_onde / 2 + 14 * e)
        zone = axe - haut_onde / 2 - 20 * e
        if not self.phrases:
            self.texte(l / 2, zone / 2, "Les phrases s'écriront ici", 26, ui.DISCRET, ui.TITRES_GRAS)
            return
        # phrase en avant, au centre ; les autres s'éloignent au-dessus et au-dessous
        p = self.phrases[self.choix]
        mots = p["t"].split()
        neuf = self.mode == "ecoute" and self.choix == len(self.phrases) - 1
        visibles = mots[:1 + int((time.time() - self.arrivee) / 0.035)] if neuf else mots
        centre = zone * 0.62 if self.mode != "fini" else zone * 0.5
        y0, y1 = self._phrase(l / 2, centre, mots, len(visibles), l * 0.78)
        self.texte(l / 2, y0 - 16 * e, minutes(p["s"]), 13, ui.ACCENT, ui.TITRES)
        for sens, y in ((-1, y0 - 54 * e), (1, y1 + 30 * e)):
            j, rang = self.choix + sens, 0
            while 0 <= j < len(self.phrases) and 14 * e < y < zone:
                c = ui.melange(ui.DOUX, ECRAN, rang * 0.24)
                self._ligne(l, y, self.phrases[j], c)
                j, y, rang = j + sens, y + sens * 30 * e, rang + 1

    def _phrase(self, x, y, mots, n, largeur):
        """Écrit les n premiers mots, à leur place définitive. Renvoie le haut et le bas du bloc."""
        f = tkfont.Font(font=(ui.COURANT, -round(28 * self.ech), "bold"))
        lignes = self._couper([mots], f, largeur)
        inter = f.metrics("linespace")
        haut = y - len(lignes) * inter / 2
        y = haut + inter / 2
        for ligne in lignes:
            montres = ligne[:max(0, n)]
            if montres:
                self.create_text(x - f.measure(" ".join(ligne)) / 2, y, text=" ".join(montres), anchor="w",
                                 font=f, fill=ui.TEXTE)
            n -= len(ligne)
            y += inter
        return haut, haut + len(lignes) * inter

    def _ligne(self, l, y, p, couleur):
        f = tkfont.Font(font=(ui.COURANT, -round(15 * self.ech)))
        t, maxi = p["t"], l * 0.62
        while f.measure(t) > maxi:
            t = t[:-2].rstrip(" ,.…") + "…" if len(t) > 3 else ""
        self.create_text(l / 2, y, text=t, font=f, fill=couleur)

    def _onde(self, x0, x1, axe, demi):
        n = len(self.niveaux) or 180
        pas = (x1 - x0) / n
        balayage = (time.time() - self.depart) % 2.4 / 2.4 * 1.3 - 0.15
        choisie = self.phrases[self.choix] if self.mode == "fini" and self.phrases else None
        for i in range(n):
            v = self.niveaux[i] if self.niveaux else 0.0
            x, r = x0 + (i + 0.5) * pas, max(1.2 * self.ech, v * demi)
            u = (i + 0.5) / n
            if self.mode == "attente":  # durée inconnue : une lueur passe sur l'onde
                c = ui.melange("#3a3a39", ui.DOUX, 1 - abs(u - balayage) / 0.12)
            elif self.mode in ("ecoute", "export"):
                c = ui.ACCENT if u <= self.part_vue else "#3a3a39"
            elif choisie:
                dedans = choisie["s"] <= u * self.duree <= choisie["e"]
                c = ui.ACCENT if dedans else "#6a6246"
            else:
                c = "#6a6246"
            self.create_line(x, axe - r, x, axe + r, fill=c, width=max(1, pas * 0.55))

    def _etiquettes(self, x0, x1, y):
        """Sous l'onde : un bloc par phrase, comme les clips d'une piste de sous-titres."""
        e = self.ech
        if self.duree:
            for i, p in enumerate(self.phrases):
                a = x0 + p["s"] / self.duree * (x1 - x0)
                b = max(a + 2, x0 + p["e"] / self.duree * (x1 - x0) - 2)
                pose = self.mode == "fini" or (self.mode == "pose" and (i + 1) / len(self.phrases) <= self.part_vue + 0.01)
                self.create_rectangle(a, y - 4 * e, b, y + 4 * e, outline="",
                                      fill=ui.ACCENT if pose else "#57503a")
            self.texte(x0, y + 22 * e, "0:00", 12, ui.DOUX, ui.TITRES, anchor="w")
            self.texte(x1, y + 22 * e, minutes(self.duree), 12, ui.DOUX, ui.TITRES, anchor="e")
