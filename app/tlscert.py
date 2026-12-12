"""Certificats HTTPS du GPS sur le réseau local, fabriqués chez le joueur en Python pur (bibliothèque standard seule).

Pourquoi : le navigateur du téléphone n'autorise « écran toujours allumé » (Wake Lock) et l'écran d'accueil complet qu'en HTTPS.
- Une autorité locale propre à chaque PC (ECDSA P-256, 10 ans), LIMITÉE par « name constraints » aux adresses privées et aux noms .local :
  installée sur le téléphone, elle ne pourrait signer aucun vrai site, même si sa clé fuyait.
- Un certificat de serveur signé par elle (397 jours), pour les adresses IP du PC ; refait tout seul quand l'adresse change ou qu'il expire.
Sans installer l'autorité, le téléphone affiche une alerte la première fois : « Continuer » suffit (le contexte reste sûr pour Wake Lock).
Fichiers : <dossier>/ca.crt, ca.key, serveur.pem (certificat + autorité), serveur.key.
"""
import base64
import datetime
import hashlib
import ipaddress
import json
import os
import secrets

# ---------- courbe P-256 (FIPS 186-4)
P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
A = P - 3
B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
     0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)
N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


def _add(p1, p2):
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    (x1, y1), (x2, y2) = p1, p2
    if x1 == x2 and (y1 + y2) % P == 0:
        return None
    if p1 == p2:
        lam = (3 * x1 * x1 + A) * pow(2 * y1, -1, P) % P
    else:
        lam = (y2 - y1) * pow(x2 - x1, -1, P) % P
    x3 = (lam * lam - x1 - x2) % P
    return x3, (lam * (x1 - x3) - y1) % P


def _mul(k, pt=G):
    r = None
    while k:
        if k & 1:
            r = _add(r, pt)
        pt = _add(pt, pt)
        k >>= 1
    return r


def new_key():
    d = secrets.randbelow(N - 1) + 1
    return d, _mul(d)


def _sign(d, msg):
    """ECDSA-SHA256, signature DER."""
    e = int.from_bytes(hashlib.sha256(msg).digest(), "big")
    while True:
        k = secrets.randbelow(N - 1) + 1
        r = _mul(k)[0] % N
        if not r:
            continue
        s = pow(k, -1, N) * (e + r * d) % N
        if s:
            return _seq(_int(r), _int(s))


# ---------- DER
def _tlv(tag, body):
    n = len(body)
    if n < 0x80:
        ln = bytes([n])
    else:
        b = n.to_bytes((n.bit_length() + 7) // 8, "big")
        ln = bytes([0x80 | len(b)]) + b
    return bytes([tag]) + ln + body


def _seq(*xs):
    return _tlv(0x30, b"".join(xs))


def _int(v):
    b = v.to_bytes(max(1, (v.bit_length() + 8) // 8), "big")  # un octet de plus si le bit de poids fort est à 1 (entier positif)
    return _tlv(0x02, b)


def _oid(s):
    parts = [int(x) for x in s.split(".")]
    out = bytes([40 * parts[0] + parts[1]])
    for v in parts[2:]:
        enc = [v & 0x7F]
        v >>= 7
        while v:
            enc.append(0x80 | (v & 0x7F))
            v >>= 7
        out += bytes(reversed(enc))
    return _tlv(0x06, out)


def _bits(b, unused=0):
    return _tlv(0x03, bytes([unused]) + b)


def _octets(b):
    return _tlv(0x04, b)


def _ctx(n, body, constructed=True):
    return _tlv((0xA0 if constructed else 0x80) | n, body)


def _time(t):
    if t.year < 2050:
        return _tlv(0x17, t.strftime("%y%m%d%H%M%SZ").encode())
    return _tlv(0x18, t.strftime("%Y%m%d%H%M%SZ").encode())


def _name(cn):
    return _seq(_tlv(0x31, _seq(_oid("2.5.4.3"), _tlv(0x0C, cn.encode("utf-8")))))


def _pub(pt):
    return b"\x04" + pt[0].to_bytes(32, "big") + pt[1].to_bytes(32, "big")


def _spki(pt):
    return _seq(_seq(_oid("1.2.840.10045.2.1"), _oid("1.2.840.10045.3.1.7")), _bits(_pub(pt)))


def _ext(oid, value, critical=False):
    return _seq(_oid(oid), *((_tlv(0x01, b"\xff"),) if critical else ()), _octets(value))


SIG_ALG = _seq(_oid("1.2.840.10045.4.3.2"))  # ecdsa-with-SHA256
PERMITTED = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8")


def _cert(subject, pub, issuer, issuer_d, issuer_pub, days, exts):
    now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
    serial = int.from_bytes(secrets.token_bytes(16), "big") >> 1
    ski = hashlib.sha1(_pub(pub)).digest()
    aki = hashlib.sha1(_pub(issuer_pub)).digest()
    exts = list(exts) + [_ext("2.5.29.14", _octets(ski)), _ext("2.5.29.35", _seq(_ctx(0, aki, False)))]
    tbs = _seq(_ctx(0, _int(2)), _int(serial), SIG_ALG, _name(issuer), _seq(_time(now - datetime.timedelta(hours=1)), _time(now + datetime.timedelta(days=days))),
               _name(subject), _spki(pub), _ctx(3, _seq(*exts)))
    return _seq(tbs, SIG_ALG, _bits(_sign(issuer_d, tbs)))


def make_ca(cn="GPS Zyphro - autorite locale"):
    d, pub = new_key()
    nets = b"".join(_seq(_tlv(0x87, n.network_address.packed + n.netmask.packed)) for n in map(ipaddress.ip_network, PERMITTED))
    names = _seq(_tlv(0x82, b"local")) + _seq(_tlv(0x82, b"localhost"))
    exts = [_ext("2.5.29.19", _seq(_tlv(0x01, b"\xff"), _int(0)), True),       # autorité, aucune sous-autorité
            _ext("2.5.29.15", _bits(b"\x06", 1), True),                       # signer des certificats (keyCertSign, cRLSign)
            _ext("2.5.29.30", _seq(_ctx(0, nets + names)), True)]             # réseau local seulement
    return d, pub, _cert(cn, pub, cn, d, pub, 3650, exts)


def make_server(ca_d, ca_pub, ca_cn, ips, cn="GPS Zyphro"):
    d, pub = new_key()
    san = b"".join(_tlv(0x87, ipaddress.ip_address(i).packed) for i in ips) + _tlv(0x82, b"localhost")
    exts = [_ext("2.5.29.19", _seq(), True), _ext("2.5.29.15", _bits(b"\x80", 7), True),
            _ext("2.5.29.37", _seq(_oid("1.3.6.1.5.5.7.3.1"))), _ext("2.5.29.17", _seq(san))]
    return d, pub, _cert(cn, pub, ca_cn, ca_d, ca_pub, 397, exts)


def _key_der(d, pub):
    return _seq(_int(1), _octets(d.to_bytes(32, "big")), _ctx(0, _oid("1.2.840.10045.3.1.7")), _ctx(1, _bits(_pub(pub))))


def pem(der, label):
    b = base64.b64encode(der).decode()
    return f"-----BEGIN {label}-----\n" + "\n".join(b[i:i + 64] for i in range(0, len(b), 64)) + f"\n-----END {label}-----\n"


def _write(path, text, private=False):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if private else 0o644)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        f.write(text)
    os.replace(tmp, path)


def _read_key(path):
    der = base64.b64decode("".join(l for l in open(path, encoding="ascii") if not l.startswith("-----")))
    # SEQUENCE { INTEGER 1, OCTET STRING(32) d, … } : d est aux octets 7..39 (encodage fixe écrit par _key_der)
    if der[5:7] != b"\x04\x20":
        raise ValueError("clé illisible")
    d = int.from_bytes(der[7:39], "big")
    return d, _mul(d)


def ensure(folder, ips):
    """certificats prêts pour ces adresses ; renvoie (chemin certificat+chaîne, chemin clé, chemin ca.crt). Refait le certificat du serveur si besoin."""
    os.makedirs(folder, exist_ok=True)
    ca_crt, ca_key = os.path.join(folder, "ca.crt"), os.path.join(folder, "ca.key")
    crt, key, meta_p = os.path.join(folder, "serveur.pem"), os.path.join(folder, "serveur.key"), os.path.join(folder, "serveur.json")
    ca_cn = "GPS Zyphro - autorite locale"
    if os.path.exists(ca_crt) and os.path.exists(ca_key):
        ca_d, ca_pub = _read_key(ca_key)
        ca_pem = open(ca_crt, encoding="ascii").read()
    else:
        ca_d, ca_pub, ca_der = make_ca(ca_cn)
        _write(ca_key, pem(_key_der(ca_d, ca_pub), "EC PRIVATE KEY"), True)
        ca_pem = pem(ca_der, "CERTIFICATE")
        _write(ca_crt, ca_pem)
        if os.path.exists(meta_p):
            os.replace(meta_p, meta_p + ".ancien")  # nouvelle autorité : le certificat du serveur doit être refait
    ips = sorted(set(ips) | {"127.0.0.1"})
    try:
        meta = json.load(open(meta_p, encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    now = datetime.datetime.now(datetime.timezone.utc).timestamp()
    if not (os.path.exists(crt) and os.path.exists(key) and set(ips) <= set(meta.get("ips", ())) and meta.get("expire", 0) - now > 30 * 86400):
        d, pub, der = make_server(ca_d, ca_pub, ca_cn, ips)
        _write(key, pem(_key_der(d, pub), "EC PRIVATE KEY"), True)
        _write(crt, pem(der, "CERTIFICATE") + ca_pem)
        _write(meta_p, json.dumps({"ips": ips, "expire": now + 397 * 86400}))
    return crt, key, ca_crt


def ca_der(ca_crt):
    return base64.b64decode("".join(l for l in open(ca_crt, encoding="ascii") if not l.startswith("-----")))


def fingerprint(ca_crt):
    """empreinte SHA-256 de l'autorité, affichée sur le PC pour comparaison."""
    h = hashlib.sha256(ca_der(ca_crt)).hexdigest().upper()
    return ":".join(h[i:i + 2] for i in range(0, 16, 2))
