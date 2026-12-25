"""Génère les logos des deux outils :

- farfamask/icon.ico   : une silhouette découpée dans un film rouge rubis
- farfascript/icon.ico : l'onde de la voix au-dessus d'un sous-titre jaune

Dessinés en 1024 px puis réduits (anticrénelage).
"""
import os

from PIL import Image, ImageChops, ImageDraw

S = 1024
GRAPHITE = (32, 32, 32, 255)
CLAIR = (238, 238, 236, 255)
RUBIS = (214, 58, 50, 255)
JAUNE = (242, 201, 76, 255)
RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def carte(couleur):
    forme = Image.new("L", (S, S), 0)
    ImageDraw.Draw(forme).rounded_rectangle((40, 40, S - 40, S - 40), radius=190, fill=255)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(couleur, (0, 0), forme)
    return img, forme


def farfamask():
    img, forme = carte(RUBIS)
    sujet = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(sujet)
    d.ellipse((352, 200, 672, 520), fill=255)
    d.ellipse((190, 580, 834, 1240), fill=255)
    img.paste(CLAIR, (0, 0), ImageChops.multiply(sujet, forme))
    return img


def farfascript():
    img, _ = carte(GRAPHITE)
    d = ImageDraw.Draw(img)
    for i, h in enumerate((200, 420, 280, 400)):
        x = 190 + i * 182
        d.rounded_rectangle((x, 370 - h // 2, x + 98, 370 + h // 2), radius=40, fill=CLAIR)
    d.rounded_rectangle((170, 680, S - 170, 830), radius=40, fill=JAUNE)
    return img


if __name__ == "__main__":
    for nom, dessin in (("farfascript", farfascript), ("farfamask", farfamask)):
        sortie = os.path.join(RACINE, nom, "icon.ico")
        dessin().resize((256, 256), Image.LANCZOS).save(
            sortie, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
        print(sortie)
