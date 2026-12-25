"""Surveillant discret : ouvre farfascript quand le script farfascript démarre le pont dans DaVinci.

Le pont écrit FSStart dans bridge/FSStart.txt (DaVinci 21.1.2+) ou Fusion.prefs ; un nouveau jeton = un nouveau démarrage.
"""
import glob
import os
import re
import subprocess
import time

DOSSIER = os.path.dirname(os.path.abspath(__file__))
PYTHONW = os.path.join(DOSSIER, "venv", "Scripts", "pythonw.exe")
APP = os.path.join(DOSSIER, "app.pyw")
SIGNAL = os.path.join(DOSSIER, "bridge", "FSStart.txt")
PREFS_GLOB = os.path.join(os.environ.get("APPDATA", ""), "Blackmagic Design", "DaVinci Resolve",
                          "Support", "Fusion", "Profiles", "*", "Fusion.prefs")


def signaux():
    """Jetons de démarrage présents dans les deux canaux."""
    jetons = set()
    try:
        with open(SIGNAL, "rb") as h:
            texte = h.read()
        if texte.endswith(b"\n"):  # sinon écriture en cours
            jetons.add(texte.strip())
    except OSError:
        pass
    try:
        with open(max(glob.glob(PREFS_GLOB), key=os.path.getmtime), "rb") as h:
            jetons.update(re.findall(rb'FSStart = "([^"]*)"', h.read())[-1:])
    except (OSError, ValueError):
        pass
    return jetons - {b""}


def main():
    # Mutex simple : une seule instance du surveillant
    import socket
    verrou = socket.socket()
    try:
        verrou.bind(("127.0.0.1", 47821))
    except OSError:
        return
    vus = signaux()
    while True:
        time.sleep(1)
        nouveaux = signaux() - vus
        if nouveaux:
            vus |= nouveaux
            subprocess.Popen([PYTHONW, APP], cwd=DOSSIER)


main()
