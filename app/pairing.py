"""Appairage des téléphones et tablettes du GPS ETS2/ATS, et garde réseau du serveur (bibliothèque standard seule).

Déroulé :
1. Le PC affiche une invitation : un code QR (adresse + jeton à usage limité, 10 min) et un code à 6 chiffres pour qui tape l'adresse à la main.
2. Le téléphone prouve qu'il voit l'écran du PC (jeton du QR ou code tapé) : une demande est créée, avec un code de validation à 6 chiffres
   affiché sur le téléphone ET sur le PC.
3. Sur le PC, le joueur compare les deux codes et clique « Autoriser » : le téléphone reçoit son cookie de session.
   Un voisin du Wi-Fi qui intercepterait le jeton ne peut donc pas s'autoriser seul.
Le serveur ne garde que l'empreinte SHA-256 des secrets de session (fichier appareils.json). Révocation à tout moment depuis le PC.
"""
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import threading
import time

import langue

INVITE_TTL = 600.0  # durée de vie d'une invitation (QR + code)
INVITE_RENEW = 120.0  # la page du PC en redemande une quand il reste moins que ça
REQ_TTL = 120.0  # une demande non tranchée expire
MAX_PENDING = 3
FAIL_MAX, FAIL_WINDOW = 5, 300.0  # essais ratés par adresse
GLOBAL_FAIL_MAX = 30  # essais ratés au total dans la fenêtre : l'invitation est changée
SESSION_DAYS = 365
SEEN_EVERY = 60.0  # date de dernière visite écrite au plus une fois par minute et par appareil
COOKIE = "zgps"
NAME_MAX = 40


def is_local_client(ip):
    """vrai pour une adresse du réseau local ou de ce PC (privée, lien local, boucle locale) : le GPS ne répond à personne d'autre."""
    try:
        a = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return False
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    return a.is_loopback or a.is_link_local or (a.is_private and not a.is_unspecified)


def is_loopback(ip):
    try:
        a = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return False
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    return a.is_loopback


def host_ok(host):
    """en-tête Host accepté : adresse IP, localhost, nom de ce PC ou nom en .local (protection contre le « DNS rebinding »)."""
    h = (host or "").strip().lower()
    if h.startswith("["):  # IPv6 : [adresse]:port
        h = h[1:].split("]", 1)[0]
    elif h.count(":") == 1:
        h = h.rsplit(":", 1)[0]
    if not h or len(h) > 255:
        return False
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        pass
    return h in ("localhost", socket.gethostname().lower()) or bool(re.fullmatch(r"[a-z0-9-]{1,63}\.local", h))


def device_name(ua, lang="fr"):
    """nom lisible d'un appareil d'après son navigateur (le joueur peut le renommer)."""
    ua = ua or ""
    for pat, name in ((r"iPad", "iPad"), (r"iPhone", "iPhone"), (r"Android.*Mobile", "Téléphone Android"), (r"Android", "Tablette Android"),
                      (r"Windows", "PC Windows"), (r"Macintosh", "Mac"), (r"Linux", "Linux"), (r"CrOS", "Chromebook")):
        if re.search(pat, ua):
            base = name
            break
    else:
        base = "Appareil"
    base = langue.tr(lang, base)
    for pat, br in ((r"Edg/", "Edge"), (r"Firefox/|FxiOS", "Firefox"), (r"SamsungBrowser", "Samsung Internet"), (r"Chrome/|CriOS", "Chrome"), (r"Safari/", "Safari")):
        if re.search(pat, ua):
            return f"{base} · {br}"
    return base


def clean_name(s):
    s = re.sub(r"[\x00-\x1f\x7f<>\"'&]", "", str(s or "")).strip()
    return s[:NAME_MAX]


def _h(secret):
    return hashlib.sha256(secret.encode("ascii", "replace")).hexdigest()


def _six():
    return f"{secrets.randbelow(1000000):06d}"


class Pairing:
    def __init__(self, store, on_request=None, now=time.time):
        self.store = store
        self.on_request = on_request  # appelé (sans verrou) quand une demande arrive : le lanceur rouvre la fenêtre du PC
        self.now = now
        self.lock = threading.Lock()
        self.invite = None  # {'token', 'code', 'exp'}
        self.pending = {}  # rid -> {'secret', 'confirm', 'name', 'ip', 'exp', 'state', 'cookie'}
        self.fails = {}  # ip -> [horodatages]
        self.devices = {}
        self._dirty_seen = 0.0
        self._load()

    # ---------- appareils (fichier)
    def _load(self):
        try:
            with open(self.store, encoding="utf-8") as f:
                d = json.load(f)
            self.devices = {k: v for k, v in d.get("devices", {}).items() if re.fullmatch(r"[A-Za-z0-9_-]{8,32}", k) and isinstance(v, dict) and "hash" in v}
        except (OSError, ValueError, AttributeError):
            self.devices = {}

    def _save(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.store)), exist_ok=True)
        tmp = self.store + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"devices": self.devices}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.store)

    # ---------- invitation affichée sur le PC
    def current_invite(self, force=False):
        with self.lock:
            t = self.now()
            if force or not self.invite or self.invite["exp"] - t < INVITE_RENEW:
                self.invite = {"token": secrets.token_urlsafe(16), "code": _six(), "exp": t + INVITE_TTL}
            return dict(self.invite)

    def _fail(self, ip, t):
        lst = [x for x in self.fails.get(ip, []) if t - x < FAIL_WINDOW]
        lst.append(t)
        self.fails[ip] = lst
        total = sum(len([x for x in v if t - x < FAIL_WINDOW]) for v in self.fails.values())
        if total >= GLOBAL_FAIL_MAX:  # quelqu'un essaie au hasard : l'invitation affichée change, les essais repartent de zéro
            self.invite = None
            self.fails = {}

    def _blocked(self, ip, t):
        lst = [x for x in self.fails.get(ip, []) if t - x < FAIL_WINDOW]
        if len(lst) >= FAIL_MAX:
            return int(FAIL_WINDOW - (t - lst[0])) + 1
        return 0

    def start(self, ip, ua, token=None, code=None, lang="fr"):
        """le téléphone présente le jeton du QR ou le code tapé. Renvoie (statut HTTP, réponse)."""
        notify = False
        with self.lock:
            t = self.now()
            wait = self._blocked(ip, t)
            if wait:
                return 429, {"erreur": "trop d'essais", "attendre": wait}
            inv = self.invite
            ok = False
            if inv and inv["exp"] > t:
                if isinstance(token, str) and token:
                    ok = hmac.compare_digest(token.encode("utf-8", "replace"), inv["token"].encode())
                elif isinstance(code, str) and re.fullmatch(r"\d{6}", code.replace(" ", "")):
                    ok = hmac.compare_digest(code.replace(" ", "").encode(), inv["code"].encode())
            if not ok:
                self._fail(ip, t)
                return 403, {"erreur": "code ou QR expiré ou incorrect"}
            self.pending = {k: v for k, v in self.pending.items() if v["exp"] > t or v["state"] == "ok" and v["exp"] + 30 > t}
            for k, v in list(self.pending.items()):  # un même appareil qui recommence remplace sa demande
                if v["ip"] == ip and v["state"] == "attente":
                    del self.pending[k]
            if sum(1 for v in self.pending.values() if v["state"] == "attente") >= MAX_PENDING:
                return 429, {"erreur": "trop de demandes en attente sur le PC", "attendre": int(REQ_TTL)}
            rid, sec = secrets.token_urlsafe(9), secrets.token_urlsafe(24)
            self.pending[rid] = {"secret": _h(sec), "confirm": _six(), "name": device_name(ua, lang), "ip": ip, "exp": t + REQ_TTL, "state": "attente", "cookie": None}
            confirm = self.pending[rid]["confirm"]
            notify = True
        if notify and self.on_request:
            try:
                self.on_request()
            except Exception:
                pass
        return 200, {"rid": rid, "secret": sec, "confirm": confirm, "ttl": int(REQ_TTL)}

    def wait(self, rid, secret):
        """le téléphone demande où en est sa demande. Renvoie (réponse, cookie à poser ou None)."""
        with self.lock:
            t = self.now()
            p = self.pending.get(rid) if isinstance(rid, str) else None
            if not p or not isinstance(secret, str) or not hmac.compare_digest(_h(secret), p["secret"]):
                return {"etat": "inconnue"}, None
            if p["state"] == "attente" and p["exp"] <= t:
                del self.pending[rid]
                return {"etat": "expiree"}, None
            if p["state"] == "refusee":
                del self.pending[rid]
                return {"etat": "refusee"}, None
            if p["state"] == "ok":
                del self.pending[rid]  # le cookie n'est remis qu'une fois
                return {"etat": "ok"}, p["cookie"]
            return {"etat": "attente", "reste": int(p["exp"] - t)}, None

    def decide(self, rid, allow, name=None):
        """le joueur tranche sur le PC."""
        with self.lock:
            t = self.now()
            p = self.pending.get(rid)
            if not p or p["state"] != "attente" or p["exp"] <= t:
                return False
            if not allow:
                p["state"], p["exp"] = "refusee", t + 30
                return True
            did, sec = secrets.token_urlsafe(12), secrets.token_urlsafe(32)
            self.devices[did] = {"hash": _h(sec), "name": clean_name(name) or p["name"], "created": int(t), "seen": int(t), "ip": p["ip"]}
            self._save()
            p["state"], p["exp"], p["cookie"] = "ok", t + 30, f"{did}.{sec}"
            self.invite = None  # invitation utilisée : une nouvelle s'affiche
            return True

    # ---------- sessions
    def check_cookie(self, header, ip=None):
        """identifiant de l'appareil si le cookie de session est valide, sinon None."""
        val = None
        for part in (header or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE:
                val = v
        if not val or "." not in val or len(val) > 120:
            return None
        did, _, sec = val.partition(".")
        with self.lock:
            d = self.devices.get(did)
            if not d or not hmac.compare_digest(_h(sec), d["hash"]):
                return None
            t = self.now()
            if t - d.get("seen", 0) > SEEN_EVERY:
                d["seen"], d["ip"] = int(t), ip or d.get("ip")
                try:
                    self._save()
                except OSError:
                    pass
            return did

    @staticmethod
    def cookie_header(value):
        return f"{COOKIE}={value}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_DAYS * 86400}"

    def revoke(self, did):
        with self.lock:
            if self.devices.pop(did, None) is None:
                return False
            self._save()
            return True

    def rename(self, did, name):
        with self.lock:
            n = clean_name(name)
            if did not in self.devices or not n:
                return False
            self.devices[did]["name"] = n
            self._save()
            return True

    def snapshot(self):
        """état pour la page du PC (jamais de secret ni d'empreinte)."""
        with self.lock:
            t = self.now()
            pend = [{"rid": k, "name": v["name"], "ip": v["ip"], "confirm": v["confirm"], "reste": int(v["exp"] - t)}
                    for k, v in self.pending.items() if v["state"] == "attente" and v["exp"] > t]
            devs = sorted(({"id": k, "name": v.get("name", ""), "created": v.get("created"), "seen": v.get("seen"), "ip": v.get("ip")}
                           for k, v in self.devices.items()), key=lambda d: -(d["seen"] or 0))
            return {"pending": pend, "devices": devs}
