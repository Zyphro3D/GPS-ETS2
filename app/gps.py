"""GPS du freeroam (carte Eifel, jeu 0.10) : itinéraire, position sur la route, instructions et distance restante.

Moteur repris de ZCoach (12/12/2026). Données : carte construite par build_map.py, repère x, z du jeu, en mètres.
  nodes [x, z, …], names [], edges [a, b, longueur, nom|-1, classe, flags, …] ;
  flags 1 = sens unique a→b, 2 = rond-point, 4 = hors des routes du trafic du jeu (évité : coût × 4),
  16 = évité par le GPS du jeu (« GPS avoid » de l'éditeur de carte) : pris seulement si c'est la seule issue,
  32 = voie qui relie une branche à l'anneau d'un rond-point : aucun virage n'y est annoncé.
Gauche et droite dans le repère du jeu (mesuré sur PC, voir rpclient.guide) : un virage à droite donne
un produit vectoriel ux·vz − uz·vx positif entre la direction d'arrivée u et celle de sortie v.
Noms de rues : © les contributeurs d'OpenStreetMap (ODbL), mention affichée avec les noms.
"""
import heapq
import json
import math
from pathlib import Path

DATA = Path(__file__).with_name('gps_eifel.json')
CELL = 100.0          # case de l'index des tronçons pour la projection (m)
SNAP_M = 40.0         # au-delà, la voiture n'est pas sur le réseau
OFF_ROUTE_M = 40.0    # hors de l'itinéraire au-delà de cette distance…
OFF_ROUTE_S = 3.0     # … pendant ce temps : recalcul
AVOID = 4.0           # coût des tronçons absents du trafic du jeu
BARRED_M = 20000.0    # coût ajouté à chaque tronçon évité par le GPS du jeu (drapeau 16)
ARRIVED_M = 30.0
UTURN_M = 250.0       # coût d'un demi-tour au départ (en mètres de route) : continuer jusqu'au carrefour suivant si ce n'est pas bien plus long
WRONG_M = 40.0        # on s'éloigne le long de l'itinéraire de plus que cela : contresens, demi-tour demandé
WRONG_S = 8.0         # … et si ça dure : nouvel itinéraire depuis la marche réelle (qui peut garder le demi-tour)
TRUCK_UTURN_M = 20000.0  # camion avec remorque : demi-tour quasi interdit (gardé seulement si c'est la seule issue)
MERGE_M = 25.0        # deux changements de direction plus proches que cela : une seule instruction (carrefour décalé)
ATTRIBUTION = '© OpenStreetMap contributors'


def _road(name):
    """« B 257 (Hauptstraße) » → « B 257 » : la traversée d'un village sur la même route n'est pas un changement de route."""
    return (name or '').split(' (')[0]


def _cross(u, v):
    return u[0] * v[1] - u[1] * v[0]


def turn_angle(u, v):
    """angle signé en degrés de la direction u à la direction v : positif = à droite (repère du jeu)."""
    a = math.degrees(math.atan2(_cross(u, v), u[0] * v[0] + u[1] * v[1]))
    return round(a, 1)


def maneuver(angle):
    """nature du changement de direction d'après l'angle signé."""
    a = abs(angle)
    side = 'right' if angle > 0 else 'left'
    if a < 25:
        return 'straight'
    if a < 50:
        return 'slight_' + side
    if a < 140:
        return side
    if a < 165:
        return 'sharp_' + side
    return 'uturn'


class Graph:
    def __init__(self, data):
        n = data['nodes']
        self.xy = [(n[i], n[i + 1]) for i in range(0, len(n), 2)]
        self.names = data['names']
        self.classes = data.get('classes', [])
        self.places = [dict(name=p[0], kind=p[1], x=p[2], z=p[3]) for p in data.get('places', [])]
        E = data['edges']
        self.edges = [tuple(E[i:i + 6]) for i in range(0, len(E), 6)]
        sp = data.get('speeds') or []
        self.speeds = sp if len(sp) == len(self.edges) else []   # km/h par tronçon (-1 sans limite, 0 inconnue), d'après OSM
        self.out = [[] for _ in self.xy]       # sommet → [(voisin, n° de tronçon, coût)]
        for k, (a, b, ln, _nm, _cl, fl) in enumerate(self.edges):
            c = ln * (AVOID if fl & 4 else 1.0) + (BARRED_M if fl & 16 else 0.0)
            self.out[a].append((b, k, c))
            if not fl & 1:
                self.out[b].append((a, k, c))
        self.grid = {}
        for k, (a, b, *_r) in enumerate(self.edges):
            (x1, z1), (x2, z2) = self.xy[a], self.xy[b]
            for cx in range(int(min(x1, x2) // CELL), int(max(x1, x2) // CELL) + 1):
                for cz in range(int(min(z1, z2) // CELL), int(max(z1, z2) // CELL) + 1):
                    self.grid.setdefault((cx, cz), []).append(k)

    @classmethod
    def load(cls, path=DATA):
        with open(path, encoding='utf-8') as f:
            return cls(json.load(f))

    def net(self):
        """réseau pour la carte de la page RP : sommets arrondis au mètre, tronçons [a, b, grande route 0|1] (chemins exclus)."""
        big = {i for i, c in enumerate(self.classes) if c in ('motorway', 'trunk', 'primary', 'secondary')}
        track = self.classes.index('track') if 'track' in self.classes else -1
        return dict(nodes=[round(c) for p in self.xy for c in p],
                    edges=[v for a, b, _l, _n, c, _f in self.edges if c != track for v in (a, b, int(c in big))], attribution=ATTRIBUTION)

    def name(self, k):
        nm = self.edges[k][3]
        return self.names[nm] if nm >= 0 else None

    def drive_time(self, edges):
        """durée estimée (s) sur ces tronçons : 85 % de la limitation (50 si inconnue, 130 sans limite)."""
        out = 0.0
        for k in edges:
            v = self.speeds[k] if self.speeds else 0
            v = 130 if v == -1 else v if v and v > 0 else 50
            out += self.edges[k][2] / (v / 3.6 * 0.85)
        return out

    def limit(self, x, z, heading=None):
        """limitation de vitesse (km/h) du tronçon sous la voiture : nombre, -1 sans limite, None inconnue ou hors route.
        heading : cap du jeu (avant = (-sin, cos)), pour choisir la bonne route à un croisement."""
        if not self.speeds:
            return None
        hit = self.project(x, z, None if heading is None else (-math.sin(heading), math.cos(heading)))
        v = self.speeds[hit[0]] if hit else 0
        return v or None

    def project(self, x, z, direction=None, limit=SNAP_M):
        """tronçon le plus proche : (n° de tronçon, t de 0 en a à 1 en b, distance) ou None.
        Avec une direction de marche, un tronçon à contresens d'un sens unique est écarté et l'alignement départage."""
        best = None
        cx, cz = int(x // CELL), int(z // CELL)
        seen = set()
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                for k in self.grid.get((cx + dx, cz + dz), ()):
                    if k in seen:
                        continue
                    seen.add(k)
                    a, b, _ln, _nm, _cl, fl = self.edges[k]
                    (x1, z1), (x2, z2) = self.xy[a], self.xy[b]
                    vx, vz = x2 - x1, z2 - z1
                    L2 = vx * vx + vz * vz or 1e-9
                    t = max(0.0, min(1.0, ((x - x1) * vx + (z - z1) * vz) / L2))
                    d = math.hypot(x1 + t * vx - x, z1 + t * vz - z)
                    if d > limit:
                        continue
                    score = d
                    if direction is not None:
                        L = math.sqrt(L2)
                        cos = (vx * direction[0] + vz * direction[1]) / (L * (math.hypot(*direction) or 1e-9))
                        if fl & 1 and cos < -0.3:
                            continue                       # sens interdit
                        score += 15.0 * (1 - abs(cos))      # route parallèle à la marche préférée
                    if best is None or score < best[3]:
                        best = (k, t, d, score)
        return best[:3] if best else None

    def route(self, start, goal, direction=None, uturn_m=UTURN_M, turn_back_m=0.0):
        """itinéraire de start (x, z) à goal (x, z) : liste de sommets, de points (x, z) et de tronçons, ou None.
        Les deux bouts sont projetés sur le réseau ; départ dans le sens de marche si un sens unique l'impose."""
        ps, pg = self.project(*start, direction=direction), self.project(*goal, limit=500.0)
        if ps is None or pg is None:
            return None
        ks, ts, _ = ps
        kg, tg, _ = pg
        a, b, ln, _nm, _cl, fl = self.edges[ks]
        w = AVOID if fl & 4 else 1.0
        S, G = -1, -2                                  # sommets virtuels : position de la voiture et destination
        # sens de marche connu : repartir en arrière coûte un demi-tour (annoncé) ; inconnu : les deux sens au même prix
        back_dir = False
        if direction is not None:
            vx, vz = self.xy[b][0] - self.xy[a][0], self.xy[b][1] - self.xy[a][1]
            back_dir = vx * direction[0] + vz * direction[1] < 0
        first = [(b, ks, (1 - ts) * ln * w + (uturn_m if back_dir else 0.0))]
        if not fl & 1:
            first.append((a, ks, ts * ln * w + (uturn_m if direction is not None and not back_dir else 0.0)))
        behind = a if not back_dir else b      # sommet derrière la voiture : y partir = demi-tour
        ga, gb, gln, _gn, _gc, gfl = self.edges[kg]
        gw = AVOID if gfl & 4 else 1.0
        to_goal = {ga: tg * gln * gw}
        if not gfl & 1:
            to_goal[gb] = (1 - tg) * gln * gw
        gx, gz = self.xy[ga][0] + tg * (self.xy[gb][0] - self.xy[ga][0]), self.xy[ga][1] + tg * (self.xy[gb][1] - self.xy[ga][1])
        sx, sz = self.xy[a][0] + ts * (self.xy[b][0] - self.xy[a][0]), self.xy[a][1] + ts * (self.xy[b][1] - self.xy[a][1])
        if ks == kg and (tg >= ts or not fl & 1):      # même tronçon, dans le bon sens : tout droit
            ut = direction is not None and ((tg >= ts) == back_dir)
            # durée : la fraction du tronçon réellement parcourue (sans cela, un trajet sur un seul tronçon n'a pas d'arrivée estimée)
            return dict(nodes=[], points=[(sx, sz), (gx, gz)], edges=[ks], length=abs(tg - ts) * ln,
                        time=self.drive_time([ks]) * abs(tg - ts), uturn=ut)

        def h(v):
            return math.hypot(self.xy[v][0] - gx, self.xy[v][1] - gz)
        dist, back, heap = {}, {}, []
        for v, k, c in first:
            if c < dist.get(v, math.inf):
                dist[v], back[v] = c, (S, k)
                heapq.heappush(heap, (c + h(v), c, v))
        end = None
        while heap:
            _f, c, v = heapq.heappop(heap)
            if c > dist.get(v, math.inf):
                continue
            if v == G:
                end = G
                break
            p = back[v][0]
            px, pz = (sx, sz) if p == S else self.xy[p]
            if v in to_goal:
                cg = c + to_goal[v]
                if turn_back_m:  # dernier bout vers le but en revenant sur ses pas
                    ix, iz = self.xy[v][0] - px, self.xy[v][1] - pz
                    ox, oz = gx - self.xy[v][0], gz - self.xy[v][1]
                    if ix * ox + iz * oz < -0.87 * math.hypot(ix, iz) * math.hypot(ox, oz):
                        cg += turn_back_m
                if cg < dist.get(G, math.inf):
                    dist[G], back[G] = cg, (v, kg)
                    heapq.heappush(heap, (cg, cg, G))
            for u, k, cu in self.out[v]:
                nc = c + cu
                if turn_back_m:  # retour en arrière à un sommet (demi-tour dans un carrefour) : pénalisé
                    ix, iz = self.xy[v][0] - px, self.xy[v][1] - pz
                    ox, oz = self.xy[u][0] - self.xy[v][0], self.xy[u][1] - self.xy[v][1]
                    if ix * ox + iz * oz < -0.87 * math.hypot(ix, iz) * math.hypot(ox, oz):
                        nc += turn_back_m
                if nc < dist.get(u, math.inf):
                    dist[u], back[u] = nc, (v, k)
                    heapq.heappush(heap, (nc + h(u), nc, u))
        if end is None:
            return None                                # destination hors du réseau relié
        nodes, edges, v = [], [], G
        while v != S:
            p, k = back[v]
            edges.append(k)
            if p != S:
                nodes.append(p)
            v = p
        nodes.reverse()
        edges.reverse()
        points = [(sx, sz)] + [self.xy[v] for v in nodes] + [(gx, gz)]
        length = sum(math.hypot(points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1]) for i in range(len(points) - 1))
        return dict(nodes=nodes, points=points, edges=edges, length=length, time=self.drive_time(edges), uturn=direction is not None and bool(nodes) and nodes[0] == behind)

    def instructions(self, r):
        """instructions de l'itinéraire : [{at (m depuis le départ), kind, angle, name, exit}] puis 'arrive'.
        Un changement de direction n'est annoncé qu'à un carrefour (plus de deux voies) ou s'il est franc ;
        un rond-point devient une seule instruction « prendre la n-ième sortie » ; changer de route sans tourner = 'continue'."""
        pts, nodes, edges = r['points'], r['nodes'], r['edges']
        cum = [0.0]
        for i in range(len(pts) - 1):
            cum.append(cum[-1] + math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]))
        out, i = [], 0
        while i < len(nodes):
            v = nodes[i]
            kin, kout = edges[i], edges[i + 1]
            if self.edges[kout][5] & 2 and not self.edges[kin][5] & 2:
                # entrée de rond-point : compter les sorties jusqu'au tronçon qui le quitte
                j, exits = i + 1, 0
                while j < len(nodes) and self.edges[edges[j + 1]][5] & 2:
                    exits += self._exits(nodes[j], edges[j], edges[j + 1])
                    j += 1
                if j < len(nodes):
                    exits += 1                              # la sortie prise
                    out.append(dict(at=cum[i + 1], kind='roundabout', exit=exits, angle=None, name=self.name(edges[j + 1])))
                    i = j + 1
                    continue
            u = (pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
            w = (pts[i + 2][0] - pts[i + 1][0], pts[i + 2][1] - pts[i + 1][1])
            if math.hypot(*u) < 0.5 or math.hypot(*w) < 0.5:   # point en double (départ/arrivée sur un sommet) : pas de direction
                i += 1
                continue
            ang = turn_angle(u, w)
            kind = maneuver(ang)
            branches = len({x for x, _k, _c in self.out[v]} | {a for a, _k, _c in self._into(v)})
            name_in, name_out = self.name(kin), self.name(kout)
            if (self.edges[kin][5] | self.edges[kout][5]) & 32:   # voie d'accès d'un rond-point : pas un choix
                i += 1
                continue
            if kind != 'straight' and (branches > 2 or abs(ang) >= 60):
                out.append(dict(at=cum[i + 1], kind=kind, angle=ang, name=name_out, exit=None))
            elif kind == 'straight' and branches > 2 and name_out and _road(name_out) != _road(name_in):
                out.append(dict(at=cum[i + 1], kind='continue', angle=ang, name=name_out, exit=None))
            i += 1
        merged = []
        for m in out:                                   # deux virages collés (carrefour décalé) : on garde le premier, nom du second
            if merged and m['at'] - merged[-1]['at'] < MERGE_M and m['kind'] != 'roundabout' and merged[-1]['kind'] != 'roundabout':
                merged[-1]['name'] = m['name'] or merged[-1]['name']
                continue
            merged.append(m)
        merged.append(dict(at=cum[-1], kind='arrive', angle=None, name=None, exit=None))
        return merged

    def _into(self, v):
        # tronçons qui arrivent en v (index inverse construit à la demande)
        if not hasattr(self, '_in'):
            self._in = [[] for _ in self.xy]
            for a, lst in enumerate(self.out):
                for b, k, c in lst:
                    self._in[b].append((a, k, c))
        return self._in[v]

    def _exits(self, v, kin, kout):
        """sorties d'un rond-point au sommet v : voies qui en partent hors du rond-point."""
        return 1 if any(k not in (kin, kout) and not self.edges[k][5] & 2 for _u, k, _c in self.out[v]) else 0


class Navigator:
    """suit la voiture le long d'un itinéraire : prochaine instruction, distances, recalcul hors route."""

    def __init__(self, graph, goal, truck=False):
        """truck : semi avec remorque (ETS2/ATS) : pas de demi-tour, la marche arrière n'est pas un contresens."""
        self.g, self.goal, self.truck = graph, goal, truck
        self.route = self.steps = None
        self.last = None            # dernière position, pour la direction de marche
        self.off_since = self.wrong_since = None
        self.best_s = 0.0           # mètres parcourus à contresens du tracé
        self.reroutes = 0

    def _plan(self, x, z, direction):
        self.route = (self.g.route((x, z), self.goal, direction, TRUCK_UTURN_M, TRUCK_UTURN_M) if self.truck
                      else self.g.route((x, z), self.goal, direction))
        self.steps = self.g.instructions(self.route) if self.route else None
        if self.truck and self.steps:  # camion : la manœuvre dans le dépôt d'arrivée n'est pas guidée
            self.steps = [m for m in self.steps if not (m['kind'] == 'uturn' and m['at'] > self.route['length'] - 150.0)]
        if self.route and self.route.get('uturn'):   # le meilleur chemin repart en arrière : demi-tour d'abord
            self.steps.insert(0, dict(at=0.0, kind='uturn', angle=180, name=None, exit=None, now=True))
        self.off_since = self.wrong_since = None
        self.best_s = 0.0

    def _along(self, x, z):
        """(distance parcourue le long de l'itinéraire, écart à l'itinéraire) au plus proche des segments."""
        pts, best, acc = self.route['points'], None, 0.0
        for i in range(len(pts) - 1):
            (x1, z1), (x2, z2) = pts[i], pts[i + 1]
            vx, vz = x2 - x1, z2 - z1
            L = math.hypot(vx, vz) or 1e-9
            t = max(0.0, min(1.0, ((x - x1) * vx + (z - z1) * vz) / (L * L)))
            d = math.hypot(x1 + t * vx - x, z1 + t * vz - z)
            if best is None or d < best[1]:
                best = (acc + t * L, d, (vx / L, vz / L))
            acc += L
        return best[:2] if best else (0.0, 1e9)

    def _against(self, x, z):
        """sens du tracé au plus près de (x, z) (vecteur unitaire)."""
        pts, best = self.route['points'], None
        for i in range(len(pts) - 1):
            (x1, z1), (x2, z2) = pts[i], pts[i + 1]
            vx, vz = x2 - x1, z2 - z1
            L = math.hypot(vx, vz) or 1e-9
            t = max(0.0, min(1.0, ((x - x1) * vx + (z - z1) * vz) / (L * L)))
            d = math.hypot(x1 + t * vx - x, z1 + t * vz - z)
            if best is None or d < best[0]:
                best = (d, vx / L, vz / L)
        return best[1:] if best else (0.0, 0.0)

    def update(self, x, z, t, heading=None):
        """nouvelle position (x, z) au temps t (s) : état du guidage pour l'overlay et la voix.
        heading : cap du véhicule (avant = (-sin h, cos h)) ; donné, il fixe le sens de marche, même à l'arrêt."""
        direction = moved = None
        if self.last and math.hypot(x - self.last[0], z - self.last[1]) > 2.0:
            moved = direction = (x - self.last[0], z - self.last[1])
        if self.last is None or direction is not None:
            self.last = (x, z)
        if heading is not None:
            fwd = (-math.sin(heading), math.cos(heading))
            if moved is not None and moved[0] * fwd[0] + moved[1] * fwd[1] < 0:
                moved = None                       # marche arrière (manœuvre de la remorque) : pas un contresens
            direction = fwd
        if self.route is None:
            self._plan(x, z, direction)
            if self.route is None:
                return dict(state='no_route')
        s, off = self._along(x, z)
        # contresens : la voiture roule à l'opposé du tracé (on reste « sur la route », sans recalcul) → demi-tour
        mv = moved if heading is not None else direction
        if mv is not None:
            ux, uz = self._against(x, z)
            n = math.hypot(*mv) or 1e-9
            self.best_s = self.best_s + n if (ux * mv[0] + uz * mv[1]) / n < -0.5 else 0.0   # mètres parcourus à contresens
        if self.best_s > WRONG_M:
            self.wrong_since = self.wrong_since if self.wrong_since is not None else t
            if self.truck or t - self.wrong_since >= WRONG_S:   # camion : pas de demi-tour demandé, nouvel itinéraire vers l'avant
                self.reroutes += 1
                self._plan(x, z, direction)
                if self.route is None:
                    return dict(state='no_route')
                return dict(self._state(self._along(x, z)[0]), state='rerouted')
            return dict(self._state(s), state='wrong_way', next=dict(at=s, kind='uturn', angle=180, name=None, exit=None, now=True), dist_next=0)
        self.wrong_since = None
        if off > OFF_ROUTE_M:
            self.off_since = self.off_since if self.off_since is not None else t
            if t - self.off_since >= OFF_ROUTE_S:
                self.reroutes += 1
                self._plan(x, z, direction)
                if self.route is None:
                    return dict(state='no_route')
                s, off = self._along(x, z)
                return dict(self._state(s), state='rerouted')
            return dict(self._state(s), state='off_route')
        self.off_since = None
        return self._state(s)

    def _state(self, s):
        left = max(0.0, self.route['length'] - s)
        if left < ARRIVED_M:
            return dict(state='arrived', remaining=0.0, next=None, dist_next=0.0, attribution=ATTRIBUTION)
        nxt = next((m for m in self.steps if m['at'] > s + 5.0 or (m.get('now') and s < 30.0)), self.steps[-1])
        i = self.steps.index(nxt)
        after = self.steps[i + 1] if i + 1 < len(self.steps) else None
        tm = self.route.get('time')
        # remaining et dist_next : mètres du monde (ce que l'on parcourt vraiment) ; eta_s : secondes réelles.
        # server.py met la distance restante et l'arrivée à l'échelle du jeu ; les manœuvres restent en mètres du monde.
        return dict(state='guiding', remaining=round(left), eta_s=round(tm * left / self.route['length']) if tm and self.route['length'] else None, next=nxt, after=after, dist_next=round(max(0.0, nxt['at'] - s)), attribution=ATTRIBUTION)


def pois(g, zones=()):
    """points de la carte : lieux du pack (villages, stations, garages…) puis lieux RP du panneau (péages, radars…), [type, nom, x, z]."""
    return [[p['kind'], p['name'], round(p['x']), round(p['z'])] for p in g.places] + [[z['kind'], z['name'], round(z['x']), round(z['z'])] for z in zones]


_GRAPH = [None]


def graph():
    """réseau de l'Eifel, chargé à la première demande (0,1 s)."""
    if _GRAPH[0] is None:
        _GRAPH[0] = Graph.load()
    return _GRAPH[0]


class Guide:
    """guidage vers le prochain point de la mission RP (le GPS du jeu sert aux balades) ; nouvelle cible = nouvel itinéraire."""

    def __init__(self):
        self.nav = None
        self.target = None

    def clear(self):
        self.nav = self.target = None

    def view(self):
        """itinéraire en cours pour la carte : points arrondis au mètre et destination, ou None."""
        nav = self.nav
        if nav is None or not nav.route:
            return None
        return dict(to=self.target[0], goal=[round(self.target[1]), round(self.target[2])],
                    points=[[round(x), round(z)] for x, z in nav.route['points']], length=round(nav.route['length']))

    def update(self, g, x, z, t, mission=None, heading=None, truck=False):
        """mission = {'name', 'x', 'z'} du prochain point de la mission RP, ou None. Renvoie l'état du guidage ou None."""
        target = (mission['name'], float(mission['x']), float(mission['z'])) if mission else None
        if target is None:
            self.nav = self.target = None
            return None
        if target != self.target:
            self.target, self.nav = target, Navigator(g, target[1:], truck)
        return dict(self.nav.update(x, z, t, heading), to=target[0], mission=True)



FAR_M, NEAR_M = 500.0, 150.0     # annonces vocales : vers 500 m puis vers 150 m avant la manœuvre
FAR_MIN_M = 250.0                # plus près que cela à la première vue : seule l'annonce proche est dite
THEN_M = 120.0                   # manœuvre suivante plus proche que cela : « puis … » dans la même phrase
SPOKEN = ('slight_left', 'slight_right', 'left', 'right', 'sharp_left', 'sharp_right', 'uturn', 'roundabout')


# annonces que le joueur peut couper (page RP, carte GPS ; sinon trop bavard) ; clé -> (libellé, par défaut)
VOICE = {
    'far': ('Annonce vers 500 m', True), 'near': ('Annonce vers 150 m', True), 'then': ('« puis … » pour la manœuvre suivante', True),
    'slight': ('Légers virages (« garde la gauche / droite »)', True), 'cont': ('« Continue tout droit » sur une longue ligne', False),
    'reroute': ('Nouvel itinéraire', True), 'arrive': ('Arrivée et destination hors réseau', True),
}
CONT_M = 2000.0                  # « continue » : seulement si la prochaine manœuvre est à plus de 2 km


def voice_opts(d):
    """réglages sûrs des annonces, quelle que soit l'entrée : {clé: bool}."""
    d = d if isinstance(d, dict) else {}
    return {k: d[k] if isinstance(d.get(k), bool) else v[1] for k, v in VOICE.items()}


def _verb(m, tx):
    k = m['kind']
    if k == 'roundabout':
        return tx("au rond-point, prends la sortie {}", m['exit'])
    return dict(slight_left=tx("garde la gauche"), slight_right=tx("garde la droite"), left=tx("tourne à gauche"), right=tx("tourne à droite"),
                sharp_left=tx("tourne franchement à gauche"), sharp_right=tx("tourne franchement à droite"), uturn=tx("fais demi-tour"))[k]


class Announcer:
    """phrases du GPS pour la voix, sans noms de rues (synthèse locale) : chaque manœuvre est annoncée vers 500 m puis vers 150 m,
    plus l'arrivée, le nouvel itinéraire et la destination hors réseau ; chaque phrase une seule fois (l'état peut être lu plusieurs fois)."""

    def __init__(self):
        self.target, self.done = None, set()

    def __call__(self, st, tx=None, opts=None, imperial=False):
        """st = état renvoyé par Guide.update (ou None) ; tx = traduction (i18n.t) ; opts = voice_opts(). Renvoie la phrase à dire ou None."""
        tx = tx or (lambda s, *a: s.format(*a))
        o = voice_opts(opts)
        if not st:
            self.target, self.done = None, set()
            return None
        key = (st.get('to'), st.get('mission'))
        if key != self.target:
            self.target, self.done = key, set()
        state = st['state']
        if state == 'rerouted':
            self.done = set()           # Navigator ne renvoie 'rerouted' qu'une fois par recalcul : nouvelles manœuvres, nouvelles annonces
            return tx("Nouvel itinéraire.") if o['reroute'] else None
        if state in ('no_route', 'arrived'):
            return self._once((state,), tx("Destination hors réseau.") if state == 'no_route' else tx("Tu es arrivé.")) if o['arrive'] else None
        if state not in ('guiding', 'wrong_way') or not st.get('next'):
            return None
        m, d = st['next'], st['dist_next']
        if m.get('now'):   # demi-tour immédiat (départ en arrière ou contresens) : toujours dit, une fois par épisode
            return self._once(('now', state, round(m['at'] / 100)), tx("Fais demi-tour dès que possible."))
        if o['cont'] and d > CONT_M and m['kind'] != 'arrive':
            return self._once(('cont', m['at']), tx("Continue tout droit."))
        if m['kind'] not in SPOKEN or (not o['slight'] and m['kind'] in ('slight_left', 'slight_right')):
            return None
        tier = 'near' if d <= NEAR_M else 'far' if d <= FAR_M and d > FAR_MIN_M else None
        if tier and not o[tier]:
            return None if tier == 'far' or ('near', m['at']) in self.done else self._mark(('near', m['at']))
        if tier is None or ('near', m['at']) in self.done:
            return None
        if tier == 'far' and ('far', m['at']) in self.done:
            return None
        if imperial:   # unités impériales (réglage de l'overlay) : pieds, arrondis à 100
            text = tx("Dans {} pieds, {}.", max(100, int(round(d * 3.28084 / 100.0)) * 100), _verb(m, tx))
        else:
            text = tx("Dans {} mètres, {}.", max(50, int(round(d / 50.0)) * 50), _verb(m, tx))
        after = st.get('after')
        if tier == 'near' and o['then'] and after and after['kind'] in SPOKEN and after['at'] - m['at'] < THEN_M:
            text = text[:-1] + tx(", puis {}.", _verb(after, tx))
        return self._once((tier, m['at']), text)

    def _mark(self, k):
        self.done.add(k)
        return None

    def _once(self, k, text):
        if k in self.done:
            return None
        self.done.add(k)
        return text


GUIDE = Guide()
ANNOUNCE = Announcer()
