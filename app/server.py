"""Serveur web local du GPS ETS2/ATS : la vue de guidage de ZCoach (zcMini) dans le navigateur d'une tablette,
d'un téléphone ou d'un écran secondaire, sur le réseau local.

    python server.py [--port 9765] [--demo] [--map gps_map_ets2.json]

Tourne sur le PC du jeu, dans la session du joueur : la mémoire partagée du plugin (Local\\ZGpsEts2) n'est visible que là.
--demo simule un camion qui tourne en rond (essai sans le jeu, sur n'importe quel système)."""
import argparse
import json
import math
import os
import re
import socket
import threading
import sys
import gzip
import secrets
import time
import unicodedata
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))
MINIMAP = os.path.join(HERE, "minimap.js")
sys.path.insert(0, HERE)
import diagnostic  # noqa: E402  (fichier de diagnostic à envoyer)
import gps  # noqa: E402  (itinéraire, manœuvres, recalcul)
import langue  # noqa: E402  (interface en français ou en anglais)
import qr  # noqa: E402  (code QR de l'appairage)
import rapport  # noqa: E402  (rapport de bug envoyé d'un clic depuis la page du PC)

MAX_RAPPORT = 1_900_000   # le point d'entrée refuse au-delà de 2 Mo : on allège avant d'envoyer
NET_R = 3000.0  # rayon du réseau envoyé à la page autour du camion (m)
RADAR_AHEAD, RADAR_NEAR = 800.0, 25.0
STOP_AHEAD, STOP_NEAR = 400000.0, 250.0  # prochaine aire / station : à moins de 250 m du tracé (bretelle comprise)
ROAD_AHEAD, ROAD_BEHIND, ROAD_NEAR = 3000.0, 1500.0, 120.0  # numéro de route : étiquette de la carte à moins de 120 m du tracé  # alerte radar : sur l'itinéraire (à moins de 25 m du tracé) dans les 800 m à venir
AHEAD_KINDS = ("gas", "parking", "repair", "garage", "toll", "border", "weigh", "truckstop")  # radars : alerte à part, en mètres
AHEAD_M = 20000.0  # colonne « à venir » : lieux sur les 20 km du monde à venir (≈ 350 km du jeu)
AHEAD_NEAR = 250.0  # à moins de 250 m du tracé
AHEAD_GAP = 1500.0
SCALE = {"ets2": 19.0, "ats": 20.0}  # échelle de la carte hors villes (SCS) : défaut avant la première mesure par le GPS du jeu
NET_RMAX = 8000.0  # rayon maximal demandé par la grande carte (au-delà : vue d'ensemble)
OV_EPS = 15.0  # vue d'ensemble : écart toléré par la simplification des tracés (m)
OV_CLASSES = ("motorway", "trunk", "primary", "secondary", "ferry")


def norm(s):
    """nom comparable : sans accents, casse ni ponctuation."""
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return "".join(ch for ch in s if ch.isalnum())


class Router:
    """carte construite par build_map.py : destination de la mission -> dépôt, guidage par gps.Navigator."""

    def __init__(self, path):
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        self.g = gps.Graph(d)
        self.cities = {tok: v for tok, v in d.get("cities", {}).items()}
        self.companies = d.get("companies", {})
        self.bus_by_city = {}  # jeton de ville -> arrêts de bus [(x, z, sommet x, sommet z)] (cartes MAP_FORMAT >= 9)
        for c, x, z, gx, gz in d.get("bus_stops", []):
            self.bus_by_city.setdefault(c, []).append((x, z, gx, gz))
        self._bus_seen = set()
        self.by_name = {}
        for tok, name in d.get("company_names", {}).items():
            self.by_name.setdefault(norm(name), []).append(tok)
        big = {i for i, c in enumerate(self.g.classes) if c in ("motorway", "trunk", "primary", "secondary", "ferry")}
        self.big = [int(e[4] in big) for e in self.g.edges]
        self._ov = None
        self.radars = {}  # case de 200 m -> [(x, z)]
        for p in self.g.places:
            if p["kind"] == "radar":
                self.radars.setdefault((int(p["x"] // 200), int(p["z"] // 200)), []).append((p["x"], p["z"]))
        self.stops = {"parking": {}, "gas": {}}  # aires de repos et stations : prochaine sur l'itinéraire
        for p in self.g.places:
            if p["kind"] in self.stops:
                self.stops[p["kind"]].setdefault((int(p["x"] // 200), int(p["z"] // 200)), []).append((p["x"], p["z"]))
        self.roads = {}  # étiquettes de route de la carte du jeu (fr_a31…) : case de 200 m -> [(x, z, nom)]
        for p in self.g.places:
            if p["kind"] == "road" and p["name"]:
                self.roads.setdefault((int(p["x"] // 200), int(p["z"] // 200)), []).append((p["x"], p["z"], p["name"]))
        self.ahead = {}  # lieux annoncés le long de l'itinéraire (colonne « à venir » de la page) : case de 200 m -> [(x, z, genre)]
        for p in self.g.places:
            if p["kind"] in AHEAD_KINDS:
                self.ahead.setdefault((int(p["x"] // 200), int(p["z"] // 200)), []).append((p["x"], p["z"], p["kind"]))
        self.scale = None  # km du jeu par km du monde, d'après le GPS du jeu (défaut : SCALE du jeu)
        self.open_scale = None  # plus grande valeur vue de local.scale : l'échelle hors agglomération
        self.guide = gps.Guide()
        self.key = None
        self.goal = None

    def depot(self, company, city, x, z, company_id="", city_id=""):
        """dépôt d'arrivée (gx, gz) : entreprise par son nom affiché, puis la ville ; sinon le dépôt de l'entreprise le plus proche du camion.
        shortcut: le plugin donne les noms affichés (langue du jeu) ; une ville traduite peut ne pas correspondre, alors on prend le plus proche.
        Lire les jetons dans le plugin quand on retouchera la DLL."""
        if company_id in self.companies:   # plugin v4 : jetons de la destination, indépendants de la langue du jeu
            sites = self.companies[company_id]
            here = [s for s in sites if city_id and s[2] == city_id]
            s = min(here or sites, key=lambda s: math.hypot(s[0] - x, s[1] - z))
            return s[3], s[4]
        toks = self.by_name.get(norm(company), [])
        sites = [s for t in toks for s in self.companies.get(t, [])]
        if not sites:
            return None
        nc = norm(city)
        here = [s for s in sites if nc and (norm(s[2]) == nc or norm(self.cities.get(s[2], [""])[0]) == nc)]
        s = min(here or sites, key=lambda s: math.hypot(s[0] - x, s[1] - z))
        return s[3], s[4]

    def bus_stop(self, typ, sid, name, x, z):
        """arrêt d'une ligne d'autocar (gx, gz). Le SDK dit seulement que pour le genre « city » l'identifiant est le jeton
        de la ville ; on essaie donc l'identifiant comme jeton de ville, puis le nom affiché comme nom de ville.
        shortcut: plusieurs arrêts dans la ville = le plus proche de l'autocar ; à affiner quand le relevé bus_job du
        game.log.txt d'un joueur aura montré les autres genres d'arrêt."""
        city = sid if sid in self.cities else next((t for t, v in self.cities.items() if norm(v[0]) == norm(name)), None)
        stops = self.bus_by_city.get(city or sid, [])
        if stops:
            s = min(stops, key=lambda s: math.hypot(s[0] - x, s[1] - z))
            return s[2], s[3]
        if (typ, sid) not in self._bus_seen:
            self._bus_seen.add((typ, sid))
            diagnostic.note(f"ligne d'autocar : arrêt introuvable sur la carte (genre {typ!r}, id {sid!r}, nom {name!r})")
        if city:   # ville connue sans arrêt lu : son centre, mieux que rien
            return self.cities[city][1], self.cities[city][2]
        return None

    def update(self, m, t):
        J = m.get("job")
        x, z = m["car"]
        if J and J.get("kind") == 3:
            key = ("bus", J["bus_stop_type"], J["bus_stop_id"], J["bus_stop_name"])
        else:
            # marché de la cargaison, remorque pas encore chargée : on va d'abord chez l'expéditeur, comme le GPS du jeu
            p = "src" if J and J.get("loaded") is False and J["src_company"] else "dst"
            key = (J[p + "_company"], J[p + "_city"], J.get(p + "_company_id", ""), J.get(p + "_city_id", "")) if J else None
        if key != self.key:
            self.key = key
            if key is None:
                self.goal = None
            elif key[0] == "bus":
                self.goal = self.bus_stop(key[1], key[2], key[3], x, z)
            else:
                self.goal = self.depot(key[0], key[1], x, z, key[2], key[3])
        if self.goal is None:
            self.guide.clear()
            return
        st = self.guide.update(self.g, x, z, t, dict(name=key[0] if key[0] != "bus" else J["dst_company"], x=self.goal[0], z=self.goal[1]),
                                 heading=m["heading"], truck=True)
        v = self.guide.view()
        st.pop("attribution", None)
        m.update({k: st[k] for k in ("state", "next", "after", "dist_next", "to") if k in st})
        # Échelle de la carte (km du jeu par km du monde), dans cet ordre : mesurée sur le GPS du jeu quand une route
        # y est posée ; sinon le canal local.scale du jeu, retenu à sa valeur hors agglomération (il baisse en ville,
        # et l'itinéraire restant est surtout hors ville) ; sinon la valeur par défaut du jeu.
        gm, ours = m.get("game_m"), st.get("remaining")
        if gm and ours and ours > 500 and 5 < gm / ours < 40:
            self.scale = gm / ours
        ls = m.get("game_scale")
        if ls and ls > 1 and (self.open_scale is None or ls > self.open_scale):
            self.open_scale = ls
        m["scale"] = round(self.scale or self.open_scale or SCALE.get(getattr(self, "game", None), 19.0), 2)
        # Distance restante et arrivée : les chiffres du GPS du jeu font foi (même destination que notre itinéraire) ;
        # à défaut (aucune route posée en jeu), les nôtres, mis à l'échelle du jeu. Les manœuvres, elles, restent en
        # mètres du monde : une bande verte annoncée à 5 700 m pour un virage à 300 m serait inutilisable.
        if st.get("state") in ("guiding", "off_route", "rerouted", "wrong_way") and st.get("remaining") is not None:
            if not m.get("remaining"):
                m["remaining"] = round(st["remaining"] * m["scale"])
            if not m.get("eta_s") and st.get("eta_s"):
                m["eta_s"] = round(st["eta_s"] * m["scale"])   # drive_time donne des secondes réelles
            if m.get("eta_s"):
                m["eta_real_s"] = round(m["eta_s"] / m["scale"])
        if v:
            m["route"], m["goal"] = v["points"], v["goal"]
            d = self.radar_ahead(v["points"], x, z)
            if d is not None:
                m["radar"] = d
            for k in ("next", "after"):  # numéro de la route prise à la manœuvre (étiquette de la carte la plus proche du tracé, juste après)
                nx = m.get(k)
                if isinstance(nx, dict) and not nx.get("name") and nx.get("at") is not None:
                    hit = self.first_along(self.roads, v["points"], x, z, nx["at"] + 20, nx["at"] + ROAD_AHEAD, ROAD_NEAR)
                    if hit:
                        nx["name"], nx["road"] = road_ref(hit[1]), hit[1]
            for kind, key in (("parking", "next_rest"), ("gas", "next_gas")):  # prochaine aire de repos / station sur l'itinéraire
                hit = self.first_along(self.stops[kind], v["points"], x, z, 0.0, STOP_AHEAD, STOP_NEAR)
                if hit:
                    m[key] = round(hit[0])
            ahead = []
            for at, kind in self.all_along(self.ahead, v["points"], x, z, 0.0, AHEAD_M, AHEAD_NEAR, 40):
                if not any(k == kind and at - a < AHEAD_GAP for k, a in ahead):  # une seule icône par genre et par 1,5 km (stations en grappe)
                    ahead.append((kind, at))
            m["ahead"] = [[k, round(a)] for k, a in ahead[:12]]
            hit = self.first_along(self.roads, v["points"], x, z, -ROAD_BEHIND, min(ROAD_AHEAD, (m.get("next") or {}).get("at") or ROAD_AHEAD), ROAD_NEAR)
            if hit:
                m["road"] = hit[1]  # route actuelle (cartouche dans la page)

    def radar_ahead(self, pts, x, z, ahead=RADAR_AHEAD, near=RADAR_NEAR):
        """distance le long de l'itinéraire jusqu'au prochain radar à moins de near m du tracé, dans les ahead m à venir."""
        hit = self.first_along(self.radars, pts, x, z, 0.0, ahead, near)
        return round(hit[0]) if hit else None

    @staticmethod
    def first_along(grid, pts, x, z, lo, hi, near):
        """premier objet de la grille (case de 200 m -> [(x, z, …)]) à moins de near m du tracé, entre lo et hi m le long de l'itinéraire
        (0 = position du camion). Renvoie (distance le long du tracé, 3e champ de l'objet ou None) ou None."""
        hits = Router.all_along(grid, pts, x, z, lo, hi, near, 1)
        return hits[0] if hits else None

    @staticmethod
    def all_along(grid, pts, x, z, lo, hi, near, most):
        """les most premiers objets de la grille le long de l'itinéraire (même règle que first_along), dans l'ordre : [(distance, 3e champ)]."""
        if not grid or len(pts) < 2:
            return []
        i0 = min(range(len(pts) - 1), key=lambda i: seg_dist(pts[i], pts[i + 1], x, z)[0])
        _d, t = seg_dist(pts[i0], pts[i0 + 1], x, z)
        acc = -t * math.dist(pts[i0], pts[i0 + 1])
        while i0 > 0 and acc > lo:  # lo négatif : un peu en arrière du camion
            i0 -= 1
            acc -= math.dist(pts[i0], pts[i0 + 1])
        out, seen = [], set()
        for i in range(i0, len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            L = math.dist(a, b)
            if acc > hi:
                break
            seg = []
            for cx in range(int(min(a[0], b[0]) // 200) - 1, int(max(a[0], b[0]) // 200) + 2):
                for cz in range(int(min(a[1], b[1]) // 200) - 1, int(max(a[1], b[1]) // 200) + 2):
                    for o in grid.get((cx, cz), ()):
                        dd, tt = seg_dist(a, b, o[0], o[1])
                        at = acc + tt * L
                        if dd < near and lo <= at <= hi and (o[0], o[1]) not in seen:
                            seg.append((at, o))
            for at, o in sorted(seg, key=lambda h: h[0]):
                seen.add((o[0], o[1]))  # un objet proche de deux tronçons n'est compté qu'une fois
                out.append((at, o[2] if len(o) > 2 else None))
                if len(out) >= most:
                    return out
            acc += L
        return out
        i0 = min(range(len(pts) - 1), key=lambda i: seg_dist(pts[i], pts[i + 1], x, z)[0])
        (_d, t), acc = seg_dist(pts[i0], pts[i0 + 1], x, z), 0.0
        acc = -t * math.dist(pts[i0], pts[i0 + 1])
        for i in range(i0, len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            L = math.dist(a, b)
            if acc > ahead:
                break
            best = None
            for cx in range(int(min(a[0], b[0]) // 200) - 1, int(max(a[0], b[0]) // 200) + 2):
                for cz in range(int(min(a[1], b[1]) // 200) - 1, int(max(a[1], b[1]) // 200) + 2):
                    for rx, rz in self.radars.get((cx, cz), ()):
                        dd, tt = seg_dist(a, b, rx, rz)
                        at = acc + tt * L
                        if dd < near and at > 0 and (best is None or at < best):
                            best = at
            if best is not None and best <= ahead:
                return round(best)
            acc += L
        return None

    def net(self, x, z, r=NET_R):
        """tronçons à moins de r du point : {nodes, edges [a, b, grande route 0|1]}, sommets renumérotés."""
        xy, ids, nodes, edges, r2 = self.g.xy, {}, [], [], r * r
        for cx in range(int((x - r) // gps.CELL), int((x + r) // gps.CELL) + 1):
            for cz in range(int((z - r) // gps.CELL), int((z + r) // gps.CELL) + 1):
                for k in self.g.grid.get((cx, cz), ()):
                    if k in ids:
                        continue
                    ids[k] = 1
        vid = {}
        for k in ids:
            a, b = self.g.edges[k][0], self.g.edges[k][1]
            if min((xy[a][0] - x) ** 2 + (xy[a][1] - z) ** 2, (xy[b][0] - x) ** 2 + (xy[b][1] - z) ** 2) > r2:
                continue
            for v in (a, b):
                if v not in vid:
                    vid[v] = len(vid)
                    nodes += [round(xy[v][0]), round(xy[v][1])]
            edges += [vid[a], vid[b], self.big[k]]
        poi = [[p["kind"] if p["kind"] != "city" else "village", p["name"], p["x"], p["z"]] for p in self.g.places
               if (p["x"] - x) ** 2 + (p["z"] - z) ** 2 <= r2]
        return {"nodes": nodes, "edges": edges, "poi": poi}


    def overview(self):
        """grande carte vue de loin : grandes routes de toute la carte, chaînes de tronçons fusionnées puis simplifiées
        (Douglas-Peucker, OV_EPS), plus les villes (POI 'village' de zcBig). Calculée une fois, gardée compressée."""
        if self._ov is None:
            keep = {i for i, c in enumerate(self.g.classes) if c in OV_CLASSES}
            adj = {}
            for k, e in enumerate(self.g.edges):
                if e[4] in keep and e[0] != e[1]:
                    w = self.big[k] if self.g.classes[e[4]] != "secondary" else 0
                    adj.setdefault(e[0], []).append((e[1], k, w))
                    adj.setdefault(e[1], []).append((e[0], k, w))
            xy, seen, vid, nodes, edges = self.g.xy, set(), {}, [], []

            def node(v):
                if v not in vid:
                    vid[v] = len(vid)
                    nodes.extend((round(xy[v][0]), round(xy[v][1])))
                return vid[v]

            def walk(v, n, k, w):  # suit la chaîne tant que le sommet n'a que deux voisins de même rang
                chain = [v, n]
                seen.add(k)
                while len(adj[n]) == 2:
                    nxt = [t for t in adj[n] if t[1] not in seen]
                    if not nxt or nxt[0][2] != w:
                        break
                    n, k, _ = nxt[0]
                    seen.add(k)
                    chain.append(n)
                return chain

            for v in adj:
                for n, k, w in adj[v]:
                    if k in seen:
                        continue
                    ch = walk(v, n, k, w)
                    ids = [node(ch[i]) for i in rdp([xy[i] for i in ch], OV_EPS)]
                    for i in range(len(ids) - 1):
                        if ids[i] != ids[i + 1]:
                            edges += [ids[i], ids[i + 1], w]
            poi = [["village", c[0], c[1], c[2]] for c in self.cities.values()]
            cells = set()  # numéros d'autoroutes et routes européennes : un par nom et par case de 3 km
            for p in self.g.places:
                ref = p["name"].split("_", 1)[-1] if p["kind"] == "road" else ""
                if ref[:1] in ("a", "e", "m", "i") and (p["name"], round(p["x"] / 3000), round(p["z"] / 3000)) not in cells:
                    cells.add((p["name"], round(p["x"] / 3000), round(p["z"] / 3000)))
                    poi.append(["road", p["name"], round(p["x"]), round(p["z"])])
            d = {"nodes": nodes, "edges": edges, "poi": poi}
            self._ov = gzip.compress(json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        return self._ov


def road_ref(name):
    """fr_a31 -> A31"""
    return name.split("_", 1)[-1].upper()


def rdp(pts, eps):
    """Douglas-Peucker itératif : indices des points gardés (premier et dernier compris), tracé à moins de eps."""
    if len(pts) < 3:
        return list(range(len(pts)))
    keep, stack = {0, len(pts) - 1}, [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        (x1, z1), (x2, z2) = pts[i], pts[j]
        dx, dz = x2 - x1, z2 - z1
        L = math.hypot(dx, dz) or 1e-9
        best, at = eps, None
        for m in range(i + 1, j):
            d = abs(dz * (pts[m][0] - x1) - dx * (pts[m][1] - z1)) / L
            if d > best:
                best, at = d, m
        if at is not None:
            keep.add(at)
            stack += [(i, at), (at, j)]
    return sorted(keep)


def seg_dist(a, b, x, z):
    """(distance de (x, z) au segment ab, position 0..1 du pied)."""
    vx, vz = b[0] - a[0], b[1] - a[1]
    L2 = vx * vx + vz * vz or 1e-9
    t = max(0.0, min(1.0, ((x - a[0]) * vx + (z - a[1]) * vz) / L2))
    return math.hypot(a[0] + t * vx - x, a[1] + t * vz - z), t


def to_view(d):
    """État du plugin -> objet M de zcMini (repère AC EVO : avant = (-sin h, cos h)).
    SCS : cap en fraction de tour, 0 = nord (-z), sens anti-horaire, avant = (-sin 2πf, -cos 2πf), d'où h = π - 2πf."""
    if d is None:
        return {"ok": False}
    m = {
        "ok": True, "paused": bool(d["paused"]),
        "car": [d["x"], d["z"]], "heading": math.pi - 2 * math.pi * d["heading"],
        "speed": round(abs(d["speed"]) * 3.6), "limit": max(0, round(d["speed_limit"] * 3.6)),
        # GPS du jeu : distance en mètres du jeu et durée en secondes de jeu (mesuré le 12/12/2026 : 211,3 km et
        # 11 924 s pour 12,1 km de route du monde, soit un rapport de 17,5 sur un trajet mixte ; en secondes réelles
        # ces 11 924 s donneraient 3,7 km/h, donc c'est bien du temps de jeu). Nos distances de manœuvre, elles,
        # restent en mètres du monde.
        "remaining": d["nav_distance"] if d["nav_distance"] > 1 else 0,
        "eta_s": d["nav_time"] if d["nav_time"] > 0 else None,
        "game_time": d["game_time"],
        "game_m": d["nav_distance"] if d["nav_distance"] > 1 else None,
        "game_s": d["nav_time"] if d["nav_time"] > 0 else None,
        # local.scale : échelle que le jeu applique à la distance et au temps (1 s réelle = local_scale s de jeu),
        # ~19 hors agglomération et moins en ville ; absente des cartes au 1:1 et des plugins antérieurs au 18/12/2026
        "game_scale": d["local_scale"] if d.get("local_scale", -1) > 0 else None,
    }
    if "rest_stop" in d:  # plugin v2 : ordinateur de bord
        def wear(*ks):
            v = [d[k] for k in ks if d[k] >= 0]
            return round(max(v) * 100) if v else None
        b = {"rest_min": d["rest_stop"] if d["rest_stop"] != 0x7FFFFFFF else None,
             "break_min": d["mandatory_break"] if d["mandatory_break"] != 0x7FFFFFFF else None,
             "fuel": round(d["fuel"]) if d["fuel"] >= 0 else None,
             "fuel_pct": round(100 * d["fuel"] / d["fuel_capacity"]) if d["fuel"] >= 0 and d["fuel_capacity"] > 0 else None,
             "range_km": round(d["fuel_range"]) if d["fuel_range"] >= 0 else None,
             "truck": wear("wear_engine", "wear_transmission", "wear_cabin", "wear_chassis", "wear_wheels"),
             "trailer": wear("trailer_wear_chassis", "trailer_wear_body", "trailer_wear_wheels") if d["trailer_connected"] else None,
             "cargo": round(d["cargo_damage"] * 100) if d["cargo_damage"] >= 0 and d["on_job"] else None}
        if "odometer" in d:  # plugin v5
            b.update(cruise=round(d["cruise"] * 3.6) if d["cruise"] > 0 else None,
                     conso=round(d["consumption"] * 100, 1) if d["consumption"] > 0 else None,
                     odo=round(d["odometer"]) if d["odometer"] >= 0 else None)
            m["voyants"] = voyants(d)
            m["mp_time"] = d["game_time"] + d["mp_offset"] if d["mp_offset"] else None
        m["bord"] = b
    if d["on_job"]:
        m["job"] = {k: d[k] for k in ("src_city", "src_company", "dst_city", "dst_company", "cargo", "income",
                                      "delivery_time", "planned_km", "cargo_mass")}
        if "job_kind" in d:  # plugin v4
            m["job"].update(kind=d["job_kind"], dst_company_id=d["dst_company_id"], dst_city_id=d["dst_city_id"])
            if d["job_kind"] == 3:  # ligne d'autocar : la destination est l'arrêt de l'étape en cours
                m["job"].update(bus_stop_type=d["bus_stop_type"], bus_stop_id=d["bus_stop_id"], bus_stop_name=d["bus_stop_name"],
                                cargo=f"Ligne d'autocar · étape {d['bus_stage'] + 1}/{max(d['bus_stages'], 1)}")
        if "stops" in d:  # plugin v5
            su = lambda v: None if v in (None, 0xFFFFFFFF) else bool(v)
            m["job"].update(market=d["job_market"], special=bool(su(d["special"])), loaded=su(d["cargo_loaded"]),
                            loaded_time=d["loaded_time"] or None, unit_count=d["unit_count"], unit_mass=d["unit_mass"],
                            src_city_id=d["src_city_id"], src_company_id=d["src_company_id"],
                            fines=d["trip_fines"], fees=d["trip_fees"])
            if d["job_kind"] == 3 and d["stops"]:
                m["job"]["bus"] = ligne_autocar(d)
    return m


def voyants(d):
    """voyants du tableau de bord allumés, le plus grave d'abord. Moteur coupé, le jeu allume huile, air et batterie :
    seul le carburant garde alors un sens."""
    v = []
    if d["engine_on"]:
        if d["warn_air_emergency"]:
            v.append("air_urgence")
        elif d["warn_air"]:
            v.append("air")
        v += [k for k, c in (("eau", "warn_water"), ("huile", "warn_oil"), ("batterie", "warn_battery")) if d[c]]
    return v + (["carburant"] if d["warn_fuel"] else [])


def ligne_autocar(d):
    """étapes d'une ligne d'autocar : origine, arrêts, étape en cours, voyageurs à bord et satisfaction.
    Le jeu ne donne pas le nombre de voyageurs à bord : on l'additionne depuis les montées et descentes prévues."""
    S, k = d["stops"], min(d["bus_stage"], len(d["stops"]) - 1)
    reel = lambda v: v or None   # une heure réelle pas encore connue peut arriver à 0
    arrets = [{"nom": d["bus_origin"], "prevu": S[0]["dep_plan"], "reel": reel(S[0]["dep_real"]), "monte": S[0]["entering"], "descend": None}]
    for i, s in enumerate(S):
        suite = S[i + 1] if i + 1 < len(S) else {}
        arrets.append({"nom": s["dst"], "prevu": s["arr_plan"], "reel": reel(s["arr_real"]), "depart": suite.get("dep_plan"),
                       "monte": suite.get("entering"), "descend": s["leaving"]})
    # à quai : arrivé à l'arrêt de l'étape en cours, ou étape commencée sans que l'autocar soit reparti. Si le jeu n'a encore donné
    # aucune heure réelle après la première étape, on ne conclut rien : un feu rouge passerait pour un quai.
    arrive, parti = reel(S[k]["arr_real"]), reel(S[k]["dep_real"])
    connu = k == 0 or any(reel(s["dep_real"]) or reel(s["arr_real"]) for s in S[:k])
    quai = None
    if abs(d["speed"]) < 1.4:
        quai = k + 1 if arrive else k if not parti and connu else None
    entrees = [s["entering"] for s in S[:k + 1]]
    sorties = [s["leaving"] for s in S[:k + (1 if arrive else 0)]]
    bord = sum(entrees) - sum(sorties) if None not in entrees + sorties else None
    return {"arrets": arrets, "etape": k, "quai": quai, "a_bord": bord if bord is None or bord >= 0 else None, "total": d["bus_stages"],
            "satisfaction": round(d["bus_satisfaction"] * 100) if d["bus_satisfaction"] >= 0 else None}


class Evenements:
    """événements du plugin v5 -> annonces de quelques secondes, et bilan de fin de mission gardé jusqu'à ce que le joueur roule."""
    NOMS = {1: "livraison", 2: "annulation", 3: "amende", 4: "peage", 5: "ferry", 6: "train"}
    ANNONCE_S = 8.0
    ROULE = 1.4   # m/s (5 km/h)

    def __init__(self):
        self.vu, self.annonces, self.bilan = None, [], None

    def ajoute(self, m, d, t):
        if d is None or "events" not in d:
            return
        n, roule = d["event_count"], abs(d["speed"]) > self.ROULE
        if self.vu is None:      # GPS lancé en cours de jeu : ce qui s'est passé avant n'est pas une nouvelle
            self.vu = n
        elif n < self.vu:        # jeu relancé : le compteur du plugin est reparti de zéro
            self.vu, self.annonces, self.bilan = 0, [], None
        if self.bilan and roule:
            self.bilan = None
        for e in d["events"]:
            if e["num"] <= self.vu:
                continue
            v = {k: e[k] for k in ("num", "job_kind", "amount", "xp", "text", "from", "to", "fines", "fees", "duration")}
            v.update(genre=self.NOMS.get(e["kind"], ""),
                     damage=round(e["damage"] * 100) if e["damage"] >= 0 else None,
                     satisfaction=round(e["satisfaction"] * 100) if e["satisfaction"] >= 0 else None,
                     km=round(e["distance"]) if e["distance"] >= 0 else None,
                     avance=e["limit"] - e["game_time"] if e["limit"] else None)
            if e["kind"] in (1, 2) and not roule:
                self.bilan = v
            else:                # mission finie ou annulée en roulant : une pastille, jamais un écran plein devant la route
                self.annonces.append((t + self.ANNONCE_S, v))
        self.vu = n
        self.annonces = [a for a in self.annonces if a[0] > t]
        m["annonces"] = [a[1] for a in self.annonces][-3:]
        m["bilan"] = self.bilan


class Replay:
    """essai sans le jeu sur la vraie carte : un camion roule à 80 km/h d'une entreprise à une autre le long de l'itinéraire calculé."""

    def __init__(self, router, src, dst, speed=22.2):
        self.r, self.v, self.t0 = router, speed, time.time()
        a = [s for t in router.by_name[norm(src[0])] for s in router.companies.get(t, []) if norm(router.cities.get(s[2], [""])[0]) == norm(src[1])][0]
        self.job = dict(src_city=src[1], src_company=src[0], dst_city=dst[1], dst_company=dst[0])
        b = router.depot(dst[0], dst[1], a[3], a[4])
        r = router.g.route((a[3], a[4]), b)
        self.pts, acc = r["points"], [0.0]
        for (x1, z1), (x2, z2) in zip(self.pts, self.pts[1:]):
            acc.append(acc[-1] + math.hypot(x2 - x1, z2 - z1))
        self.acc = acc

    def read(self):
        s = ((time.time() - self.t0) * self.v) % self.acc[-1]
        i = max(0, min(len(self.pts) - 2, next((k for k, a in enumerate(self.acc) if a > s), len(self.acc) - 1) - 1))
        (x1, z1), (x2, z2) = self.pts[i], self.pts[i + 1]
        L = (self.acc[i + 1] - self.acc[i]) or 1e-9
        f = (s - self.acc[i]) / L
        fx, fz = (x2 - x1) / L, (z2 - z1) / L  # avant = (-sin 2πh, -cos 2πh)
        return {"paused": 0, "x": x1 + f * (x2 - x1), "z": z1 + f * (z2 - z1), "heading": (math.atan2(-fx, -fz) / (2 * math.pi)) % 1,
                "speed": self.v, "speed_limit": 22.2, "nav_distance": 0, "nav_time": 0, "game_time": 1000 + int(time.time() - self.t0) // 6,
                "on_job": 1, "cargo": "Sirop d’érable", "income": 3630, "delivery_time": 1500, "planned_km": round(self.acc[-1] / 1000 * 19),
                "cargo_mass": 18000, **self.job, **demo_bord(time.time() - self.t0)}


def demo_bord(t):
    """champs du plugin v2 pour les démos (pause, carburant, usure)."""
    return {"rest_stop": 380 - int(t) % 380, "mandatory_break": 0x7FFFFFFF, "fuel": 412.0, "fuel_range": 905.0, "fuel_capacity": 700.0,
            "wear_engine": 0.02, "wear_transmission": 0.01, "wear_cabin": 0.04, "wear_chassis": 0.03, "wear_wheels": 0.06,
            "trailer_connected": 1, "trailer_wear_chassis": 0.08, "trailer_wear_body": 0.12, "trailer_wear_wheels": 0.02, "cargo_damage": 0.015,
            # plugin v5
            "cruise": 22.2, "consumption": 0.314, "odometer": 128450.0, "mp_offset": 0, "engine_on": 1, "warn_fuel": 0, "warn_air": 0,
            "warn_air_emergency": 0, "warn_oil": 0, "warn_water": 0, "warn_battery": 0, "job_kind": 1, "dst_city_id": "", "dst_company_id": "",
            "src_city_id": "", "src_company_id": "", "job_market": "freight_market", "special": 0, "cargo_loaded": 1, "loaded_time": 0,
            "unit_count": 20, "unit_mass": 900.0, "trip_fines": 0, "trip_fees": 54, "stops": [], "events": [], "event_count": 0}


class Demo:
    def read(self):
        t = time.time() / 20
        return {"paused": 0, "x": -22300 + 300 * math.cos(t), "z": 16600 - 300 * math.sin(t),
                "heading": (t / (2 * math.pi)) % 1, "speed": 16.7, "speed_limit": 13.9 if int(t) % 2 else -1,
                "nav_distance": 12000 - (time.time() * 10) % 12000, "nav_time": 900, "game_time": 1000 + int(time.time()) % 600,
                "on_job": 1, "src_city": "Dijon", "src_company": "Agrominta", "dst_city": "Lyon", "dst_company": "Fattoria Felice",
                "cargo": "Sirop d’érable", "income": 3630, "delivery_time": 1500, "planned_km": 190, "cargo_mass": 18000, **demo_bord(time.time())}


GAME_EXE = {"eurotrucks2.exe": "ets2", "amtrucks.exe": "ats"}


def programmes():
    """programmes lancés, {nom en minuscules: numéro}, lus directement dans Windows ; vide ailleurs. Pas tasklist : son texte dépend de la
    langue de Windows (espace insécable des tailles en français), sa lecture échouait et la carte n'était jamais choisie (0.7.0)."""
    if os.name != "nt":
        return {}
    import ctypes
    from ctypes import wintypes as w

    class Entree(ctypes.Structure):  # PROCESSENTRY32W
        _fields_ = [("dwSize", w.DWORD), ("cntUsage", w.DWORD), ("pid", w.DWORD), ("heap", ctypes.c_size_t), ("module", w.DWORD),
                    ("threads", w.DWORD), ("parent", w.DWORD), ("pri", w.LONG), ("flags", w.DWORD), ("exe", w.WCHAR * 260)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = w.HANDLE
    k.CreateToolhelp32Snapshot.argtypes = (w.DWORD, w.DWORD)
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = (w.HANDLE, ctypes.POINTER(Entree))
    k.CloseHandle.argtypes = (w.HANDLE,)
    h = k.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if h in (None, w.HANDLE(-1).value):
        raise OSError(f"liste des programmes illisible (code {ctypes.get_last_error()})")
    try:
        e, noms = Entree(), {}
        e.dwSize = ctypes.sizeof(e)
        ok = k.Process32FirstW(h, ctypes.byref(e))
        while ok:
            noms[e.exe.lower()] = e.pid
            ok = k.Process32NextW(h, ctypes.byref(e))
        return noms
    finally:
        k.CloseHandle(h)


def arguments(pid):
    """arguments de la ligne de commande d'un programme Windows, lus sans ouvrir sa mémoire ; OSError si Windows refuse."""
    import ctypes
    from ctypes import wintypes as w

    class Texte(ctypes.Structure):  # UNICODE_STRING
        _fields_ = [("taille", w.USHORT), ("max", w.USHORT), ("texte", ctypes.c_void_p)]
    k, nt, sh = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("ntdll"), ctypes.WinDLL("shell32", use_last_error=True)
    k.OpenProcess.restype, k.OpenProcess.argtypes = w.HANDLE, (w.DWORD, w.BOOL, w.DWORD)
    k.CloseHandle.argtypes, k.LocalFree.argtypes = (w.HANDLE,), (ctypes.c_void_p,)
    nt.NtQueryInformationProcess.argtypes = (w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.ULONG, ctypes.POINTER(w.ULONG))
    nt.NtQueryInformationProcess.restype = ctypes.c_long
    sh.CommandLineToArgvW.restype = ctypes.POINTER(w.LPWSTR)
    sh.CommandLineToArgvW.argtypes = (w.LPCWSTR, ctypes.POINTER(ctypes.c_int))
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        raise OSError(f"programme {pid} illisible (code {ctypes.get_last_error()})")
    try:
        b, n = ctypes.create_string_buffer(1 << 17), w.ULONG()
        r = nt.NtQueryInformationProcess(h, 60, b, len(b), ctypes.byref(n))  # ProcessCommandLineInformation
        if r < 0:
            raise OSError(f"ligne de commande illisible (code {r & 0xFFFFFFFF:08X})")
        t = Texte.from_buffer(b)
        ligne = ctypes.wstring_at(t.texte, t.taille // 2) if t.taille else ""
    finally:
        k.CloseHandle(h)
    if not ligne:
        return []
    c = ctypes.c_int()
    v = sh.CommandLineToArgvW(ligne, ctypes.byref(c))
    if not v:
        raise OSError("ligne de commande illisible")
    try:
        return [v[i] for i in range(c.value)]
    finally:
        k.LocalFree(v)


class Maps:
    """une carte par jeu ({jeu: chemin}) ; celle du jeu lancé, chargée à la première demande.
    Le plugin ne dit pas quel jeu tourne : on regarde les programmes lancés, toutes les 10 s.
    shortcut: lire game_id dans le plugin quand on retouchera la DLL."""

    def __init__(self, paths):
        self.paths = {g: p for g, p in paths.items() if os.path.exists(p)}
        self.loaded, self.game, self.t = {}, None, 0.0
        self.lock = threading.Lock()

    def set(self, g, path):
        """carte (re)faite pendant que le serveur tourne : remplace l'ancienne, rechargée à la prochaine demande."""
        with self.lock:
            self.paths = {**self.paths, g: path}  # dictionnaire remplacé d'un coup : lu sans verrou ailleurs
            self.loaded.pop(g, None)

    def running(self):
        if len(self.paths) <= 1:
            return next(iter(self.paths), None)
        if time.time() - self.t > 10:
            self.t = time.time()
            try:
                noms = programmes()
                self.game = next((g for exe, g in GAME_EXE.items() if exe in noms and g in self.paths), self.game)
            except OSError as e:
                print(f"jeu lancé non reconnu : {e}", flush=True)
        return self.game

    def get(self):
        g = self.running()
        if g is None:
            return None
        with self.lock:
            if g not in self.loaded:
                try:
                    self.loaded[g] = Router(self.paths[g])
                    self.loaded[g].game = g
                    self.loaded[g].faite = int(os.path.getmtime(self.paths[g]))  # le téléphone recharge son dessin quand la carte est refaite
                    print(f"carte {g} : {self.paths[g]}", flush=True)
                except (OSError, ValueError, KeyError) as e:
                    print(f"carte {g} illisible ({e}) : guidage sans itinéraire", flush=True)
                    self.loaded[g] = None
                if self.loaded[g]:  # vue d'ensemble prête avant la première ouverture de la grande carte
                    threading.Thread(target=self.loaded[g].overview, daemon=True).start()
            return self.loaded[g]


SEC = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
}
CSP = ("default-src 'none'; script-src 'nonce-{n}'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
PHONE = ("/", "/index.html", "/state", "/net", "/overview")  # réservé aux appareils appairés (et à ce PC)
MAX_BODY = 2048


class Affichage:
    """ce que montrent les téléphones, choisi sur la page du PC : genres de lieux masqués, vue (guidage ou carte),
    unités des distances de manœuvre, taille de l'écriture, thème de la grande carte et voix. Gardé dans affichage.json."""
    VUES = ("guidage", "carte")
    UNITES = ("jeu", "monde")   # « jeu » : comme le GPS du jeu (mètres du monde × échelle) ; « monde » : mètres réellement parcourus
    TEXTES = ("petit", "normal", "grand", "enorme")   # taille de l'écriture des bandeaux (colonne de droite en mode paysage)
    THEMES = ("sombre", "clair")                      # couleurs de la grande carte
    LANGUES = langue.CHOIX

    def __init__(self, path):
        with open(os.path.join(HERE, "lieux.js"), encoding="utf-8") as f:
            self.genres = re.findall(r"\['(\w+)','[^']+','#", f.read())
        self.path, self.lock = path, threading.Lock()
        self.d = {"masques": [], "vue": "guidage", "unites": "jeu", "texte": "normal", "theme": "sombre", "voix": False, "langue": "auto"}
        try:
            with open(path, encoding="utf-8") as f:
                self.d = self._lire(json.load(f)) or self.d
        except (OSError, ValueError):
            pass

    def _lire(self, d):
        """choix valides de d ; None si d n'a pas la bonne forme."""
        if not isinstance(d, dict) or not isinstance(d.get("masques"), list) or d.get("vue") not in self.VUES:
            return None
        # un fichier (ou un envoi) d'une version antérieure n'a pas toutes les clés : chacune retombe sur son défaut
        return {"masques": [g for g in self.genres if g in d["masques"]], "vue": d["vue"],
                "unites": d["unites"] if d.get("unites") in self.UNITES else "jeu",
                "texte": d["texte"] if d.get("texte") in self.TEXTES else "normal",
                "theme": d["theme"] if d.get("theme") in self.THEMES else "sombre",
                "voix": bool(d.get("voix")),
                "langue": d["langue"] if d.get("langue") in self.LANGUES else "auto"}

    def regler(self, d):
        n = self._lire(d)
        if n is None:
            return False
        with self.lock:
            self.d = n
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                with open(self.path + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(n, f)
                os.replace(self.path + ".tmp", self.path)
            except OSError as e:
                print(f"affichage : choix non enregistré ({e}), gardé jusqu'à l'arrêt", flush=True)
        return True


def secteurs_zip(paths):
    """(zip, nombre de secteurs) des secteurs qu'aucune version du GPS ne sait lire, tous jeux confondus.

    Chaque construction de carte dépose son propre zip à côté d'elle (build_map.ecrire_echantillons) ; on les
    rassemble ici pour que le joueur n'ait qu'un fichier à envoyer. Il ne contient que des morceaux de carte du
    jeu : ni compte, ni réseau, ni sauvegarde."""
    import io
    import zipfile
    out, n = io.BytesIO(), 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for g, carte in sorted(paths.items()):
            src = os.path.splitext(carte)[0] + "_secteurs.zip"
            try:
                with zipfile.ZipFile(src) as z:
                    for m in z.namelist():
                        dst.writestr(f"{g}/{m}", z.read(m))
                        n += m != "manifeste.txt"
            except (OSError, zipfile.BadZipFile, ValueError):
                continue   # jeu sans carte construite par cette version, ou zip abîmé : on envoie le reste
    return out.getvalue(), n


def _page(name, minimap=False):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        html = f.read()
    if minimap:
        with open(MINIMAP, encoding="utf-8") as f:
            html = html.replace("/*MINIJS*/", f.read().replace("</", "<\\/"), 1)
    if "/*LIEUXJS*/" in html:
        with open(os.path.join(HERE, "lieux.js"), encoding="utf-8") as f:
            html = html.replace("/*LIEUXJS*/", f.read().replace("</", "<\\/"), 1)
    return {l: langue.page(html, l) for l in ("fr", "en")}


def make_handler(source, maps, pairing, affichage, hooks=None, port=9765, ca=None):
    """pairing : appareils autorisés (pairing.Pairing) ; hooks : lanceur (fenêtre, zone de notification, mise à jour), facultatif."""
    evenements = Evenements()
    tampon = rapport.Tampon()   # dernières minutes de guidage, en mémoire : jointes au rapport de bug
    import pairing as P
    pages = {"gps": _page("gps.html", True), "pair": _page("pair.html"), "pc": _page("pc.html")}
    lock = threading.Lock()  # Navigator n'est pas prévu pour deux requêtes à la fois

    class H(BaseHTTPRequestHandler):
        server_version = "ZGPS"
        sys_version = ""
        protocol_version = "HTTP/1.0"

        def log_message(self, *a):
            pass

        def _send(self, body, code=200, ctype="application/json", extra=None, enc=None, nonce=None):
            b = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            if enc:
                self.send_header("Content-Encoding", enc)
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-store")
            for k, v in SEC.items():
                self.send_header(k, v)
            self.send_header("Content-Security-Policy", CSP.format(n=nonce or secrets.token_urlsafe(12)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)

        def _langue(self):
            choix = affichage.d["langue"]
            return choix if choix != "auto" else langue.du_navigateur(self.headers.get("Accept-Language"))

        def _html(self, key):
            n = secrets.token_urlsafe(16)
            html = pages[key][self._langue()].replace("<html ", f'<html data-choix="{affichage.d["langue"]}" ', 1)   # la page se recharge si ce choix change
            return self._send(html.replace("<script>", f'<script nonce="{n}">'), ctype="text/html; charset=utf-8", nonce=n)

        def _json(self, obj, code=200, extra=None):
            return self._send(json.dumps(obj, ensure_ascii=False), code, "application/json; charset=utf-8", extra)

        def _guard(self):
            """vrai si la requête peut continuer ; sinon la réponse de refus est déjà partie."""
            ip = self.client_address[0]
            if not P.is_local_client(ip):
                self._send("refusé : réseau local seulement", 403, "text/plain; charset=utf-8")
                return False
            if not P.host_ok(self.headers.get("Host")):
                self._send("hôte refusé", 400, "text/plain; charset=utf-8")
                return False
            return True

        def _local(self):
            return P.is_loopback(self.client_address[0])

        def _admin(self):
            """page du PC : depuis ce PC seulement, avec l'en-tête X-ZGPS (un site web ne peut pas l'envoyer à localhost sans pré-vol CORS, que l'on refuse)."""
            return self._local() and self.headers.get("X-ZGPS") == "pc"

        def _body(self):
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if not 0 < n <= MAX_BODY or "json" not in (self.headers.get("Content-Type") or ""):
                    if 0 < n <= 65536:
                        self.rfile.read(n)  # lu et jeté : la réponse 400 arrive au lieu d'une connexion coupée
                    return None
                d = json.loads(self.rfile.read(n))
                return d if isinstance(d, dict) else None
            except (ValueError, OSError):
                return None

        def do_OPTIONS(self):  # pré-vol CORS : jamais accordé
            self._send("", 403, "text/plain")

        def do_GET(self):
            if not self._guard():
                return
            path, _, qs = self.path.partition("?")
            if path == "/p":
                return self._html("pair")
            if path == "/manifest.webmanifest":
                return self._send(MANIFEST, ctype="application/manifest+json")
            if path == "/ca.crt" and ca:  # autorité locale à installer sur le téléphone (certificat public, sans secret)
                import tlscert
                return self._send(tlscert.ca_der(ca), ctype="application/x-x509-ca-cert", extra={"Content-Disposition": 'attachment; filename="GPS-Zyphro.crt"'})
            if path in ("/icon.png", "/apple-touch-icon.png"):
                return self._send(icon_png(), ctype="image/png", extra={"Cache-Control": "max-age=86400"})
            if path == "/pc" or path.startswith("/api/pc/"):
                return self._get_admin(path)
            if path in PHONE:
                if not (self._local() or pairing.check_cookie(self.headers.get("Cookie"), self.client_address[0])):
                    if path in ("/", "/index.html"):
                        return self._send("", 302, "text/plain", {"Location": "/p"})
                    return self._json({"erreur": "appareil non autorisé"}, 401)
                return self._get_phone(path, qs)
            return self._json({"erreur": "introuvable"}, 404)

        def _rapport(self, d):
            """POST /api/pc/rapport : rapport de bug envoyé au point d'entrée Zyphro (temporaire, voir rapport.py).

            Le navigateur n'envoie rien lui-même : il donne la description, le GPS joint le diagnostic, les
            dernières minutes de guidage et la carte autour, puis fait l'envoi. Si l'envoi échoue, le rapport
            est rendu tel quel pour être enregistré et transmis à la main — le GPS ne dépend d'aucun site.
            """
            texte = str(d.get("description") or "").strip()
            if not texte:
                return self._json({"erreur": "décris le problème en quelques mots"}, 400)
            etat = {"jeux": {g: "carte chargée" for g in sorted(maps.paths)}, "cartes": dict(maps.paths)}
            if hooks and hasattr(hooks, "jeux_vus"):
                etat["jeux"] = hooks.jeux_vus() or etat["jeux"]
            try:
                texte_diag = diagnostic.texte(etat)
            except Exception as e:                      # un diagnostic qui casse ne doit pas empêcher le rapport
                texte_diag = "diagnostic indisponible : %s" % type(e).__name__
            with lock:
                corps = rapport.construire(texte, etat, texte_diag, tampon, maps.get(), jeu=maps.running())
            corps = rapport.alleger(corps, MAX_RAPPORT)
            if d.get("sans_envoi"):                     # « enregistrer plutôt qu'envoyer »
                return self._json({"ok": True, "rapport": corps, "poids": rapport.poids(corps)})
            ok, info = rapport.envoyer(corps)
            diagnostic.note("rapport de bug : " + ("envoyé (%s)" % info if ok else "échec (%s)" % info))
            if ok:
                return self._json({"ok": True, "id": info})
            return self._json({"ok": False, "erreur": re.sub("^(refusé|erreur|envoi impossible)", lambda m: langue.tr(self._langue(), m[0]), info), "rapport": corps}, 200)

        def _get_admin(self, path):
            if not self._local():
                return self._json({"erreur": "réservé au PC du jeu"}, 403)
            if path == "/pc":
                return self._html("pc")
            if not self._admin():
                return self._json({"erreur": "en-tête manquant"}, 403)
            if path == "/api/pc/diagnostic":
                etat = {"jeux": {g: "carte chargée" for g in sorted(maps.paths)}, "cartes": dict(maps.paths)}
                if hooks and hasattr(hooks, "jeux_vus"):
                    etat["jeux"] = hooks.jeux_vus() or etat["jeux"]
                corps = diagnostic.texte(etat)
                try:
                    diagnostic.ecrire(etat)          # une copie à côté des cartes, s'il préfère la pièce jointe
                except OSError:
                    pass
                return self._send(corps, ctype="text/plain; charset=utf-8",
                                  extra={"Content-Disposition": 'attachment; filename="zgps-diagnostic.txt"'})
            if path == "/api/pc/secteurs":
                z, n = secteurs_zip(maps.paths)
                if not n:
                    return self._json({"erreur": "aucun secteur illisible : rien à envoyer"}, 404)
                return self._send(z, ctype="application/zip",
                                  extra={"Content-Disposition": 'attachment; filename="zgps-secteurs.zip"'})
            if path == "/api/pc/status":
                inv = pairing.current_invite()
                ip = lan_ip()
                sch = "https" if ca else "http"
                url = f"{sch}://{ip}:{port}/p#{inv['token']}"
                st = pairing.snapshot()
                if ca:
                    import tlscert
                    st["tls"] = {"empreinte": tlscert.fingerprint(ca), "ca": f"{sch}://{ip}:{port}/ca.crt"}
                st.update(invite={"url": f"{sch}://{ip}:{port}/", "code": inv["code"], "reste": int(inv["exp"] - time.time()), "qr": qr.svg(url, 240)},
                          lan=ip != "127.0.0.1", jeu=maps.running(),
                          cartes=sorted(maps.paths), affichage=affichage.d, telemetrie=bool(to_view(source.read()).get("ok")))
                if hooks:
                    st.update(hooks.status(self._langue()))
                return self._json(st)
            return self._json({"erreur": "introuvable"}, 404)

        def _get_phone(self, path, qs):
            enc = None
            router = maps.get() if path in ("/state", "/net", "/overview") else None
            if path in ("/", "/index.html"):
                return self._html("gps")
            if path == "/state":
                d = source.read()
                m = to_view(d)
                with lock:
                    evenements.ajoute(m, d, time.time())
                m["affichage"] = affichage.d
                if router and m.get("ok"):
                    m["game"], m["carte"] = router.game, getattr(router, "faite", 0)
                    with lock:
                        router.update(m, time.time())
                tampon.ajoute(m)   # même sans carte : la position et la mission aident déjà à situer un problème
                return self._json(m)
            if path == "/net" and router:
                q = dict(p.split("=", 1) for p in qs.split("&") if "=" in p)
                try:
                    x, z = float(q["x"]), float(q["z"])
                    r = min(NET_RMAX, max(500.0, float(q.get("r", NET_R))))
                except (KeyError, ValueError):
                    return self._json({"erreur": "paramètres"}, 400)
                if not (math.isfinite(x) and math.isfinite(z) and math.isfinite(r)):
                    return self._json({"erreur": "paramètres"}, 400)
                body = json.dumps(router.net(x, z, r), separators=(",", ":")).encode("utf-8")
                if "gzip" in self.headers.get("Accept-Encoding", "") and len(body) > 50000:
                    body, enc = gzip.compress(body, 5), "gzip"
                return self._send(body, enc=enc)
            if path == "/overview" and router:
                if "gzip" in self.headers.get("Accept-Encoding", ""):
                    return self._send(router.overview(), enc="gzip")
                return self._send(gzip.decompress(router.overview()))
            return self._json({"erreur": "pas de carte"}, 404)

        def do_POST(self):
            if not self._guard():
                return
            path = self.path.partition("?")[0]
            ip = self.client_address[0]
            d = self._body()
            if d is None:
                return self._json({"erreur": "requête invalide"}, 400)
            if path == "/api/phone/diag":
                if not (self._local() or pairing.check_cookie(self.headers.get("Cookie"), ip)):
                    return self._json({"erreur": "appareil non autorisé"}, 401)
                diagnostic.appareil(ip, {**d, "ua": self.headers.get("User-Agent", "")[:200]})
                return self._json({"ok": True})
            if path == "/api/pair":
                code, r = pairing.start(ip, self.headers.get("User-Agent"), d.get("t"), d.get("code"), self._langue())
                return self._json(r, code)
            if path == "/api/pair/wait":
                r, cookie = pairing.wait(d.get("rid"), d.get("secret"))
                return self._json(r, 200, {"Set-Cookie": pairing.cookie_header(cookie)} if cookie else None)
            if not path.startswith("/api/pc/"):
                return self._json({"erreur": "introuvable"}, 404)
            if not self._admin():
                return self._json({"erreur": "réservé au PC du jeu"}, 403)
            act = path[8:]
            if act == "rapport":
                return self._rapport(d)
            if act == "decide":
                ok = pairing.decide(str(d.get("rid", "")), d.get("allow") is True, d.get("name"))
            elif act == "revoke":
                ok = pairing.revoke(str(d.get("id", "")))
            elif act == "rename":
                ok = pairing.rename(str(d.get("id", "")), d.get("name"))
            elif act == "invite":
                ok = bool(pairing.current_invite(force=True))
            elif act == "affichage":
                ok = affichage.regler(d)
            elif hooks and act in hooks.ACTIONS:
                ok = hooks.action(act, d)
            else:
                return self._json({"erreur": "introuvable"}, 404)
            return self._json({"ok": bool(ok)}, 200 if ok else 409)
    return H


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # aucun paquet envoyé : sert seulement à choisir l'interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


MANIFEST = json.dumps({
    "name": "GPS Zyphro (ETS2 / ATS)", "short_name": "GPS Zyphro", "start_url": "/", "scope": "/", "display": "fullscreen", "orientation": "any",
    "background_color": "#16202b", "theme_color": "#16202b",
    "icons": [{"src": "/icon.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"}]}, ensure_ascii=False)
_ICON = []


def icon_png(n=192):
    """icône de l'écran d'accueil (logo Zyphro : carré sombre, Z blanc, bande rouge), fabriquée sans bibliothèque d'images."""
    if _ICON:
        return _ICON[0]
    import struct
    import zlib
    rows = []
    for y in range(n):
        row = bytearray([0])
        v = y / n
        for x in range(n):
            u = x / n
            px = (22, 32, 43)
            if 0.25 < u < 0.75 and (0.26 < v < 0.36 or 0.64 < v < 0.74):
                px = (255, 255, 255)  # barres du Z
            elif 0.26 <= v <= 0.74 and abs((u - 0.25) - (0.74 - v) * (0.5 / 0.48)) < 0.065 and 0.25 < u < 0.75:
                px = (255, 255, 255)  # diagonale du Z
            if 0.80 < v < 0.86 and 0.25 < u < 0.75:
                px = (230, 57, 70)  # bande rouge
            row += bytes(px)
        rows.append(bytes(row))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b"")
    _ICON.append(png)
    return png


class Server(ThreadingHTTPServer):
    """serveur du GPS : HTTPS si un contexte TLS est donné. La poignée de main TLS se fait dans le fil de la requête (un client lent ne bloque pas
    les autres) ; une requête en HTTP simple sur le même port est renvoyée vers HTTPS."""
    daemon_threads = True
    allow_reuse_address = os.name != "nt"  # Windows : SO_REUSEADDR laisserait un second GPS prendre le même port

    def __init__(self, addr, handler, ctx=None):
        super().__init__(addr, handler)
        self.ctx = ctx

    def handle_error(self, request, client_address):
        """client parti, certificat refusé, délai dépassé : rien à journaliser ; une vraie erreur du GPS, si."""
        import ssl
        e = sys.exc_info()[1]
        if isinstance(e, (ConnectionError, TimeoutError, ssl.SSLError, socket.timeout)):
            return
        import traceback
        traceback.print_exc()

    def finish_request(self, request, client_address):
        import pairing as P
        request.settimeout(20)
        if not P.is_local_client(client_address[0]):
            return
        if self.ctx is None:
            return self.RequestHandlerClass(request, client_address, self)
        try:
            first = request.recv(1, socket.MSG_PEEK)
        except OSError:
            return
        if first != b"\x16":  # pas une poignée de main TLS : sans doute http:// tapé à la main
            return self._redirect(request)
        import ssl
        try:
            tls = self.ctx.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError):
            return
        try:
            self.RequestHandlerClass(tls, client_address, self)
        finally:
            try:
                tls.close()
            except OSError:
                pass

    def _redirect(self, request):
        import pairing as P
        try:
            head = request.recv(4096).decode("latin-1")
        except OSError:
            return
        line = head.split("\r\n", 1)[0].split(" ")
        host = next((l.split(":", 1)[1].strip() for l in head.split("\r\n")[1:] if l.lower().startswith("host:")), "")
        path = line[1] if len(line) > 2 and line[1].startswith("/") else "/"
        if not P.host_ok(host):
            return
        loc = f"https://{host}{path}".replace("\r", "").replace("\n", "")
        try:
            request.sendall(f"HTTP/1.0 301 Moved Permanently\r\nLocation: {loc}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode("latin-1", "replace"))
        except OSError:
            pass


def lan_ips():
    """adresses IPv4 privées de ce PC (celles que le téléphone peut joindre), l'interface par défaut en premier."""
    import pairing as P
    first = lan_ip()
    ips = {first}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    ok = [i for i in ips if P.is_local_client(i) and not P.is_loopback(i)]
    return sorted(ok, key=lambda i: i != first)


def make_server(port, source, maps, data_dir, hooks=None, on_request=None, bind="0.0.0.0", tls=True):
    """serveur prêt à tourner (serve_forever) et ses appareils autorisés. tls : HTTPS avec les certificats de data_dir/tls (faits au besoin)."""
    import pairing as P
    pairing = P.Pairing(os.path.join(data_dir, "appareils.json"), on_request=on_request)
    ctx = ca = None
    if tls:
        import ssl
        import tlscert
        try:
            crt, key, ca = tlscert.ensure(os.path.join(data_dir, "tls"), lan_ips())
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            ctx.load_cert_chain(crt, key)
        except (OSError, ValueError, ssl.SSLError) as e:
            print(f"HTTPS impossible ({e}) : le GPS reste en HTTP", flush=True)
            ctx = ca = None
    srv = Server((bind, port), make_handler(source, maps, pairing, Affichage(os.path.join(data_dir, "affichage.json")), hooks, port, ca), ctx)
    srv.scheme = "https" if ctx else "http"
    diagnostic.note(f"serveur {srv.scheme} sur le port {port} ; cartes : "
                    + (", ".join(f"{g} ({os.path.basename(c)})" for g, c in sorted(maps.paths.items())) or "aucune")
                    + f" ; télémétrie : {type(source).__name__}")
    return srv, pairing


def parse_args(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9765)
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--map", action="append", metavar="[JEU=]CHEMIN",
                    help="carte construite par build_map.py ; JEU = ets2 ou ats (répétable). Défaut : gps_map_ets2.json et gps_map_ats.json à côté")
    ap.add_argument("--replay", nargs=4, metavar=("ENTREPRISE", "VILLE", "ENTREPRISE", "VILLE"), help="démo sur la vraie carte, d'un dépôt à l'autre")
    ap.add_argument("--http", action="store_true", help="sans HTTPS (essais)")
    ap.add_argument("--data", default=os.path.join(HERE, "donnees"), help="dossier des appareils autorisés (appareils.json)")
    return ap.parse_args(argv)


def build(a):
    """cartes et source de télémétrie d'après les arguments."""
    paths = {g: os.path.join(HERE, f"gps_map_{g}.json") for g in ("ets2", "ats")}
    if a.map:
        paths = dict((m.split("=", 1) if "=" in m and m.split("=", 1)[0] in ("ets2", "ats") else ("ets2", m)) for m in a.map)
    maps = Maps(paths)
    print("cartes : " + (", ".join(f"{g} ({p})" for g, p in maps.paths.items()) or "aucune (pas d'itinéraire, seulement la position)"), flush=True)
    if a.replay:
        source = Replay(maps.get(), a.replay[:2], a.replay[2:])
    elif a.demo:
        source = Demo()
    else:
        from telemetry import Telemetry
        source = Telemetry()
    return source, maps


def main(argv=None):
    a = parse_args(argv)
    source, maps = build(a)
    srv, _ = make_server(a.port, source, maps, a.data, tls=not a.http)
    print(f"GPS Zyphro : ouvrir {srv.scheme}://{lan_ip()}:{a.port}/ sur la tablette ou le téléphone, et la page d'appairage {srv.scheme}://localhost:{a.port}/pc sur ce PC (Ctrl+C pour arrêter)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
