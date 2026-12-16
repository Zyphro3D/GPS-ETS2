"""Mods de carte actifs dans ETS2/ATS (ProMods…), lus dans le journal du jeu. Lecture seule : ni le profil ni les mods ne sont modifiés.

Le jeu monte les mods quand un profil est choisi et l'écrit dans Documents\\<jeu>\\game.log.txt :
    [mods] Active 2 mods (local: 2, workshop: 0)
    [fs] device C:/…/mod/ma_carte.scs mounted to mod pool.
L'ordre du journal est l'ordre de montage : pour un même fichier, le dernier mod l'emporte, et tout mod l'emporte sur le jeu.
"""
import os
import re

import hashfs

DOSSIERS = {"ets2": "Euro Truck Simulator 2", "ats": "American Truck Simulator"}
MONTE = re.compile(r"\[fs\] device (.+?) mounted to mod pool\.?\s*$")


def documents():
    """dossier Documents de Windows (il peut être dans OneDrive ou sur un autre disque)."""
    if os.name == "nt":
        import ctypes
        b = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, b) == 0 and b.value:  # CSIDL_PERSONAL
            return b.value
    return os.path.join(os.path.expanduser("~"), "Documents")


def homedir(args):
    """dossier choisi par l'option de lancement « -homedir E:/Mods » ; None sans elle (le jeu prend alors Documents)."""
    for i, a in enumerate(args[:-1]):
        if a.lower() == "-homedir" and os.path.isabs(args[i + 1]):
            return args[i + 1]
    return None


def lire_journal(lignes):
    """chemins des mods montés pour le dernier profil ouvert, dans l'ordre ; None tant qu'aucun profil n'a été ouvert dans ce journal."""
    sur, cours = None, []
    for li in lignes:
        if "mod" not in li and "save" not in li and "profile" not in li:  # journal de plusieurs Mo avec beaucoup de mods
            continue
        m = MONTE.search(li)
        if m:
            cours.append(m.group(1))
        elif "New profile selected" in li or "[mods] Active " in li:
            cours = []
        elif "[ufs] mod pool:" in li or "Loading save." in li:  # montage terminé (ou profil sans mod)
            sur = list(cours)
    return sur


def journal(jeu, docs=None):
    return os.path.join(docs or documents(), DOSSIERS[jeu], "game.log.txt")


def actifs(jeu, docs=None):
    """chemins des mods actifs du jeu, ou None si le journal ne le dit pas (jamais lancé, profil pas encore choisi)."""
    try:
        with open(journal(jeu, docs), encoding="utf-8", errors="replace") as f:
            return lire_journal(f)
    except OSError:
        return None


CHEMINS_CARTE = ("map", "map/europe", "map/usa", "map/europe.mbd", "map/usa.mbd")


def contient_carte(a):
    """l'archive ouverte apporte-t-elle de la carte ? Par la liste racine quand elle est là, sinon en cherchant les chemins
    connus par leur empreinte : plusieurs gros mods (ProMods) retirent la liste des dossiers, l'archive reste lisible."""
    if any(a.listdir("")):
        return any(a.listdir("map"))
    sonde = getattr(a, "has", None) or a.has_file
    return any(sonde(c) for c in CHEMINS_CARTE)


def de_carte(chemins):
    """(mods à ajouter à la carte, noms des mods illisibles). Liste vide si aucun mod lisible ne contient de carte :
    un mod de camion ou de son ne fait pas refaire la carte."""
    lus, rates, carte = [], [], False
    for c in chemins:
        try:
            a = hashfs.ouvrir(c)
            try:
                carte = contient_carte(a) or carte
            finally:
                a.fermer()
            lus.append(c)
        except (OSError, ValueError) as e:
            print(f"  mod illisible : {os.path.basename(c)} ({e})")
            rates.append(os.path.basename(c))
    return (lus if carte else []), rates
