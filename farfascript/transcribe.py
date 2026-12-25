"""Transcription audio -> SRT : faster-whisper en local (GPU) ou API OpenAI si une clé est
enregistrée dans .env (bouton Paramètres de l'application)."""
import os
import sys
import site
import argparse
import json
import uuid
import urllib.error
import urllib.request
from types import SimpleNamespace

DOSSIER = os.path.dirname(os.path.abspath(__file__))
ENV = os.path.join(DOSSIER, ".env")


def cle_api():
    """Clé OpenAI lue dans .env (vide = mode local)."""
    if os.path.exists(ENV):
        with open(ENV, encoding="utf-8") as f:
            for ligne in f:
                k, _, v = ligne.partition("=")
                if k.strip() == "OPENAI_API_KEY":
                    return v.strip().strip('"')
    return ""


def _ajouter_dll_cuda():
    # Les DLL cuBLAS/cuDNN sont installées via pip (nvidia-*-cu12) dans site-packages/nvidia/*/bin
    for base in site.getsitepackages():
        nv = os.path.join(base, "nvidia")
        if os.path.isdir(nv):
            for sub in os.listdir(nv):
                b = os.path.join(nv, sub, "bin")
                if os.path.isdir(b):
                    os.add_dll_directory(b)
                    os.environ["PATH"] = b + os.pathsep + os.environ["PATH"]


# Noms renvoyés par l'API -> codes utilisés par l'application
CODES = {"french": "fr", "english": "en", "spanish": "es", "german": "de", "italian": "it",
         "portuguese": "pt", "dutch": "nl", "polish": "pl", "swedish": "sv", "greek": "el",
         "russian": "ru", "ukrainian": "uk", "turkish": "tr", "arabic": "ar", "hebrew": "he",
         "hindi": "hi", "japanese": "ja", "chinese": "zh", "korean": "ko", "thai": "th",
         "vietnamese": "vi", "indonesian": "id"}


def compresser(audio, sortie):
    """Audio -> MP3 mono 16 kHz 32 kb/s (l'API refuse plus de 25 Mo, soit ~1 h 45)."""
    import av
    with av.open(audio) as entree, av.open(sortie, "w") as cont:
        flux = cont.add_stream("mp3", rate=16000)
        flux.bit_rate = 32000
        flux.layout = "mono"
        resample = av.AudioResampler(format="s16p", layout="mono", rate=16000)
        for trame in entree.decode(audio=0):
            for t in resample.resample(trame):
                for paquet in flux.encode(t):
                    cont.mux(paquet)
        for paquet in flux.encode():
            cont.mux(paquet)
    if os.path.getsize(sortie) > 25 * 1024 * 1024:
        raise RuntimeError("Audio trop long pour l'API (max ~1 h 45) : découpe ou passe en local")


def mots_api(audio, langue, cle):
    """Transcription par l'API OpenAI. Renvoie (mots, langue) au format faster-whisper :
    chaque mot porte son espace devant et sa ponctuation (absente des mots de l'API)."""
    mp3 = os.path.splitext(audio)[0] + "_api.mp3"
    compresser(audio, mp3)
    print("PROGRES 10", flush=True)
    champs = {"model": "whisper-1", "response_format": "verbose_json",
              "timestamp_granularities[]": "word"}
    if langue:
        champs["language"] = langue
    limite = uuid.uuid4().hex
    corps = b""
    for k, v in champs.items():
        corps += f'--{limite}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    with open(mp3, "rb") as f:
        corps += (f'--{limite}\r\nContent-Disposition: form-data; name="file"; filename="audio.mp3"\r\n'
                  f"Content-Type: audio/mpeg\r\n\r\n").encode() + f.read() + f"\r\n--{limite}--\r\n".encode()
    os.remove(mp3)
    req = urllib.request.Request("https://api.openai.com/v1/audio/transcriptions", data=corps, headers={
        "Authorization": f"Bearer {cle}", "Content-Type": f"multipart/form-data; boundary={limite}"})
    try:
        with urllib.request.urlopen(req, timeout=1800) as r:
            rep = json.load(r)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")
        try:
            detail = json.loads(detail)["error"]["message"]
        except Exception:
            pass
        raise RuntimeError(f"API OpenAI ({e.code}) : {detail}") from None
    print("PROGRES 90", flush=True)
    code = CODES.get(rep.get("language", ""), langue or rep.get("language", ""))
    texte, curseur, mots = rep.get("text", ""), 0, []
    sans_espace = code in SANS_ESPACES
    for w in rep.get("words", []):
        p = texte.find(w["word"], curseur)
        mot = SimpleNamespace(word=w["word"] if sans_espace else " " + w["word"],
                              start=w["start"], end=w["end"])
        if p >= 0:
            ecart = texte[curseur:p]
            # ponctuation avant le dernier espace -> mot précédent (« va ? ») ; après -> mot courant (« ¿Qué »)
            k = max((i for i, c in enumerate(ecart) if c.isspace()), default=len(ecart))
            if mots:
                mots[-1].word += ecart[:k]
            if not sans_espace:
                mot.word = " " + ecart[k:].lstrip() + w["word"]
            curseur = p + len(w["word"])
        mots.append(mot)
    if mots:
        mots[-1].word += texte[curseur:].rstrip()
    return mots, code


def annoncer(cle, valeur):
    """Ligne lue par l'application pour dessiner la progression."""
    print(cle, json.dumps(valeur, ensure_ascii=False), flush=True)


def onde(audio, barres=360):
    """Volume de l'audio en `barres` valeurs 0..1, et durée en secondes."""
    import av
    import numpy as np
    with av.open(audio) as entree:
        resample = av.AudioResampler(format="s16", layout="mono", rate=8000)
        bouts = [t.to_ndarray()[0] for trame in entree.decode(audio=0) for t in resample.resample(trame)]
    son = np.concatenate(bouts).astype(np.float32)
    niveaux = np.array([np.sqrt(np.mean(b ** 2)) if len(b) else 0 for b in np.array_split(son, barres)])
    haut = np.percentile(niveaux, 98) or 1
    return [round(float(v), 3) for v in np.clip(niveaux / haut, 0, 1)], len(son) / 8000


def tc(s):
    ms = int(round(s * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    sec, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{sec:02},{ms:03}"


# fins de phrase, y compris la ponctuation chinoise / japonaise
FIN_PHRASE = (".", "?", "!", "…", "。", "？", "！")
# langues écrites sans espaces entre les mots
SANS_ESPACES = {"ja", "zh", "yue", "th", "lo", "my", "km", "bo"}


def decouper(mots, max_car, max_lignes, max_duree):
    """Regroupe les mots en sous-titres lisibles (coupe sur ponctuation / longueur / pause)."""
    blocs, cur = [], []

    def longueur(ws):
        return len("".join(w.word for w in ws).strip())

    for w in mots:
        if cur:
            pause = w.start - cur[-1].end
            trop_long = longueur(cur + [w]) > max_car * max_lignes
            trop_duree = w.end - cur[0].start > max_duree
            if pause > 0.8 or trop_long or trop_duree:
                blocs.append(cur)
                cur = []
        cur.append(w)
        if w.word.strip().endswith(FIN_PHRASE) and longueur(cur) > max_car * 0.5:
            blocs.append(cur)
            cur = []
    if cur:
        blocs.append(cur)
    return blocs


def decouper_phrases(mots, pause_max=0.8, duree_max=10.0):
    """Une phrase par sous-titre : coupe après . ? ! … ou sur une vraie pause.
    duree_max évite un bloc interminable quand la ponctuation manque."""
    blocs, cur = [], []
    for w in mots:
        if cur and (w.start - cur[-1].end > pause_max or w.end - cur[0].start > duree_max):
            blocs.append(cur)
            cur = []
        cur.append(w)
        if w.word.strip().endswith(FIN_PHRASE):
            blocs.append(cur)
            cur = []
    if cur:
        blocs.append(cur)
    return blocs


def mettre_en_lignes(texte, max_car, max_lignes):
    if len(texte) <= max_car or max_lignes < 2:
        return texte
    milieu = len(texte) // 2
    # coupe à l'espace le plus proche du milieu
    g = texte.rfind(" ", 0, milieu + 1)
    d = texte.find(" ", milieu)
    candidats = [i for i in (g, d) if i > 0]
    if not candidats:
        return texte
    i = min(candidats, key=lambda x: abs(x - milieu))
    return texte[:i] + "\n" + texte[i + 1:]


def mots_local(a, langue):
    """Transcription locale (faster-whisper, GPU sinon CPU)."""
    _ajouter_dll_cuda()
    from faster_whisper import WhisperModel
    try:
        modele = WhisperModel(a.modele, device="cuda", compute_type="int8_float16")
    except Exception as e:  # repli CPU si le GPU échoue
        print(f"GPU indisponible ({e}), passage sur CPU", flush=True)
        modele = WhisperModel(a.modele, device="cpu", compute_type="int8")

    segments, info = modele.transcribe(
        a.audio, language=langue, word_timestamps=True,
        vad_filter=True, beam_size=5,
    )
    total = info.duration or 1
    mots = []
    print(f"LANGUE {info.language}", flush=True)
    # sans espaces (japonais, chinois...), chaque morceau est un mot à part entière
    recoller = info.language not in SANS_ESPACES
    for seg in segments:
        for w in seg.words or []:
            # Whisper coupe parfois un mot ("j" + "'ai") : un morceau sans espace
            # devant appartient au mot précédent
            if recoller and mots and w.word and not w.word[0].isspace():
                mots[-1].word += w.word
                mots[-1].end = w.end
            else:
                mots.append(w)
        annoncer("SEGMENT", {"s": seg.start, "e": seg.end, "t": seg.text.strip()})
        print(f"PROGRES {min(100, int(seg.end / total * 100))}", flush=True)
    return mots


def zones_de_voix(audio):
    """[(début, fin)] en secondes : là où quelqu'un parle. Entre deux zones : pause ou respiration."""
    from faster_whisper.audio import decode_audio
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    reglages = VadOptions(threshold=0.5, neg_threshold=0.5, min_silence_duration_ms=150, speech_pad_ms=0)
    zones = get_speech_timestamps(decode_audio(audio), reglages)
    # le détecteur réagit environ 0,05 s après le début de la voix
    return [(max(0, z["start"] / 16000 - 0.05), z["end"] / 16000) for z in zones]


def caler_sur_voix(mots, zones):
    """Whisper étire les mots sur les silences voisins : on ramène chaque mot dans la voix."""
    pauses = list(zip([0.0] + [f for _, f in zones], [d for d, _ in zones] + [float("inf")]))
    for m in mots:
        plausible = 0.1 + 0.07 * len(m.word.strip())  # durée habituelle d'un mot de cette longueur
        for a, b in pauses:
            if m.start >= a and m.end <= b:
                break  # mot entier dans une « pause » : le détecteur l'a manqué, on n'y touche pas
            if m.start < b and m.end > a:  # à cheval : on garde le côté le plus crédible
                avant, apres = a - m.start, m.end - b
                if avant <= 0 or (apres > 0 and abs(apres - plausible) < abs(avant - plausible)):
                    m.start = b
                else:
                    m.end = a
    for m, suivant in zip(mots, mots[1:] + [None]):
        for a, _ in pauses:  # dernier mot avant une pause : il dure jusqu'à la fin de la voix
            if m.start < a and 0 < a - m.end < 1 and (suivant is None or suivant.start >= a):
                m.end = a
    # mots sans durée : ils partagent le temps du mot précédent, selon leur longueur
    i = 0
    while i < len(mots):
        j = i + 1
        while j < len(mots) and mots[j].end - mots[j].start < 0.05 and mots[j].start - mots[i].end < 0.05:
            j += 1
        groupe = mots[i:j]
        if len(groupe) > 1:
            t, fin = groupe[0].start, max(m.end for m in groupe)
            pas = (fin - t) / sum(len(m.word.strip()) for m in groupe)
            for m in groupe:
                m.start, m.end = t, t + pas * len(m.word.strip())
                t = m.end
        i = j


def main():
    p = argparse.ArgumentParser()
    p.add_argument("audio")
    p.add_argument("srt")
    p.add_argument("--langue", default="fr")
    p.add_argument("--modele", default="large-v3")
    p.add_argument("--max-car", type=int, default=42)
    p.add_argument("--max-lignes", type=int, default=2)
    p.add_argument("--max-duree", type=float, default=6.0)
    p.add_argument("--decalage", type=float, default=0.0)
    p.add_argument("--mode", choices=["bloc", "ligne", "phrase", "mot"], default="bloc")
    a = p.parse_args()

    try:
        niveaux, duree = onde(a.audio)
        annoncer("ONDE", {"niveaux": niveaux, "duree": duree})
    except Exception as e:  # simple décor : la transcription continue sans
        print(f"Onde indisponible ({e})", flush=True)

    langue = None if a.langue == "auto" else a.langue
    cle = cle_api()
    if cle:
        print("Transcription par l'API OpenAI", flush=True)
        mots, code = mots_api(a.audio, langue, cle)
        print(f"LANGUE {code}", flush=True)
        for b in decouper_phrases(mots):  # l'API répond d'un coup : tout arrive à la fin
            annoncer("SEGMENT", {"s": b[0].start, "e": b[-1].end, "t": "".join(w.word for w in b).strip()})
    else:
        mots = mots_local(a, langue)

    caler_sur_voix(mots, zones_de_voix(a.audio))

    if a.mode == "mot":
        blocs = [[w] for w in mots]
        # prolonge chaque mot jusqu'au suivant si la pause est courte (évite le clignotement)
        for i in range(len(blocs) - 1):
            w, suivant = blocs[i][0], blocs[i + 1][0]
            if 0 < suivant.start - w.end < 0.2:
                w.end = suivant.start
    elif a.mode == "phrase":
        blocs = decouper_phrases(mots)
    elif a.mode == "ligne":
        blocs = decouper(mots, a.max_car, 1, 3.5)
    else:
        blocs = decouper(mots, a.max_car, a.max_lignes, a.max_duree)
    with open(a.srt, "w", encoding="utf-8") as f:
        for n, b in enumerate(blocs, 1):
            texte = "".join(w.word for w in b).strip()
            texte = mettre_en_lignes(texte, a.max_car, a.max_lignes)
            f.write(f"{n}\n{tc(b[0].start + a.decalage)} --> {tc(b[-1].end + a.decalage)}\n{texte}\n\n")
    # Données pour les titres animés : texte + minutage de chaque mot.
    # Le texte doit être exactement la concaténation des mots (le karaoké
    # compte les caractères mot par mot), d'où le lstrip du seul premier mot.
    captions = []
    for b in blocs:
        mots_c = []
        for i, w in enumerate(b):
            txt = w.word.lstrip() if i == 0 else w.word
            mots_c.append({"s": round(w.start + a.decalage, 3), "e": round(w.end + a.decalage, 3), "w": txt})
        captions.append({"s": mots_c[0]["s"], "e": mots_c[-1]["e"],
                         "t": "".join(m["w"] for m in mots_c), "w": mots_c})
    with open(os.path.splitext(a.srt)[0] + ".json", "w", encoding="utf-8") as f:
        json.dump(captions, f, ensure_ascii=False)
    print(f"OK {len(blocs)} sous-titres", flush=True)


if __name__ == "__main__":
    sys.exit(main())
