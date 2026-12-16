"""Fichier de diagnostic à envoyer quand le GPS ne marche pas chez quelqu'un.

Il rassemble ce qu'on redemande toujours : version, jeux trouvés, mods de carte actifs, résultat de la
construction de la carte (versions des secteurs comprises : les mods en gardent souvent une plus ancienne
que le jeu) et ce que dit le navigateur du téléphone. Rien n'est envoyé : le fichier est écrit sur le PC,
le joueur l'envoie s'il le veut.

Le nom du compte Windows et les adresses du réseau local sont remplacés avant écriture : le fichier est
fait pour être transmis.
"""
import json
import os
import platform
import re
import sys
import time

import version

HERE = os.path.dirname(os.path.abspath(__file__))
CARTES = HERE          # dossier des cartes et des journaux de construction (le lanceur le règle)
DONNEES = os.path.join(HERE, "donnees")

_NOTES = []            # dernières notes du lanceur et du serveur (anneau)
_APPAREILS = {}        # ce que les navigateurs des téléphones ont dit d'eux-mêmes
MAX_NOTES = 300


def note(txt):
    """ligne à garder pour le diagnostic (démarrage, erreur, mod illisible…)."""
    _NOTES.append(time.strftime("%d/%m %H:%M:%S ") + str(txt).rstrip())
    del _NOTES[:-MAX_NOTES]


def appareil(ip, info):
    """ce qu'un téléphone appairé dit de lui-même (une entrée par appareil, la dernière gagne)."""
    if isinstance(info, dict):
        _APPAREILS[str(ip)] = {"vu": time.strftime("%d/%m %H:%M"),
                               **{k: str(info[k])[:120] for k in ("ua", "ecran", "mode", "plein_ecran", "plein_ecran_obtenu", "autonome", "sur") if k in info}}
        del_vieux = sorted(_APPAREILS, key=lambda k: _APPAREILS[k]["vu"])[:-5]
        for k in del_vieux:
            _APPAREILS.pop(k, None)


def _masque(t):
    """enlève ce qui identifie la machine : compte Windows et adresses du réseau local."""
    user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    if user:
        t = re.sub(re.escape(user), "<utilisateur>", t, flags=re.I)
    return re.sub(r"\b(?:10|127|172|192)\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", "<adresse-locale>", t)


def _lire(p, fin=40):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            lignes = f.readlines()
        return "".join(lignes[-fin:]).rstrip()
    except OSError as e:
        return f"(illisible : {e})"


def _taille(p):
    try:
        s = os.stat(p)
        return f"{s.st_size / 1e6:.1f} Mo, {time.strftime('%d/%m/%Y %H:%M', time.localtime(s.st_mtime))}"
    except OSError:
        return "absent"


def texte(etat=None):
    """le rapport entier. etat : ce que le lanceur sait déjà (jeux, cartes, mods), facultatif."""
    L = [f"GPS Zyphro {version.VERSION} — diagnostic du {time.strftime('%d/%m/%Y %H:%M')}",
         f"Système : {platform.platform()} ; Python {sys.version.split()[0]}",
         ""]
    etat = etat or {}
    jeux = etat.get("jeux") or {}
    L.append("JEUX")
    if not jeux:
        L.append("  aucun jeu repéré (ETS2 ou ATS installés ? lancés ?)")
    for g, d in sorted(jeux.items()):
        L.append(f"  {g} : {d}")
    L.append("")

    L.append("CARTES ET MODS")
    cartes = etat.get("cartes") or {}
    for g in ("ets2", "ats"):
        carte = cartes.get(g) or os.path.join(CARTES, f"gps_map_{g}.json")
        if not os.path.exists(carte) and g not in jeux:
            continue
        L.append(f"  {g} : carte {_taille(carte)}")
        mj = os.path.join(CARTES, f"mods_{g}.json")
        if os.path.exists(mj):
            try:
                with open(mj, encoding="utf-8") as f:
                    m = json.load(f)
                mods = m.get("mods", m) if isinstance(m, dict) else m
                L.append(f"    mods actifs : {len(mods)}")
                for p in (mods or [])[:40]:
                    chemin = p if isinstance(p, str) else str(p)
                    L.append(f"      {os.path.basename(chemin)} ({_taille(chemin)})")
                if isinstance(m, dict) and m.get("dossier"):
                    L.append(f"    dossier du jeu (option -homedir) : {m['dossier']}")
            except (OSError, ValueError) as e:
                L.append(f"    mods : liste illisible ({e})")
        else:
            L.append("    mods : aucun (profil jamais ouvert, ou jeu sans mod)")
        log = os.path.join(CARTES, f"build_map_{g}.log")
        if os.path.exists(log):
            L.append(f"    dernière construction ({_taille(log)}) :")
            L += ["      " + x for x in _lire(log).splitlines()]
    L.append("")

    L.append("TÉLÉPHONES ET TABLETTES")
    if not _APPAREILS:
        L.append("  aucun appareil n'a encore ouvert la page de guidage")
    for ip, a in _APPAREILS.items():
        L.append(f"  {ip} (vu {a.get('vu')})")
        for k in ("ua", "ecran", "mode", "plein_ecran", "plein_ecran_obtenu", "autonome", "sur"):
            if k in a:
                L.append(f"    {k} : {a[k]}")
    L.append("")

    L.append("JOURNAL DU GPS")
    L += ["  " + x for x in (_NOTES[-120:] or ["(rien)"])]
    t = _masque("\n".join(L)) + "\n"
    if "#mods_secteurs" in t:   # des coins de carte manquent : les octets de ces secteurs sont ce qui manque pour les lire
        t += ("\nÀ ENVOYER AUSSI : des secteurs de mods n'ont pas pu être lus (#mods_secteurs ci-dessus).\n"
              "Sur la page du PC, bouton « Enregistrer les secteurs illisibles » : ce fichier permet d'ajouter leur version au GPS.\n")
    return t


def ecrire(etat=None):
    """écrit le fichier à côté des cartes et renvoie son chemin."""
    p = os.path.join(CARTES, "diagnostic.txt")
    with open(p, "w", encoding="utf-8") as f:
        f.write(texte(etat))
    return p
