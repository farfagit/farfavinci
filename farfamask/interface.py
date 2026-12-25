"""Habillage de farfamask : couleurs, typographie, composants et fenêtre de base."""
import ctypes
import os
import queue
import threading
import time
import tkinter as tk

import customtkinter as ctk

DOSSIER = os.path.dirname(os.path.abspath(__file__))
ENV = os.path.join(DOSSIER, ".env")

NOM = "farfamask"
CLE_ENV = "FAL_KEY"
SERVICE = "fal.ai"
EXPLICATION = ("Avec une clé, le suivi du sujet tourne chez fal.ai et ton clip leur est envoyé. "
               "Sans clé, tout reste sur ta carte graphique.")
# Rubis : la couleur du film de masquage utilisé en laboratoire photo et cinéma
ACCENT = "#d63a32"
ACCENT_SURVOL = "#e24c43"
SUR_ACCENT = "#ffffff"
ERREUR = "#f0a94b"

# Gris neutres (sans teinte) : ils ne faussent pas la perception des couleurs de l'image
FOND = "#151515"
PANNEAU = "#1c1c1c"
CHAMP = "#292929"
SURVOL = "#353535"
TEXTE = "#eeeeec"
DOUX = "#a0a09d"
DISCRET = "#5c5c5a"
TITRES = "Bahnschrift"       # titres et chiffres
TITRES_GRAS = "Bahnschrift SemiBold"
COURANT = "Segoe UI"         # le reste


def police(taille, titre=False, gras=False):
    if titre:
        return ctk.CTkFont(family=TITRES_GRAS if gras else TITRES, size=taille)
    return ctk.CTkFont(family=COURANT, size=taille, weight="bold" if gras else "normal")


def melange(a, b, t):
    """Couleur entre a (t = 0) et b (t = 1)."""
    t = min(1, max(0, t))
    va, vb = (tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in (a, b))
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(va, vb))


def duree(s):
    """72 -> « 1 min 12 s »."""
    s = max(0, round(s))
    return f"{s} s" if s < 60 else f"{s // 60} min {s % 60:02d} s"


def lire_cle():
    """Clé d'API lue dans .env (vide = tout tourne sur ce PC)."""
    if os.path.exists(ENV):
        with open(ENV, encoding="utf-8") as f:
            for ligne in f:
                k, _, v = ligne.partition("=")
                if k.strip() == CLE_ENV:
                    return v.strip().strip('"')
    return ""


# -- composants -----------------------------------------------------------------

def bouton(parent, texte, commande, principal=False, **kw):
    style = dict(fg_color=ACCENT, hover_color=ACCENT_SURVOL, text_color=SUR_ACCENT) if principal \
        else dict(fg_color=CHAMP, hover_color=SURVOL, text_color=TEXTE)
    style.update(corner_radius=6, height=42 if principal else 34, text_color_disabled=DOUX,
                 font=police(15 if principal else 13, gras=principal))
    return ctk.CTkButton(parent, text=texte, command=commande, **{**style, **kw})


def case(parent, texte, variable, commande=None):
    return ctk.CTkCheckBox(parent, text=texte, variable=variable, onvalue=True, offvalue=False,
                           command=commande, font=police(13), text_color=TEXTE, corner_radius=4,
                           checkbox_width=18, checkbox_height=18, border_width=1,
                           border_color=DISCRET, fg_color=ACCENT, hover_color=ACCENT_SURVOL,
                           checkmark_color=SUR_ACCENT)


def segment(parent, valeurs, variable, commande=None):
    return ctk.CTkSegmentedButton(
        parent, values=valeurs, variable=variable, command=commande, font=police(12), height=32,
        corner_radius=6, border_width=3, fg_color=CHAMP, unselected_color=CHAMP,
        unselected_hover_color=SURVOL, selected_color="#4a4a48", selected_hover_color="#4a4a48",
        text_color=TEXTE)


def menu(parent, valeurs, variable, commande=None, largeur=168):
    return ctk.CTkOptionMenu(
        parent, values=valeurs, variable=variable, command=commande, width=largeur, height=32,
        corner_radius=6, font=police(13), dropdown_font=police(13), fg_color=CHAMP,
        button_color=CHAMP, button_hover_color=SURVOL, text_color=TEXTE,
        dropdown_fg_color=CHAMP, dropdown_hover_color=SURVOL, dropdown_text_color=TEXTE)


def champ(parent, **kw):
    return ctk.CTkEntry(parent, height=34, corner_radius=6, border_width=0, font=police(13),
                        fg_color=CHAMP, text_color=TEXTE, placeholder_text_color=DOUX, **kw)


def cadre(parent, **kw):
    # taille minimale : sans contenu, un CTkFrame occuperait 200 x 200
    return ctk.CTkFrame(parent, **{**dict(fg_color="transparent", corner_radius=0, width=1, height=1), **kw})


def habiller(fenetre):
    """Icône de l'application et, sous Windows 11, barre de titre de la couleur du fond."""
    icone = os.path.join(DOSSIER, "icon.ico")
    if os.path.exists(icone):
        fenetre.iconbitmap(icone)
    try:
        r, g, b = (int(FOND[i:i + 2], 16) for i in (1, 3, 5))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.windll.user32.GetParent(fenetre.winfo_id()), 35,
            ctypes.byref(ctypes.c_int(b << 16 | g << 8 | r)), 4)
    except Exception:
        pass  # Windows 10 : barre sombre standard


class Parametres(ctk.CTkToplevel):
    """Clé d'API facultative : le calcul passe alors par le service au lieu de ce PC."""

    def __init__(self, parent):
        super().__init__(parent, fg_color=FOND)
        self.parent = parent
        self.title("Paramètres")
        self.geometry("480x270")
        self.resizable(False, False)
        self.transient(parent)
        self.after(120, self.grab_set)
        self.after(250, lambda: habiller(self))
        c = cadre(self)
        c.pack(fill="both", expand=True, padx=28, pady=24)
        ctk.CTkLabel(c, text=f"Calculer avec {SERVICE}", font=police(20, titre=True, gras=True),
                     text_color=TEXTE).pack(anchor="w")
        ctk.CTkLabel(c, text=EXPLICATION, font=police(13), text_color=DOUX, justify="left",
                     wraplength=420).pack(anchor="w", pady=(6, 16))
        self.cle = champ(c, show="•", placeholder_text=f"Clé {SERVICE}")
        self.cle.pack(fill="x")
        if lire_cle():
            self.cle.insert(0, lire_cle())
        bas = cadre(c)
        bas.pack(side="bottom", fill="x")
        bouton(bas, "Enregistrer", self.enregistrer, principal=True, width=130).pack(side="right")
        bouton(bas, "Revenir à ce PC", self.effacer, width=130).pack(side="left")
        self.bind("<Return>", lambda _e: self.enregistrer())
        self.bind("<Escape>", lambda _e: self.destroy())

    def effacer(self):
        self.cle.delete(0, "end")
        self.enregistrer()

    def enregistrer(self):
        with open(ENV, "w", encoding="utf-8") as f:
            f.write(f"{CLE_ENV}={self.cle.get().strip()}\n")
        self.parent.maj_mode()
        self.destroy()


class Suivi(ctk.CTkFrame):
    """Pied de fenêtre : ce qui se passe, le pourcentage et le temps restant."""

    def __init__(self, parent):
        super().__init__(parent, fg_color="transparent")
        self.pct = ctk.CTkLabel(self, text="", font=police(34, titre=True), text_color=TEXTE)
        textes = cadre(self)
        textes.pack(side="left", fill="x", expand=True)
        self.textes = textes
        self.titre = ctk.CTkLabel(textes, text="", font=police(15, gras=True), text_color=TEXTE,
                                  anchor="w", height=22)
        self.titre.pack(fill="x")
        self.detail = ctk.CTkLabel(textes, text="", font=police(13), text_color=DOUX, anchor="w",
                                   justify="left", height=20)
        self.detail.pack(fill="x")
        textes.bind("<Configure>", lambda e: self.detail.configure(
            wraplength=max(200, e.width / self._get_widget_scaling() - 10)))
        self.etape = None
        self.debut = 0

    def dire(self, titre, detail="", couleur=TEXTE):
        """Message simple, sans pourcentage."""
        self.etape = None
        self.pct.pack_forget()
        self.titre.configure(text=titre, text_color=couleur)
        self.detail.configure(text=detail)

    def avancer(self, titre, part, detail=""):
        """Étape mesurable : part de 0 à 1. Le temps restant s'affiche dès qu'il est fiable."""
        if titre != self.etape:
            self.etape, self.debut = titre, time.time()
            self.pct.pack(side="left", padx=(0, 18), before=self.textes)
        self.pct.configure(text=f"{round(100 * part)} %")
        self.titre.configure(text=titre, text_color=TEXTE)
        ecoule = time.time() - self.debut
        if part > 0.05 and ecoule > 3 and part < 1:
            detail += ("  ·  " if detail else "") + f"encore {duree(ecoule / part * (1 - part))} environ"
        self.detail.configure(text=detail)


class Fenetre(ctk.CTk):
    """Fenêtre de base : en-tête, liaison avec DaVinci, appels sûrs depuis les threads."""

    def __init__(self, largeur=1120, hauteur=740):
        ctk.set_appearance_mode("dark")
        super().__init__(fg_color=FOND)
        self.title(NOM)
        # CustomTkinter remet son icône après le démarrage : on repasse derrière
        self.after(250, lambda: habiller(self))
        ech = self._get_window_scaling()
        self.geometry(f"{min(largeur, int(self.winfo_screenwidth() / ech) - 40)}x"
                      f"{min(hauteur, int(self.winfo_screenheight() / ech) - 100)}")
        self.minsize(960, 600)
        self.occupe = False
        self.relie = None  # None = pas encore vérifié
        self._file = queue.Queue()

        tete = cadre(self)
        tete.pack(fill="x", padx=24, pady=(16, 14))
        ctk.CTkLabel(tete, text=NOM, font=police(22, titre=True, gras=True),
                     text_color=TEXTE).pack(side="left")
        self.l_mode = ctk.CTkLabel(tete, text="", font=police(13), text_color=DOUX)
        self.l_mode.pack(side="left", padx=(12, 0), pady=(4, 0))
        bouton(tete, "Paramètres", lambda: Parametres(self), width=100, fg_color="transparent",
               text_color=DOUX).pack(side="right")
        self.l_pont = ctk.CTkLabel(tete, text="Recherche de DaVinci…", font=police(13), text_color=DOUX)
        self.l_pont.pack(side="right", padx=(0, 10))
        self.temoin = tk.Canvas(tete, width=10, height=10, bg=FOND, highlightthickness=0)
        self.temoin.pack(side="right", padx=(0, 8))
        self.voyant = self.temoin.create_oval(1, 1, 9, 9, fill=DISCRET, outline="")
        self.maj_mode()
        self._pomper()

    def maj_mode(self):
        self.l_mode.configure(text=f"calcul par {SERVICE}" if lire_cle() else "calcul sur ce PC")

    # -- threads -------------------------------------------------------------------
    def ui(self, f, *a, **kw):
        """Exécute f dans le thread de l'interface (Tk n'accepte que celui-là)."""
        self._file.put((f, a, kw))

    def _pomper(self):
        try:
            while True:
                f, a, kw = self._file.get_nowait()
                f(*a, **kw)
        except queue.Empty:
            pass
        finally:
            self.after(20, self._pomper)

    @staticmethod
    def fond(f, *a):
        threading.Thread(target=f, args=a, daemon=True).start()

    # -- liaison avec DaVinci -----------------------------------------------------------
    def surveiller_pont(self):
        import bridge
        while True:
            if not self.occupe:
                try:
                    info = bridge.envoyer("ping", timeout=6)
                    self.ui(self.pont, True, f"{info.get('timeline')}  ·  {info.get('fps')} i/s")
                except Exception:
                    self.ui(self.pont, False, "DaVinci n'est pas relié")
            time.sleep(5)

    def pont(self, relie, texte):
        self.temoin.itemconfigure(self.voyant, fill="#7fc98b" if relie else DISCRET)
        self.l_pont.configure(text=texte, text_color=TEXTE if relie else DOUX)
        if relie != self.relie:
            self.relie = relie
            self.pont_change()

    def pont_change(self):
        """À redéfinir : la liaison vient d'apparaître ou de disparaître."""


def deja_ouverte(port):
    """Une seule fenêtre : si le port est pris, l'application tourne déjà."""
    import socket
    global _verrou
    _verrou = socket.socket()
    try:
        _verrou.bind(("127.0.0.1", port))
        return False
    except OSError:
        return True


def demarrer(classe, port, python):
    """Lance l'application (une seule fenêtre, icône propre dans la barre des tâches)."""
    if deja_ouverte(port):
        return
    if not os.path.exists(python):
        from tkinter import messagebox
        messagebox.showerror(NOM, "Installation incomplète : relance Installer.bat")
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"Farfatechs.{NOM}")
    except Exception:
        pass
    app = classe()
    app.fond(app.surveiller_pont)
    app.mainloop()
