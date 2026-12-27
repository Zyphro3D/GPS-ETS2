"""Mise à jour du GPS depuis les versions publiées sur GitHub.

1. au lancement puis une fois par jour, lit maj.json et sa signature dans la dernière version publiée : rien d'autre n'est envoyé ;
2. la signature Ed25519 est contrôlée avec la clé publique livrée dans l'appli (version.py) : un fichier déposé sur GitHub sans la clé
   privée est refusé ;
3. rien n'est téléchargé sans un clic. Le paquet est contrôlé (taille, SHA-256, chemins, version) puis rangé dans maj\\nouveau ;
4. le moteur s'arrête avec le code 42 : ZGPS.exe échange les dossiers et se relance (build/launcher/maj.h). Si la nouvelle version ne
   démarre pas, il remet l'ancienne, et range la version ratée dans maj\\echec.
Les dossiers donnees\\ et cartes\\ ne sont jamais touchés.
"""
import base64
import hashlib
import io
import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
import zipfile

import ed25519
import langue
from version import CLE_MAJ, VERSION

DEPOT = "https://github.com/Zyphro3D/GPS-ETS2/releases"
CODE_SORTIE = 42  # lu par ZGPS.exe
DOSSIER = "GPS-ETS2-ATS"  # dossier unique du zip
GARDES = {"donnees", "cartes", "maj"}  # dossiers du joueur : une mise à jour ne peut pas les contenir
REQUIS = ("ZGPS.exe", "python/ZGPSMoteur.exe", "app/launcher.py", "app/version.py", "plugin/zgps_ets2.dll")
MAX_MANIFESTE, MAX_ZIP, MAX_EXTRAIT, MAX_FICHIERS = 64 << 10, 80 << 20, 400 << 20, 5000
CHAQUE = 24 * 3600


def cle(v):
    """« 0.7.0 » -> (0, 7, 0) ; ValueError sinon."""
    if not re.fullmatch(r"\d{1,5}\.\d{1,5}\.\d{1,5}", str(v)):
        raise ValueError(f"version invalide : {str(v)[:40]!r}")
    return tuple(int(x) for x in v.split("."))


def _b64(s):
    s = s.strip()
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def lire_manifeste(raw, sig, pub=None):
    """contenu de maj.json si sa signature est bonne ; ValueError sinon."""
    pub = CLE_MAJ if pub is None else pub
    try:
        ok = bool(pub) and ed25519.verify(_b64(pub), raw, _b64(sig))
    except ValueError:
        ok = False
    if not ok:
        raise ValueError("signature de la mise à jour invalide")
    m = json.loads(raw)
    if m.get("app") != "zgps":
        raise ValueError("ce fichier n'est pas une mise à jour du GPS")
    cle(m["version"])
    z = m["zip"]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.zip", z["nom"]) or not re.fullmatch(r"[0-9a-f]{64}", z["sha256"]) \
            or not 0 < int(z["taille"]) <= MAX_ZIP:
        raise ValueError("description du paquet invalide")
    return m


def telecharger(url, limite, avance=lambda n: None, delai=20):
    req = urllib.request.Request(url, headers={"User-Agent": "ZGPS/" + VERSION})
    out = io.BytesIO()
    with urllib.request.urlopen(req, timeout=delai) as r:
        while True:
            b = r.read(1 << 16)
            if not b:
                return out.getvalue()
            out.write(b)
            if out.tell() > limite:
                raise ValueError("fichier trop volumineux")
            avance(out.tell())


def extraire(data, dest, version):
    """range le contenu du zip dans dest ; ValueError si un chemin sort du dossier, vise les données du joueur, ou s'il manque un fichier."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        if len(infos) > MAX_FICHIERS or sum(i.file_size for i in infos) > MAX_EXTRAIT:
            raise ValueError("archive anormale")
        noms = {}
        for i in infos:
            p = i.filename.split("/")
            # Windows ignore points et espaces en fin de nom, et lit « : » comme un flux : noms refusés
            if len(p) < 2 or p[0] != DOSSIER or any(x in ("", ".", "..") or re.search(r'[\\:*?"<>|\x00-\x1f]|[. ]$', x) for x in p) \
                    or p[1].lower() in GARDES:
                raise ValueError(f"chemin refusé : {i.filename[:80]}")
            noms["/".join(p[1:])] = i
        manque = [r for r in REQUIS if r not in noms]
        if manque:
            raise ValueError("paquet incomplet : " + ", ".join(manque))
        if f'VERSION = "{version}"' not in z.read(noms["app/version.py"]).decode("utf-8").splitlines():
            raise ValueError("la version du paquet n'est pas celle annoncée")
        for nom, i in noms.items():
            f = os.path.join(dest, *nom.split("/"))
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with z.open(i) as s, open(f, "wb") as o:
                shutil.copyfileobj(s, o)


class Updater:
    """root : dossier du GPS ; installable : lancé par ZGPS.exe, seul à savoir remplacer les dossiers."""

    def __init__(self, root, installable, sortir=os._exit, base=DEPOT):
        self.root, self.maj, self.installable = root, os.path.join(root, "maj"), installable
        self.sortir, self.base = sortir, base
        self.lock, self.travail = threading.Lock(), threading.Lock()
        self.m, self.texte, self.phase = None, ("", ()), "repos"
        self.ratee = self._ratee()

    def _ratee(self):
        """version que ZGPS.exe a dû retirer parce qu'elle ne démarrait pas."""
        try:
            with open(os.path.join(self.maj, "echec", "app", "version.py"), encoding="utf-8") as f:
                return re.search(r'^VERSION = "([\d.]+)"', f.read(), re.M).group(1)
        except (OSError, AttributeError):
            return None

    def _dire(self, phase, texte, *valeurs):
        """texte : clé de langue.EN, {} pour les valeurs ; traduit à la lecture, chaque appareil ayant sa langue."""
        with self.lock:
            self.phase, self.texte = phase, (texte, valeurs)

    def etat(self, lang="fr"):
        """pour la page du PC."""
        with self.lock:
            dispo = self.m is not None and self.phase in ("dispo", "erreur")
            texte, valeurs = self.texte
            notes = self.m and (lang == "en" and self.m.get("notes_en") or self.m.get("notes"))
            return {"texte": langue.tr(lang, texte).format(*valeurs), "phase": self.phase, "prete": dispo and self.installable,
                    "version": self.m["version"] if self.m else None,
                    "notes": [str(n)[:300] for n in (notes or [])[:20]]}

    def chercher(self):
        """lit la dernière version publiée ; jamais d'exception : sans internet, le GPS marche pareil."""
        if not self.travail.acquire(blocking=False):
            return False
        try:
            self._dire("cherche", "Recherche d'une mise à jour…")
            b = self.base + "/latest/download/maj.json"
            raw = telecharger(b, MAX_MANIFESTE)
            m = lire_manifeste(raw, telecharger(b + ".sig", 1024).decode("ascii"))
            if cle(m["version"]) <= cle(VERSION):
                self.m = None
                self._dire("a_jour", "Le GPS est à jour.")
            else:
                self.m = m
                self._dire("dispo", "Version {} disponible. Elle n'a pas démarré la dernière fois : l'ancienne version a été remise."
                           if m["version"] == self.ratee else "Version {} disponible.", m["version"])
        except urllib.error.HTTPError as e:
            self._dire("erreur", "Aucune version publiée pour l'instant." if e.code == 404 else "GitHub a répondu par l'erreur {}.", e.code)
        except OSError as e:
            print(f"mise à jour : GitHub injoignable ({e})", flush=True)
            self._dire("erreur", "Impossible de joindre GitHub. Le GPS fonctionne normalement.")
        except Exception as e:
            print(f"mise à jour : refusée ({type(e).__name__} : {e})", flush=True)
            self.m = None
            self._dire("erreur", "Mise à jour refusée : le fichier publié n'est pas valide.")
        finally:
            self.travail.release()
        return True

    def installer(self):
        """télécharge, contrôle et range le paquet, puis arrête le moteur : ZGPS.exe fait l'échange."""
        m = self.m
        if not (m and self.installable) or not self.travail.acquire(blocking=False):
            return False
        try:
            z = m["zip"]
            taille = int(z["taille"])
            self._dire("telecharge", "Téléchargement…")
            data = telecharger(f"{self.base}/download/v{m['version']}/{z['nom']}", taille,
                               lambda n: self._dire("telecharge", "Téléchargement : {} %", 100 * n // taille))
            if len(data) != taille or hashlib.sha256(data).hexdigest() != z["sha256"]:
                raise ValueError("empreinte du paquet incorrecte")
            self._dire("telecharge", "Installation, le GPS va redémarrer…")
            tmp, pret = os.path.join(self.maj, "nouveau.tmp"), os.path.join(self.maj, "nouveau")
            for d in (tmp, pret, os.path.join(self.maj, "ancien"), os.path.join(self.maj, "echec")):
                if os.path.exists(d):
                    shutil.rmtree(d)
            extraire(data, tmp, m["version"])
            os.replace(tmp, pret)
            print(f"mise à jour {m['version']} prête, arrêt du moteur", flush=True)
            time.sleep(1.5)  # la page du PC a le temps d'afficher le message
            self.sortir(CODE_SORTIE)
        except OSError as e:
            print(f"mise à jour : échec ({e})", flush=True)
            self._dire("erreur", "La mise à jour n'a pas pu être téléchargée ou rangée. Réessaie plus tard.")
        except Exception as e:
            print(f"mise à jour : refusée ({type(e).__name__} : {e})", flush=True)
            self._dire("erreur", "Mise à jour refusée : le paquet téléchargé n'est pas valide.")
        finally:
            self.travail.release()
        return True

    def action(self, act):
        """clic sur la page du PC ; le travail se fait à côté, la page suit l'état."""
        if act == "update_apply" and not (self.m and self.installable):
            return False
        threading.Thread(target=self.chercher if act == "update_check" else self.installer, daemon=True).start()
        return True

    def surveiller(self):
        def boucle():
            while True:
                if self.phase != "telecharge":
                    self.chercher()
                time.sleep(CHAQUE)
        threading.Thread(target=boucle, daemon=True).start()
