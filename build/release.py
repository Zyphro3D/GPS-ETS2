#!/usr/bin/env python3
"""Prépare une version signée du GPS dans dist/release : GPS-ETS2-ATS.zip, maj.json, maj.json.sig. Ne publie rien.

  build/release.py            construit le paquet, le signe et contrôle le résultat comme le fera l'appli
  build/release.py --cle      crée la clé privée (une seule fois) et écrit la clé publique dans app/version.py
Version : app/version.py ; notes : section « ## <version> » de CHANGELOG.md (lignes « - »).
Clé privée : ~/.config/zgps-release/update.key (ou ZGPS_CLE), hors du dépôt. Perdue, plus aucune version installée ne pourrait se mettre à jour.
Besoin de « cryptography » sur la machine de publication seulement.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

from cryptography.hazmat.primitives import serialization as S
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLE = os.environ.get("ZGPS_CLE") or os.path.expanduser("~/.config/zgps-release/update.key")
VPY = os.path.join(ROOT, "app", "version.py")
sys.path.insert(0, os.path.join(ROOT, "app"))


def b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def publique(k):
    return b64(k.public_key().public_bytes(S.Encoding.Raw, S.PublicFormat.Raw))


def charger(chemin=CLE):
    with open(chemin) as f:
        s = f.read().strip()
    return Ed25519PrivateKey.from_private_bytes(base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)))


def creer_cle():
    if os.path.exists(CLE):
        sys.exit(f"{CLE} existe déjà : rien n'est changé.")
    os.makedirs(os.path.dirname(CLE), mode=0o700, exist_ok=True)
    k = Ed25519PrivateKey.generate()
    with open(os.open(CLE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(b64(k.private_bytes(S.Encoding.Raw, S.PrivateFormat.Raw, S.NoEncryption())) + "\n")
    with open(VPY, encoding="utf-8") as f:
        s = f.read()
    with open(VPY, "w", encoding="utf-8") as f:
        f.write(re.sub(r'^CLE_MAJ = ".*"$', f'CLE_MAJ = "{publique(k)}"', s, flags=re.M))
    print(f"clé privée : {CLE} (0600), à sauvegarder ; clé publique écrite dans app/version.py")


EN = "EN : "   # une ligne « - EN : … » du CHANGELOG va dans les notes montrées en anglais


def notes(version, texte):
    m = re.search(rf"^## {re.escape(version)}\b.*?\n(.*?)(?=^## |\Z)", texte, re.M | re.S)
    return [x[2:].strip() for x in m.group(1).splitlines() if x.startswith("- ")] if m else []


def signer(zip_, version, lignes, k, dest):
    """écrit maj.json et maj.json.sig à côté du zip."""
    with open(zip_, "rb") as f:
        data = f.read()
    raw = json.dumps({"app": "zgps", "version": version, "date": time.strftime("%Y-%m-%d"), "notes": [x for x in lignes if not x.startswith(EN)], "notes_en": [x[len(EN):] for x in lignes if x.startswith(EN)],
                      "zip": {"nom": os.path.basename(zip_), "taille": len(data), "sha256": hashlib.sha256(data).hexdigest()}},
                     ensure_ascii=False, indent=1).encode("utf-8")
    sig = b64(k.sign(raw))
    for nom, b in (("maj.json", raw), ("maj.json.sig", sig.encode())):
        with open(os.path.join(dest, nom), "wb") as f:
            f.write(b)
    return raw, sig, data


def main():
    if "--cle" in sys.argv:
        return creer_cle()
    import update
    from version import CLE_MAJ, VERSION
    k = charger()
    if publique(k) != CLE_MAJ:
        sys.exit("la clé privée ne correspond pas à CLE_MAJ (app/version.py) : les GPS installés refuseraient cette version.")
    with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
        lignes = notes(VERSION, f.read())
    if not lignes:
        sys.exit(f"CHANGELOG.md n'a pas de section « ## {VERSION} » avec des lignes « - ».")
    subprocess.run([os.path.join(ROOT, "build", "package.sh")], check=True, stdout=subprocess.DEVNULL)
    dest = os.path.join(ROOT, "dist", "release")
    os.makedirs(dest, exist_ok=True)
    z = shutil.copy(os.path.join(ROOT, "dist", "GPS-ETS2-ATS.zip"), dest)
    raw, sig, data = signer(z, VERSION, lignes, k, dest)
    update.lire_manifeste(raw, sig)  # mêmes contrôles que chez le joueur
    with tempfile.TemporaryDirectory() as t:
        update.extraire(data, t, VERSION)
    print(f"version {VERSION} prête et contrôlée : {dest}")
    print(f"publication (étiquette v{VERSION}, les trois fichiers) : à faire à la main, après accord.")


if __name__ == "__main__":
    main()
