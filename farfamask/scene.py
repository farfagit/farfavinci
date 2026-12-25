"""Partie visuelle de farfamask : l'image du clip et la pellicule qui montre le masque avancer."""
import tkinter as tk

from PIL import Image, ImageEnhance, ImageOps, ImageTk

import interface as ui


def ouvrir(chemin):
    with Image.open(chemin) as img:
        return img.convert("RGB")


class Scene(tk.Canvas):
    """L'image du clip, avec les points et le cadre de sélection."""

    def __init__(self, parent, sur_point, sur_cadre):
        super().__init__(parent, bg="#0e0e0e", highlightthickness=0)
        self.sur_point, self.sur_cadre = sur_point, sur_cadre
        self.ech = ui.ctk.ScalingTracker.get_window_scaling(parent.winfo_toplevel())
        self.img = self.photo = None
        self.taille = None        # dimensions du clip d'origine
        self.points, self.boite = [], None
        self.actif = False        # accepte la sélection
        self.message = ("", "")
        self.depart = None
        self.bind("<Configure>", lambda _e: self.dessiner())
        # clic gauche : point (clic simple) ou cadre (cliquer-glisser) ; clic droit : exclure
        self.bind("<ButtonPress-1>", self._appui)
        self.bind("<B1-Motion>", self._glisse)
        self.bind("<ButtonRelease-1>", self._relache)
        self.bind("<Button-3>", lambda e: self._point(e, 0))

    def vider(self, titre, detail):
        self.img, self.message = None, (titre, detail)
        self.dessiner()

    def montrer(self, chemin, points=(), boite=None):
        self.img = ouvrir(chemin)
        self.points, self.boite = points, boite
        self.dessiner()

    def activer(self, oui):
        self.actif = oui
        self.configure(cursor="crosshair" if oui else "")

    def _cadrage(self):
        """Échelle et position de l'image, en pixels de l'écran."""
        l, h = self.winfo_width(), self.winfo_height()
        w0, h0 = self.taille or self.img.size
        s = min(l / w0, h / h0)
        return s, (l - w0 * s) / 2, (h - h0 * s) / 2

    def dessiner(self):
        self.delete("all")
        l, h = self.winfo_width(), self.winfo_height()
        if l < 10 or h < 10:
            return
        if not self.img:
            e = self.ech
            self.create_text(l / 2, h / 2 - 58 * e, text=self.message[0], fill=ui.TEXTE,
                             font=(ui.TITRES_GRAS, -round(26 * e)))
            self.create_text(l / 2, h / 2 - 8 * e, text=self.message[1], fill=ui.DOUX, justify="center",
                             font=(ui.COURANT, -round(14 * e)), width=min(l - 60, 520 * e))
            return
        s, ox, oy = self._cadrage()
        w0, h0 = self.taille or self.img.size
        self.photo = ImageTk.PhotoImage(
            self.img.resize((max(1, round(w0 * s)), max(1, round(h0 * s))), Image.BILINEAR))
        self.create_image(ox, oy, image=self.photo, anchor="nw")
        if self.boite:
            x0, y0, x1, y1 = self.boite
            self._tracer_cadre(ox + x0 * s, oy + y0 * s, ox + x1 * s, oy + y1 * s)
        r = 8 * self.ech
        for x, y, garder in self.points:  # + garder, - exclure : lisible sans la couleur
            px, py = ox + x * s, oy + y * s
            fond, trait = ("#ffffff", "#111111") if garder else ("#111111", "#ffffff")
            self.create_oval(px - r, py - r, px + r, py + r, fill=fond, outline=trait)
            self.create_line(px - r / 2, py, px + r / 2 + 1, py, fill=trait, width=2)
            if garder:
                self.create_line(px, py - r / 2, px, py + r / 2 + 1, fill=trait, width=2)

    def _tracer_cadre(self, *c):
        self.create_rectangle(*c, outline="#111111", width=3, tags="cadre")
        self.create_rectangle(*c, outline="#ffffff", width=1, tags="cadre")

    def _vers_image(self, cx, cy):
        """Pixels de l'écran -> pixels du clip (bornés)."""
        s, ox, oy = self._cadrage()
        return (round(min(max((cx - ox) / s, 0), self.taille[0] - 1), 1),
                round(min(max((cy - oy) / s, 0), self.taille[1] - 1), 1))

    def _appui(self, e):
        if self.actif and self.img:
            self.depart = (e.x, e.y)

    def _glisse(self, e):
        if self.depart:
            self.delete("cadre")
            self._tracer_cadre(*self.depart, e.x, e.y)

    def _relache(self, e):
        if not self.depart:
            return
        x0, y0 = self.depart
        self.depart = None
        if abs(e.x - x0) < 8 and abs(e.y - y0) < 8:
            self._point(e, 1)  # mouvement minuscule : c'est un clic
        else:
            self.sur_cadre([*self._vers_image(min(x0, e.x), min(y0, e.y)),
                            *self._vers_image(max(x0, e.x), max(y0, e.y))])

    def _point(self, e, garder):
        if not (self.actif and self.img):
            return
        s, ox, oy = self._cadrage()
        if 0 <= (e.x - ox) / s < self.taille[0] and 0 <= (e.y - oy) / s < self.taille[1]:
            self.sur_point([*self._vers_image(e.x, e.y), garder])


class Pellicule(tk.Canvas):
    """Le clip en vignettes. C'est à la fois le curseur et la progression : chaque passe
    (chargement, suivi, export) recouvre les vignettes de la précédente, là où le travail est fait."""
    CASES = 12

    def __init__(self, parent, sur_position):
        ech = ui.ctk.ScalingTracker.get_window_scaling(parent.winfo_toplevel())
        super().__init__(parent, height=round(64 * ech), bg=ui.FOND, highlightthickness=0)
        self.sur_position = sur_position
        self.n = 0
        self.actif = False
        self.photo = None
        self.bind("<Configure>", lambda _e: self.dessiner())
        self.bind("<Button-1>", self._viser)
        self.bind("<B1-Motion>", self._viser)

    def commencer(self, n):
        self.n = n
        self.cases = min(self.CASES, n)
        self.dessous = [None] * self.cases  # passe précédente
        self.dessus = [None] * self.cases   # passe en cours
        self.fait = None                    # images traitées : (première, dernière)
        self.position = 0

    def passe(self, gris=False):
        """Nouvelle passe : ce qui est affiché devient le fond."""
        self.dessous = [b or a for a, b in zip(self.dessous, self.dessus)]
        if gris:
            self.dessous = [v and ImageEnhance.Brightness(ImageOps.grayscale(v).convert("RGB")).enhance(0.55)
                            for v in self.dessous]
        self.dessus = [None] * self.cases
        self.fait = None

    def avancer(self, i, img):
        """L'image i est traitée ; img en est la vue."""
        k = min(self.cases - 1, i * self.cases // self.n)
        vignette = img.copy()
        vignette.thumbnail((240, 240))
        # cases sautées (affichage plus lent que le calcul) : la vue la plus proche
        if self.fait:
            voisin = min(self.cases - 1, (self.fait[1] if i > self.fait[1] else self.fait[0]) * self.cases // self.n)
            for j in range(min(k, voisin), max(k, voisin) + 1):
                self.dessus[j] = self.dessus[j] or vignette
        self.dessus[k] = vignette
        self.fait = (min(i, self.fait[0]), max(i, self.fait[1])) if self.fait else (i, i)
        self.position = i
        self.dessiner()

    def terminer_passe(self):
        self.fait = (0, self.n - 1)
        self.dessiner()

    def placer(self, i):
        self.position = i
        self.dessiner()

    def dessiner(self):
        self.delete("all")
        l, h = self.winfo_width(), self.winfo_height()
        if l < 50 or h < 10:
            return
        if not self.n:  # pellicule vierge
            pas = l / self.CASES
            for k in range(self.CASES):
                self.create_rectangle(k * pas + 1, 4, (k + 1) * pas - 2, h - 5, fill=ui.PANNEAU, outline="")
            return
        pas = l / self.cases
        haut = h - 8

        def bande(vignettes):
            img = Image.new("RGB", (l, haut), ui.FOND)
            for k, v in enumerate(vignettes):
                x0, x1 = round(k * pas) + 1, round((k + 1) * pas) - 1
                taille = (max(1, x1 - x0), haut)
                img.paste(ImageOps.fit(v, taille) if v else Image.new("RGB", taille, ui.PANNEAU), (x0, 0))
            return img

        img = bande(self.dessous)
        if self.fait:
            a, b = round(self.fait[0] / self.n * l), round((self.fait[1] + 1) / self.n * l)
            if b > a:
                plein = [d or f for d, f in zip(self.dessus, self.dessous)]
                img.paste(bande(plein).crop((a, 0, b, haut)), (a, 0))
        self.photo = ImageTk.PhotoImage(img)
        self.create_image(0, 4, image=self.photo, anchor="nw")
        x = min(l - 2, max(1, (self.position + 0.5) / self.n * l))
        self.create_line(x, 0, x, h, fill="#111111", width=5)
        self.create_line(x, 0, x, h, fill="#ffffff", width=2)

    def _viser(self, e):
        if self.actif and self.n:
            self.sur_position(min(self.n - 1, max(0, int(e.x / max(1, self.winfo_width()) * self.n))))

