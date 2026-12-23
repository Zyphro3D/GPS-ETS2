"""Rapport de bug envoyé d'un clic depuis la page du PC : description du joueur + ce qu'il faut pour rejouer la scène.

Pourquoi : un « il me fait tourner à droite alors que c'est barré » ne se diagnostique qu'avec la position, le
cap, l'itinéraire du moment et le morceau de carte autour. Les relire après coup est impossible — le joueur a
roulé. Le GPS garde donc les dernières minutes de guidage dans un tampon en mémoire (jamais sur le disque) et
le rapport en joint un extrait.

Contenu : version, jeu, diagnostic (déjà anonymisé par diagnostic.py), tampon des dernières minutes, et le
réseau routier brut autour du point signalé (tronçons avec leurs drapeaux, ce que net() ne donne pas).
Ni nom de compte, ni adresse du réseau local : diagnostic.texte s'en charge, et rien d'autre n'en contient.

L'envoi est le SEUL moment où le GPS parle à un serveur Zyphro, et il est déclenché par le joueur. S'il
échoue, le rapport est rendu au navigateur pour être enregistré et envoyé à la main : le GPS continue de
marcher sans aucun site (décision du 12/12/2026).

shortcut: point d'entrée temporaire (URL ci-dessous), à retirer avec la route /api/gps du portail quand le
GPS sera au propre.
"""
import json
import time
import urllib.error
import urllib.request

import gps
import version

URL = "https://zcoach.zyphro.fr/api/gps"
TAMPON_S = 300.0        # durée gardée en mémoire (s réelles) : de quoi cliquer après s'être arrêté
TAMPON_MAX = 600        # instantanés gardés au plus
PAS_S = 0.5             # un instantané au plus toutes les 0,5 s
RAYON_M = 600.0         # carte jointe autour du dernier point (m du monde)
EXTRAIT_MAX = 6000      # tronçons joints au plus (au-delà, le rapport pèserait trop)
DESCRIPTION_MAX = 4000
ENVOI_S = 20.0


class Tampon:
    """dernières minutes de guidage, en mémoire seulement."""

    def __init__(self):
        self.points = []

    def ajoute(self, m, t=None):
        """garde l'essentiel d'un état (appelé à chaque lecture de /state)."""
        if not m.get("ok") or "car" not in m:
            return
        t = t if t is not None else time.time()
        if self.points and t - self.points[-1]["t"] < PAS_S:
            return

        def man(d):
            """manœuvre annoncée : nature, distance et nom de route, sans le détail du tracé."""
            if not isinstance(d, dict):
                return None
            return {k: d[k] for k in ("type", "at", "name", "angle", "exit") if k in d}

        self.points.append({
            "t": round(t, 2),
            "car": [round(m["car"][0], 1), round(m["car"][1], 1)],
            "heading": round(m.get("heading", 0.0), 4),
            "speed": m.get("speed"), "limit": m.get("limit"),
            "state": m.get("state"), "paused": m.get("paused"),
            "next": man(m.get("next")), "after": man(m.get("after")),
            "dist_next": m.get("dist_next"), "remaining": m.get("remaining"),
            "game_m": m.get("game_m"), "scale": m.get("scale"),
            "job": {k: m["job"][k] for k in ("dst_company", "dst_city", "cargo", "kind", "bus_stop_type", "bus_stop_id", "bus_stop_name") if isinstance(m.get("job"), dict) and k in m["job"]} or None,
        })
        vieux = t - TAMPON_S
        if self.points[0]["t"] < vieux or len(self.points) > TAMPON_MAX:
            self.points = [p for p in self.points if p["t"] >= vieux][-TAMPON_MAX:]

    def dernier(self):
        return self.points[-1] if self.points else None

    def extrait(self, t=None):
        """instantanés gardés, les plus anciens d'abord, avec un temps relatif (0 = maintenant)."""
        t = t if t is not None else time.time()
        return [dict(p, t=round(p["t"] - t, 2)) for p in self.points]


def reseau(router, x, z, r=RAYON_M):
    """réseau routier brut autour d'un point : sommets et tronçons avec longueur, nom, classe et drapeaux.

    C'est ce qui manque à net() pour comprendre un mauvais itinéraire : le numéro du tronçon, son sens unique
    (drapeau 1), son rond-point (2), son absence du trafic du jeu (4), son évitement par le GPS du jeu (16), et sa classe.
    """
    if router is None:
        return None
    g = router.g
    xy, cell = g.xy, gps.CELL
    vus, vid, nodes, edges = set(), {}, [], []
    r2 = r * r
    for cx in range(int((x - r) // cell), int((x + r) // cell) + 1):
        for cz in range(int((z - r) // cell), int((z + r) // cell) + 1):
            for k in g.grid.get((cx, cz), ()):
                if k in vus:
                    continue
                vus.add(k)
                a, b, ln, nm, cl, fl = g.edges[k][:6]
                if min((xy[a][0] - x) ** 2 + (xy[a][1] - z) ** 2, (xy[b][0] - x) ** 2 + (xy[b][1] - z) ** 2) > r2:
                    continue
                for v in (a, b):
                    if v not in vid:
                        vid[v] = len(nodes) // 2
                        nodes += [round(xy[v][0], 1), round(xy[v][1], 1)]
                edges.append([k, vid[a], vid[b], round(ln, 1),
                              g.names[nm] if 0 <= nm < len(g.names) else None,
                              g.classes[cl] if 0 <= cl < len(g.classes) else cl, fl,
                              g.speeds[k] if g.speeds else None])
                if len(edges) >= EXTRAIT_MAX:
                    return {"centre": [round(x, 1), round(z, 1)], "rayon": r, "tronques": True,
                            "nodes": nodes, "edges": edges, "champs": CHAMPS}
    return {"centre": [round(x, 1), round(z, 1)], "rayon": r, "tronques": False,
            "nodes": nodes, "edges": edges, "champs": CHAMPS}


CHAMPS = ["k", "a", "b", "longueur", "nom", "classe", "drapeaux", "limite"]


def itineraire(router):
    """itinéraire en cours : tracé, destination et NUMÉROS DES TRONÇONS empruntés (ce que view() ne donne pas,
    et c'est précisément ce qui dit par où le GPS voulait passer)."""
    guide = getattr(router, "guide", None) if router is not None else None
    v = guide.view() if guide else None
    if not v:
        return None
    out = {"points": v.get("points", []), "goal": v.get("goal"), "to": v.get("to"), "length": v.get("length")}
    route = getattr(getattr(guide, "nav", None), "route", None)
    if isinstance(route, dict) and route.get("edges"):
        out["edges"] = list(route["edges"])
        out["uturn"] = route.get("uturn")
    return out


def construire(description, etat_diag, texte_diag, tampon, router, jeu=None):
    """rapport complet, prêt à être envoyé (dict)."""
    t = time.time()
    dernier = tampon.dernier() if tampon else None
    x, z = (dernier["car"] if dernier else (None, None))
    r = {
        "version": version.VERSION,
        "appli": "zgps",
        "envoye": int(t),
        "jeu": jeu,
        "description": str(description or "")[:DESCRIPTION_MAX],
        "diagnostic": texte_diag,
        "tampon": tampon.extrait(t) if tampon else [],
        "itineraire": itineraire(router),
    }
    if x is not None:
        r["reseau"] = reseau(router, x, z)
    return r


def envoyer(corps, url=None, timeout=ENVOI_S):
    """(ok, message) : envoie le rapport au point d'entrée Zyphro. N'élève jamais.

    url est lu à l'appel (et non figé comme valeur par défaut) : un essai peut remplacer rapport.URL.
    """
    url = url or URL
    data = json.dumps(corps, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": "ZGPS/" + version.VERSION})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as rep:
            d = json.loads(rep.read(65536).decode("utf-8", "replace"))
        return (True, d.get("id") or "") if d.get("ok") else (False, str(d.get("error") or "refusé"))
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read(65536).decode("utf-8", "replace"))
            return False, str(d.get("error") or ("erreur %d" % e.code))
        except Exception:
            return False, "erreur %d" % e.code
    except (urllib.error.URLError, OSError, ValueError) as e:
        return False, "envoi impossible (%s)" % type(e).__name__


def poids(corps):
    """taille du rapport une fois sérialisé (octets)."""
    return len(json.dumps(corps, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def alleger(corps, maxi):
    """ramène un rapport sous `maxi` octets : d'abord le réseau joint, puis le tampon."""
    if poids(corps) <= maxi:
        return corps
    res = corps.get("reseau")
    if res and res.get("edges"):
        while poids(corps) > maxi and len(res["edges"]) > 200:
            garde = max(200, int(len(res["edges"]) * 0.6))
            res["edges"] = res["edges"][:garde]
            res["tronques"] = True
    while poids(corps) > maxi and len(corps.get("tampon") or []) > 20:
        corps["tampon"] = corps["tampon"][len(corps["tampon"]) // 2:]
    if poids(corps) > maxi:
        corps.pop("reseau", None)
    return corps
