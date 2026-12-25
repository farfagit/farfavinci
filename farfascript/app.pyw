"""farfascript - sous-titres automatiques pour DaVinci Resolve gratuit (Whisper)."""
import json
import os
import subprocess
import sys
import time
import tkinter as tk
from tkinter import colorchooser, filedialog, font as tkfont

DOSSIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, DOSSIER)

import customtkinter as ctk

import interface as ui
from scene import Scene, minutes

PYTHON = os.path.join(DOSSIER, "venv", "Scripts", "python.exe")
TRANSCRIBE = os.path.join(DOSSIER, "transcribe.py")
TRAVAIL = os.path.join(DOSSIER, "work")
TIMELINE, FICHIER = "Timeline DaVinci", "Un fichier"
ANIMES, SIMPLES = "Titres animés", "Sous-titres simples"
LANGUES = {"Français": "fr", "English": "en", "Español": "es", "Deutsch": "de",
           "Italiano": "it", "Português": "pt", "Nederlands": "nl", "Polski": "pl",
           "Svenska": "sv", "Ελληνικά": "el", "Русский": "ru", "Українська": "uk",
           "Türkçe": "tr", "العربية": "ar", "עברית": "he", "हिन्दी": "hi",
           "日本語": "ja", "中文": "zh", "한국어": "ko", "ไทย": "th",
           "Tiếng Việt": "vi", "Bahasa Indonesia": "id", "Détection auto": "auto"}
# Polices Windows qui contiennent les caractères de ces langues
POLICE_LANGUE = {"ja": "Yu Gothic", "zh": "Microsoft YaHei", "ko": "Malgun Gothic",
                 "th": "Leelawadee UI", "hi": "Nirmala UI"}
# Partie de la timeline à transcrire
PLAGES = {"Toute la timeline": "all", "Clips sélectionnés": "selection", "Points I / O": "inout"}
MODES = {"Bloc complet": "bloc", "Phrase par phrase": "phrase", "Mot par mot": "mot"}
ANIMATIONS = ["Aucune", "Fondu", "Pop", "Rebond", "Glissement"]
SENS = {"Entrée": 0, "Sortie": 1, "Les deux": 2}
KARAOKE = {"Couleur du texte": 0, "Contour": 1, "Lueur": 2, "Bulle": 3}

# Styles prêts à l'emploi : un clic remplit tous les réglages
STYLES = {
    "Rebond karaoké": dict(police="Arial Black", anim="Rebond", sens="Entrée", karaoke=True,
                           kstyle="Couleur du texte", couleur="#2f7cff", affichage="Phrase par phrase",
                           contour=False, par_mot=True),
    "Rebond mot à mot": dict(police="Impact", anim="Rebond", sens="Entrée", karaoke=False,
                             kstyle="Couleur du texte", couleur="#2f7cff", affichage="Mot par mot",
                             contour=False, par_mot=False),
    "Bulle": dict(police="Segoe UI", anim="Pop", sens="Les deux", karaoke=True,
                  kstyle="Bulle", couleur="#2f7cff", affichage="Phrase par phrase",
                  contour=False, par_mot=False),
    "Néon": dict(police="Arial Black", anim="Fondu", sens="Les deux", karaoke=True,
                 kstyle="Lueur", couleur="#00d4ff", affichage="Phrase par phrase",
                 contour=False, par_mot=False),
    "Glissement": dict(police="Bahnschrift", anim="Glissement", sens="Les deux", karaoke=True,
                       kstyle="Couleur du texte", couleur="#ffd23f", affichage="Phrase par phrase",
                       contour=True, par_mot=False),
    "Élégant": dict(police="Georgia", anim="Fondu", sens="Les deux", karaoke=False,
                    kstyle="Couleur du texte", couleur="#2f7cff", affichage="Bloc complet",
                    contour=False, par_mot=False),
}


def lua_chaine(s):
    """Chaîne longue Lua [==[...]==] avec un niveau qui n'apparaît pas dans s."""
    n = 1
    while ("]" + "=" * n + "]") in s:
        n += 1
    eq = "=" * n
    return f"[{eq}[{s}]{eq}]"


def lua_valeur(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    return lua_chaine(str(v))


def ecrire_donnees_lua(chemin, captions, reglages, remplacer, anim="Aucune"):
    morceaux = ["return {", f"remplacer = {lua_valeur(remplacer)},",
                f"anim = {lua_valeur(anim)},", "reglages = {"]
    morceaux += [f"{k} = {lua_valeur(v)}," for k, v in reglages.items()]
    morceaux += ["},", "captions = {"]
    for c in captions:
        mots = ", ".join(f"{{{m['s']}, {m['e']}, {lua_chaine(m['w'])}}}" for m in c["w"])
        morceaux.append(f"{{s = {c['s']}, e = {c['e']}, t = {lua_chaine(c['t'])}, w = {{{mots}}}}},")
    morceaux.append("}}")
    with open(chemin, "w", encoding="utf-8") as f:
        f.write("\n".join(morceaux))


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


class Annule(Exception):
    pass


class FenetrePolices(ctk.CTkToplevel):
    """Choix de police : chaque nom est écrit dans sa propre police, avec recherche."""

    def __init__(self, parent, actuelle, choisir):
        super().__init__(parent, fg_color=ui.FOND)
        self.title("Choisir une police")
        self.geometry("420x560")
        self.transient(parent)
        self.after(250, lambda: ui.habiller(self))
        self.choisir = choisir
        self.polices = sorted({f for f in tkfont.families() if not f.startswith("@")}, key=str.lower)
        self.recherche = ui.champ(self, placeholder_text="Rechercher une police")
        self.recherche.pack(fill="x", padx=16, pady=(16, 10))
        cadre = ctk.CTkFrame(self, fg_color=ui.PANNEAU, corner_radius=6)
        cadre.pack(fill="both", expand=True, padx=16, pady=(0, 16))
        # Un widget Text : une ligne par police, chacune avec sa propre fonte (rapide
        # même avec des centaines de polices, contrairement à un bouton par police)
        self.liste = tk.Text(cadre, bg=ui.PANNEAU, fg=ui.TEXTE, bd=0, highlightthickness=0,
                             cursor="hand2", wrap="none", padx=12, pady=8,
                             selectbackground=ui.PANNEAU, inactiveselectbackground=ui.PANNEAU)
        barre = ctk.CTkScrollbar(cadre, command=self.liste.yview, button_color=ui.SURVOL,
                                 button_hover_color=ui.DISCRET)
        self.liste.configure(yscrollcommand=barre.set)
        barre.pack(side="right", fill="y", padx=(0, 4), pady=6)
        self.liste.pack(side="left", fill="both", expand=True, padx=(4, 0), pady=4)
        self.liste.tag_configure("survol", background=ui.SURVOL)
        self.liste.tag_configure("actuelle", foreground=ui.ACCENT)
        self.actuelle = actuelle
        self.recherche.bind("<KeyRelease>", lambda _e: self.remplir())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.remplir()
        self.after(100, self.grab_set)
        self.after(150, self.recherche.focus)

    def remplir(self):
        filtre = self.recherche.get().lower()
        t = self.liste
        t.configure(state="normal")
        t.delete("1.0", "end")
        for n, nom in enumerate(self.polices):
            if filtre and filtre not in nom.lower():
                continue
            tag = f"p_{n}"
            t.tag_configure(tag, font=(nom, 15), spacing1=4, spacing3=4)
            tags = (tag, "actuelle") if nom == self.actuelle else (tag,)
            t.insert("end", nom + "\n", tags)
            t.tag_bind(tag, "<Button-1>", lambda _e, x=nom: self.valider(x))
            t.tag_bind(tag, "<Enter>", lambda _e, g=tag: self.survol(g))
        if not filtre and self.actuelle in self.polices:
            t.see(f"{self.polices.index(self.actuelle) + 1}.0")
        t.configure(state="disabled")

    def survol(self, tag):
        self.liste.tag_remove("survol", "1.0", "end")
        plage = self.liste.tag_ranges(tag)
        if plage:
            self.liste.tag_add("survol", plage[0], plage[1])

    def valider(self, nom):
        self.choisir(nom)
        self.grab_release()
        self.destroy()


class App(ui.Fenetre):
    def __init__(self):
        super().__init__(hauteur=780)
        self.processus = None     # transcription en cours
        self.annule = False
        self.langue_detectee = None
        self.langue = ctk.StringVar(value="Français")
        self.mode = ctk.StringVar(value="Phrase par phrase")
        self.source = ctk.StringVar(value=TIMELINE)
        self.sortie = ctk.StringVar(value=ANIMES)
        self.plage = ctk.StringVar(value="Toute la timeline")
        self.remplacer = ctk.BooleanVar(value=True)
        self.fichier = ""
        # style des titres animés
        self.police_var = ctk.StringVar(value="Arial Black")
        self.anim = ctk.StringVar(value="Pop")
        self.sens = ctk.StringVar(value="Les deux")
        self.karaoke = ctk.BooleanVar(value=True)
        self.kstyle = ctk.StringVar(value="Couleur du texte")
        self.couleur = "#2f7cff"
        self.contour = ctk.BooleanVar(value=False)
        self.par_mot = ctk.BooleanVar(value=True)
        self.taille = ctk.DoubleVar(value=0.08)

        corps = ui.cadre(self)
        corps.pack(fill="both", expand=True, padx=24, pady=(0, 20))
        self.reglages = self._reglages(corps)
        gauche = ui.cadre(corps)
        gauche.pack(side="left", fill="both", expand=True)

        # --- Pied : suivi du travail --------------------------------------------------
        self.pied = ui.cadre(gauche, height=64)
        self.pied.pack_propagate(False)
        self.actions = ui.cadre(self.pied)
        self.actions.pack(side="right")
        self.b_annuler = ui.bouton(self.actions, "Annuler", self.annuler, width=110, height=42)
        self.b_retour = ui.bouton(self.actions, "Revenir aux réglages", lambda: self.etat("reglages"),
                                  width=170, height=42)
        self.suivi = ui.Suivi(self.pied)
        self.suivi.pack(side="left", fill="both", expand=True, padx=(0, 20), pady=(10, 0))
        self.scene = Scene(gauche, self.style_apercu)
        self.scene.pack(fill="both", expand=True)

        for v in (self.police_var, self.anim, self.sens, self.karaoke, self.kstyle, self.contour,
                  self.par_mot, self.mode, self.sortie, self.source):
            v.trace_add("write", lambda *_: self.scene.rejouer())
        self.appliquer_style("Rebond karaoké")
        self.adapter()
        self.etat("reglages")

    # -- colonne des réglages --------------------------------------------------------------
    def _reglages(self, parent):
        col = ctk.CTkFrame(parent, fg_color=ui.PANNEAU, corner_radius=0, width=368)
        self.b_lancer = ui.bouton(col, "", self.lancer, principal=True)
        self.b_lancer.pack(side="bottom", fill="x", padx=20, pady=(12, 20))
        page = ctk.CTkScrollableFrame(col, fg_color="transparent", corner_radius=0, width=340,
                                      scrollbar_button_color=ui.SURVOL,
                                      scrollbar_button_hover_color=ui.DISCRET)
        page.pack(fill="both", expand=True)

        def titre(cadre, texte, haut=22):
            ctk.CTkLabel(cadre, text=texte, font=ui.police(16, titre=True, gras=True),
                         text_color=ui.TEXTE).pack(anchor="w", padx=(20, 6), pady=(haut, 8))

        def bloc(cadre, widget, **kw):
            widget.pack(fill="x", padx=(20, 6), pady=4, **kw)
            return widget

        def ligne(cadre, libelle):
            r = bloc(cadre, ui.cadre(cadre))
            ctk.CTkLabel(r, text=libelle, font=ui.police(13), text_color=ui.TEXTE).pack(side="left")
            return r

        # --- Source
        titre(page, "Source", 16)
        bloc(page, ui.segment(page, [TIMELINE, FICHIER], self.source, lambda _v: self.adapter()))
        zone = ui.cadre(page)
        zone.pack(fill="x")
        self.p_timeline = ui.cadre(zone)
        ui.menu(ligne(self.p_timeline, "Partie à sous-titrer"), list(PLAGES), self.plage).pack(side="right")
        self.p_fichier = ui.cadre(zone)
        self.b_fichier = bloc(self.p_fichier, ui.bouton(self.p_fichier, "Choisir une vidéo ou un son…",
                                                        self.parcourir, anchor="w"))
        r = ligne(self.p_fichier, "Décalage de départ")
        self.decalage = ui.champ(r, width=168, placeholder_text="1:30 ou 90 secondes")
        self.decalage.pack(side="right")
        ui.menu(ligne(page, "Langue parlée"), list(LANGUES), self.langue).pack(side="right")

        # --- Texte
        titre(page, "Découpage")
        bloc(page, ui.segment(page, list(MODES), self.mode))
        self.p_sortie = ui.cadre(page)
        self.p_sortie.pack(fill="x")
        titre(self.p_sortie, "Rendu dans DaVinci")
        bloc(self.p_sortie, ui.segment(self.p_sortie, [ANIMES, SIMPLES], self.sortie, lambda _v: self.adapter()))
        bloc(self.p_sortie, ui.case(self.p_sortie, "Remplacer les sous-titres précédents", self.remplacer))

        # --- Style des titres animés
        self.p_style = s = ui.cadre(page)
        titre(s, "Style")
        grille = bloc(s, ui.cadre(s))
        self.cartes_style = {}
        for i, (nom, st) in enumerate(STYLES.items()):
            b = ctk.CTkButton(grille, text=nom, height=48, corner_radius=6, border_width=2,
                              font=ctk.CTkFont(family=st["police"], size=14), fg_color=ui.CHAMP,
                              hover_color=ui.SURVOL, border_color=ui.CHAMP, text_color=ui.TEXTE,
                              command=lambda n=nom: self.appliquer_style(n))
            b.grid(row=i // 2, column=i % 2, padx=(0, 6) if i % 2 == 0 else 0, pady=3, sticky="ew")
            grille.grid_columnconfigure(i % 2, weight=1, uniform="style")
            self.cartes_style[nom] = b
        self.b_police = ui.bouton(ligne(s, "Police"), "", self.ouvrir_polices, width=168, anchor="w")
        self.b_police.pack(side="right")
        self.police_var.trace_add("write", lambda *_: self.maj_bouton_police())
        r = ligne(s, "Taille")
        self.l_taille = ctk.CTkLabel(r, text="", width=46, font=ui.police(13, titre=True),
                                     text_color=ui.DOUX, anchor="e")
        self.l_taille.pack(side="right")
        ctk.CTkSlider(r, from_=0.04, to=0.14, variable=self.taille, width=122, height=16,
                      progress_color=ui.ACCENT, button_color=ui.TEXTE, button_hover_color="#ffffff",
                      fg_color=ui.CHAMP, command=lambda _v: self.maj_taille()).pack(side="right")
        self.maj_taille()
        bloc(s, ui.case(s, "Contour noir autour des lettres", self.contour))

        titre(s, "Animation")
        ui.menu(ligne(s, "Mouvement"), ANIMATIONS, self.anim, lambda _v: self.adapter()).pack(side="right")
        self.m_sens = ui.menu(ligne(s, "Moment"), list(SENS), self.sens)
        self.m_sens.pack(side="right")
        self.c_par_mot = bloc(s, ui.case(s, "Animer chaque mot séparément", self.par_mot))

        titre(s, "Karaoké")
        bloc(s, ui.case(s, "Mettre en valeur le mot prononcé", self.karaoke, self.adapter))
        self.m_effet = ui.menu(ligne(s, "Effet"), list(KARAOKE), self.kstyle)
        self.m_effet.pack(side="right")
        self.b_couleur = ui.bouton(ligne(s, "Couleur"), "", self.choisir_couleur, width=168)
        self.b_couleur.pack(side="right")
        return col

    def adapter(self):
        """Montre seulement les réglages qui servent avec les choix actuels."""
        timeline = self.source.get() == TIMELINE
        self.p_timeline.pack_forget()
        self.p_fichier.pack_forget()
        (self.p_timeline if timeline else self.p_fichier).pack(fill="x")
        self.p_sortie.pack_forget()
        self.p_style.pack_forget()
        if timeline:
            self.p_sortie.pack(fill="x")
        if self.anime():
            self.p_style.pack(fill="x", pady=(0, 16))
        bouge = self.anim.get() != "Aucune"
        for w in (self.m_sens, self.c_par_mot):
            w.configure(state="normal" if bouge else "disabled")
        chante = self.karaoke.get()
        self.m_effet.configure(state="normal" if chante else "disabled")
        self.b_couleur.configure(state="normal" if chante else "disabled",
                                 fg_color=self.couleur if chante else ui.CHAMP)
        self.b_lancer.configure(text="Sous-titrer la timeline" if timeline else "Créer le fichier .srt")
        self.maj_lancer()

    def maj_lancer(self):
        possible = self.relie is not False if self.source.get() == TIMELINE else bool(self.fichier)
        self.b_lancer.configure(state="normal" if possible else "disabled",
                                fg_color=ui.ACCENT if possible else ui.CHAMP)
        if self.etat_nom == "reglages":
            if self.source.get() == TIMELINE and self.relie is False:
                self.dire("Ouvre DaVinci pour sous-titrer une timeline",
                                "Puis clique sur Espace de travail > Scripts > farfascript")
            else:
                self.dire("")

    etat_nom = None

    def dire(self, titre, detail="", couleur=ui.TEXTE):
        """Message du pied ; sans rien à dire, l'aperçu prend toute la hauteur."""
        self.suivi.dire(titre, detail, couleur)
        if titre or self.etat_nom != "reglages":
            self.pied.pack(side="bottom", fill="x", pady=(12, 0), before=self.scene)
        else:
            self.pied.pack_forget()

    def pont_change(self):
        self.maj_lancer()

    def etat(self, nom):
        """reglages, travail ou fini. Pendant le travail, la scène prend toute la largeur."""
        self.etat_nom = nom
        self.occupe = nom == "travail"
        self.b_annuler.pack_forget()
        self.b_retour.pack_forget()
        if nom == "reglages":
            self.reglages.pack(side="right", fill="y", padx=(20, 0), before=self.scene.master)
            self.scene.changer("apercu")
            self.maj_lancer()
        else:
            self.reglages.pack_forget()
            (self.b_annuler if nom == "travail" else self.b_retour).pack()

    # -- style --------------------------------------------------------------------------------
    def anime(self):
        return self.source.get() == TIMELINE and self.sortie.get() == ANIMES

    def style_apercu(self):
        """Réglages lus en continu par l'aperçu."""
        mode = MODES[self.mode.get()]
        if not self.anime():
            return dict(police="Arial", graisse="normal", taille=0.05, anim="Aucune", sens=0, karaoke=False,
                        effet="", couleur="#ffffff", contour=True, par_mot=False, mode=mode,
                        legende="Aperçu. L'apparence des sous-titres simples se règle dans DaVinci.")
        p = self.police_var.get()
        return dict(police=p, graisse="normal" if self.epaisse(p) else "bold", taille=self.taille.get(),
                    anim=self.anim.get(), sens=SENS[self.sens.get()], karaoke=self.karaoke.get(),
                    effet=self.kstyle.get(), couleur=self.couleur, contour=self.contour.get(),
                    par_mot=self.par_mot.get(), mode=mode,
                    legende="Aperçu du style. Le rendu final dans DaVinci peut varier légèrement.")

    @staticmethod
    def epaisse(p):
        return any(k in p for k in ("Black", "Impact", "Bold", "Heavy"))

    def appliquer_style(self, nom):
        st = STYLES[nom]
        self.police_var.set(st["police"])
        self.anim.set(st["anim"])
        self.sens.set(st["sens"])
        self.karaoke.set(st["karaoke"])
        self.kstyle.set(st["kstyle"])
        self.mode.set(st["affichage"])
        self.contour.set(st["contour"])
        self.par_mot.set(st["par_mot"])
        self.couleur = st["couleur"]
        for n, b in self.cartes_style.items():
            b.configure(border_color=ui.ACCENT if n == nom else ui.CHAMP)
        self.adapter()

    def maj_bouton_police(self):
        nom = self.police_var.get()
        self.b_police.configure(text=nom if len(nom) < 20 else nom[:18] + "…",
                                font=ctk.CTkFont(family=nom, size=14))

    def ouvrir_polices(self):
        FenetrePolices(self, self.police_var.get(), self.police_var.set)

    def maj_taille(self):
        self.l_taille.configure(text=f"{round(self.taille.get() / 0.08 * 100)} %")

    def choisir_couleur(self):
        c = colorchooser.askcolor(color=self.couleur, title="Couleur du mot prononcé")[1]
        if c:
            self.couleur = c
            self.adapter()

    def reglages_modele(self):
        """Réglages du modèle Fusion (noms des entrées du macro AutoSubs)."""
        p = self.police_var.get().strip() or "Arial Black"
        # japonais, chinois... : police qui contient les caractères (sinon carrés vides)
        lang = self.langue_detectee or LANGUES[self.langue.get()]
        if lang in POLICE_LANGUE and p not in POLICE_LANGUE.values():
            p = POLICE_LANGUE[lang]
        r, g, b = hex_rgb(self.couleur)
        anim = self.anim.get()
        return {
            "Font": p,
            "Style": "Regular" if self.epaisse(p) else "Bold",
            "TextSize": round(self.taille.get(), 3),
            "WrapEnabled": 1,  # retour à la ligne : évite le texte coupé hors écran
            "WrapBoxWidth": 0.85,
            "OutlineEnabled": 1 if self.contour.get() else 0,
            "FadeEnabled": 1 if anim == "Fondu" else 0,
            "PopInEnabled": 1 if anim in ("Pop", "Rebond") else 0,
            "SlideUpEnabled": 1 if anim == "Glissement" else 0,
            "AnimationMode": SENS[self.sens.get()],
            "AnimationLevel": 1 if self.par_mot.get() else 0,
            # durées (s) choisies pour un rendu naturel ; les courbes sont recalculées par le pont
            "AnimationLength": {"Rebond": 0.5, "Pop": 0.25, "Fondu": 0.3,
                                "Glissement": 0.35}.get(anim, 0.2),
            "HighlightEnabled": 1 if self.karaoke.get() else 0,
            "HighlightStyle": KARAOKE[self.kstyle.get()],
            "HighlightColorRed": r,
            "HighlightColorGreen": g,
            "HighlightColorBlue": b,
        }

    def parcourir(self):
        p = filedialog.askopenfilename(filetypes=[
            ("Vidéo / audio", "*.mp4 *.mov *.mkv *.avi *.mxf *.wav *.mp3 *.m4a *.flac *.aac"),
            ("Tous les fichiers", "*.*")])
        if p:
            self.fichier = p
            nom = os.path.basename(p)
            self.b_fichier.configure(text=nom if len(nom) < 42 else nom[:26] + "…" + nom[-14:])
            self.maj_lancer()

    # -- travail ----------------------------------------------------------------------------------
    def lancer(self):
        self.annule = False
        self.scene.recommencer()
        self.etat("travail")
        self.b_annuler.configure(state="disabled")
        if self.source.get() == TIMELINE:
            self._etape("attente", "Liaison avec DaVinci")
            self.fond(self._timeline)
        else:
            self.fond(self._fichier, self.fichier, self.secondes(self.decalage.get()))

    @staticmethod
    def secondes(texte):
        """« 1:30 » ou « 90 » -> 90.0"""
        s = 0.0
        try:
            for part in texte.replace(",", ".").split(":"):
                s = s * 60 + float(part or 0)
        except ValueError:
            return 0.0
        return s

    def annuler(self):
        self.annule = True
        self.b_annuler.configure(state="disabled")
        self.dire("Annulation…")
        if self.processus:
            self.processus.terminate()

    def destroy(self):
        if self.processus and self.processus.poll() is None:
            self.processus.terminate()
        super().destroy()

    def _etape(self, mode, titre, detail=""):
        self.scene.changer(mode)
        self.dire(titre, detail)

    def _avancer(self, titre, part, detail=""):
        self.scene.part = part
        self.suivi.avancer(titre, part, detail)

    def _ecouter(self, cle, valeur):
        """Une ligne d'avancement de transcribe.py."""
        sc = self.scene
        if cle == "ONDE":
            sc.niveaux, sc.duree = valeur["niveaux"], valeur["duree"]
        elif cle == "LANGUE":
            sc.changer("ecoute")
            self.dire("Transcription", "Première phrase dans un instant.")
        elif cle == "SEGMENT":
            sc.ajouter(valeur)
        elif cle == "PROGRES":
            n = len(sc.phrases)
            detail = f"{minutes(valeur / 100 * sc.duree)} sur {minutes(sc.duree)}" if sc.duree else ""
            self._avancer("Transcription", valeur / 100, detail + (f"  ·  {n} phrase{'s' if n > 1 else ''}" if n else ""))

    def transcrire(self, src, srt, decalage):
        self.langue_detectee = None
        if ui.lire_cle():
            self.ui(self._etape, "attente", "Transcription chez OpenAI", "Le texte arrive d'un seul coup, à la fin.")
        else:
            self.ui(self._etape, "attente", "Préparation de Whisper",
                    "Le tout premier lancement télécharge le modèle (3 Go).")
        cmd = [PYTHON, TRANSCRIBE, src, srt, "--langue", LANGUES[self.langue.get()],
               "--decalage", str(decalage), "--mode", MODES[self.mode.get()]]
        if self.anime():
            cmd += ["--max-car", "30"]  # lignes plus courtes pour les gros titres animés
        env = dict(os.environ, HF_HUB_DISABLE_SYMLINKS_WARNING="1", PYTHONIOENCODING="utf-8")
        p = self.processus = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            errors="replace", env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.ui(self.b_annuler.configure, state="normal")
        fin = ""
        for ligne in p.stdout:
            cle, _, valeur = ligne.strip().partition(" ")
            if cle in ("ONDE", "SEGMENT", "PROGRES"):
                self.ui(self._ecouter, cle, json.loads(valeur))
            elif cle == "LANGUE":
                self.langue_detectee = valeur
                self.ui(self._ecouter, cle, valeur)
            else:
                fin = ligne.strip() or fin
        p.wait()
        self.ui(self.b_annuler.configure, state="disabled")
        if self.annule:
            raise Annule
        if p.returncode != 0 or not os.path.exists(srt):
            raise RuntimeError(fin or "La transcription a échoué")

    def _fin(self, titre, detail="", couleur=ui.TEXTE):
        if self.scene.phrases:
            self.scene.changer("fini")
            self.scene.choix = 0
            self.etat("fini")
        else:
            self.etat("reglages")
        self.dire(titre, detail, couleur)

    def _echec(self, e):
        if isinstance(e, Annule):
            self.etat("reglages")
        else:
            self._fin("Ça n'a pas marché", str(e), ui.ERREUR)

    def _fichier(self, src, decalage):
        srt = os.path.splitext(src)[0] + ".srt"
        try:
            self.transcrire(src, srt, decalage)
            self.ui(self._fin, "Fichier de sous-titres créé", srt)
            subprocess.Popen(["explorer", "/select,", os.path.normpath(srt)])
        except Exception as e:
            self.ui(self._echec, e)

    def _timeline(self):
        import bridge
        try:
            bridge.envoyer("ping")
            self.ui(self._etape, "export", "DaVinci exporte le son")
            os.makedirs(TRAVAIL, exist_ok=True)
            rendu = bridge.envoyer("render_audio", timeout=3600, dir=TRAVAIL, range=PLAGES[self.plage.get()],
                                   sur_progres=lambda v: self.ui(self._avancer, "DaVinci exporte le son", v))
            decalage = float(rendu.get("decalage", 0))
            # nom unique : DaVinci réutilise un SRT déjà importé sous le même chemin
            base = os.path.join(TRAVAIL, f"sous_titres_{MODES[self.mode.get()]}_{int(time.time())}")
            srt = base + ".srt"
            self.transcrire(rendu["fichier"], srt, decalage)
            if self.anime():
                self._poser_titres(bridge, base)
            else:
                self.ui(self._etape, "pose", "Pose des sous-titres dans DaVinci")
                res = bridge.envoyer("add_srt", timeout=120, srt=srt,
                                     remplacer="1" if self.remplacer.get() else "0")
                n = res.get("clips_sous_titres", "0")
                if n == "0":
                    self.ui(self._fin, "Il reste un geste à faire dans DaVinci",
                            f"Glisse {os.path.basename(srt)} du chutier vers une piste de sous-titres.", ui.ERREUR)
                else:
                    self.ui(self._fin, f"{n} sous-titres posés sur la timeline",
                            "Fais défiler les phrases avec la molette, ou clique sur l'onde.")
        except Exception as e:
            self.ui(self._echec, e)

    def _poser_titres(self, bridge, base):
        titre = "Pose des titres dans DaVinci"
        self.ui(self._etape, "pose", titre)
        with open(base + ".json", encoding="utf-8") as f:
            captions = json.load(f)
        # un titre reste affiché jusqu'au suivant si la pause est trop courte pour s'entendre
        for c, suivant in zip(captions, captions[1:]):
            if 0 < suivant["s"] - c["e"] < 0.2:
                c["e"] = suivant["s"]
        donnees = base + "_titres.lua"
        ecrire_donnees_lua(donnees, captions, self.reglages_modele(), self.remplacer.get(),
                           anim=self.anim.get())
        n = len(captions)
        res = bridge.envoyer("add_captions", timeout=900, data=donnees,
                             sur_progres=lambda v: self.ui(self._avancer, titre, v, f"Titre {round(v * n)} sur {n}"))
        if res.get("rates", "0") != "0":
            self.ui(self._fin, f"{res.get('poses')} titres posés, {res.get('rates')} en échec",
                    res.get("erreur_titre", ""), ui.ERREUR)
        else:
            self.ui(self._fin, f"{res.get('poses')} titres posés sur la piste vidéo 3",
                    "Fais défiler les phrases avec la molette, ou clique sur l'onde.")


if __name__ == "__main__":
    ui.demarrer(App, 47823, PYTHON)
