"""Construit le réseau routier du GPS depuis les archives du jeu installé (ETS2 ou ATS), chez le joueur.

    py build_map.py "Z:\\SteamLibrary\\steamapps\\common\\Euro Truck Simulator 2" [sortie.json] [mods.json]

mods.json : liste des mods de carte, dans l'ordre du jeu (mods.py) ; le dernier l'emporte.

Lecture seule des .scs (rien n'est écrit dans le jeu ni redistribué). Sortie au format de gps.py
(format zcoach-gps v2) : nodes [x, z, …], edges [a, b, longueur, nom|-1, classe, flags, …], places
[nom, sorte, x, z], plus companies {jeton: [[x, z, ville], …]} et cities {jeton: [nom, x, z]}.
Repère : x, z du monde SCS en mètres, celui de la télémétrie.
"""
import collections
import glob
import json
import math
import os
import re
import struct
import sys
import time
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dlc_guards  # noqa: E402
import hashfs   # noqa: E402
import mapread  # noqa: E402

ECHANTILLONS_MAX = (64, 32 << 20)   # secteurs gardés pour analyse : nombre, octets au total
echantillons = []                   # [(nom, erreur, octets)] du dernier build : secteurs qu'on n'a pas su lire

CLASSES = ['motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'residential', 'service', 'track']
STEP = 20.0          # pas des points intermédiaires sur les courbes (m)
LINK_M = 30.0        # entrée de carrefour rattachée au map point le plus proche jusqu'à cette distance (m)
FIT_MAX = 3.0        # écart toléré entre nœuds du prefab placés et nœuds de la carte (m)


# ---------- définitions (.sii) ----------

def units(text, cls):
    """{nom d'unité: corps} pour les unités « cls : nom { … } » d'un .sii en clair.

    L'unité finit à SON accolade fermante, trouvée en comptant les accolades. Chercher « \\n} » à la
    place passait outre les fichiers dont les unités sont indentées (def/world/road_look.template.sii) :
    le corps courait jusqu'au bout du fichier et ramassait les voies des unités suivantes, d'où des
    routes à sens unique lues à double sens (chaussée de gauche empruntée) et des classes fausses."""
    out = {}
    for m in re.finditer(r'\b' + re.escape(cls) + r'\s*:\s*([\w.]+)\s*\{', text):
        prof, i, n = 1, m.end(), len(text)
        while i < n and prof:
            c = text[i]
            if c == '"':                       # une chaîne peut contenir une accolade
                i = text.find('"', i + 1)
                if i < 0:
                    i = n
            elif c == '{':
                prof += 1
            elif c == '}':
                prof -= 1
            i += 1
        out[m.group(1)] = text[m.end():i - 1 if not prof else n]
    return out


def sii_texts(fs, folder, prefix):
    """Textes des .sii/.sui d'un dossier dont le nom commence par prefix (toutes archives)."""
    _d, files = fs.listdir(folder)
    for f in files:
        if f.startswith(prefix) and f.endswith(('.sii', '.sui')):
            b = fs.read(folder + '/' + f)
            if b[:4] in (b'ScsC', b'BSII'):
                print(f'  ignoré (chiffré ou binaire) : {folder}/{f}')
                continue
            yield b.decode('utf-8', 'replace')


def field(body, key):
    m = re.search(r'^\s*' + re.escape(key) + r'\s*:\s*"?([^"\n]*)"?', body, re.M)
    return m.group(1).strip() if m else None


def road_classes(fs):
    """jeton de road_look → (classe, sens unique) ; None pour les routes sans véhicules (rail, tram, piétons)."""
    out = {}
    for t in sii_texts(fs, 'def/world', 'road_look'):
        for name, body in units(t, 'road_look').items():
            tok = name.split('.', 1)[1] if name.startswith('road.') else name
            left = re.findall(r'lanes_left\[\]\s*:\s*(\S+)', body)
            right = re.findall(r'lanes_right\[\]\s*:\s*(\S+)', body)
            lanes = left + right
            if not lanes:                       # voies non listées (modèle de route) : route ordinaire
                out[tok] = (3, 0)
                continue
            if all(('rail' in x or 'no_vehicles' in x) for x in lanes):
                out[tok] = None
                continue
            kind = ' '.join(lanes)
            cl = 0 if 'motorway' in kind else 1 if 'expressway' in kind else 5 if 'high_density' in kind else \
                6 if ('slow' in kind or 'narrow' in kind) else 3
            car = lambda L: any('rail' not in x and 'no_vehicles' not in x for x in L)
            # sens : 1 = de start vers end (voies de droite seules), -1 = de end vers start (voies de gauche seules)
            out[tok] = (cl, 0 if car(left) and car(right) else 1 if car(right) else -1)
    return out


def prefab_descs(fs):
    out = {}
    for t in sii_texts(fs, 'def/world', 'prefab'):
        for name, body in units(t, 'prefab_model').items():
            d = field(body, 'prefab_desc')
            if d:
                out[name.split('.', 1)[1]] = d
    return out


def company_names(fs):
    """jeton -> nom affiché (company_permanent dans def/company/<jeton>.sui)."""
    out = {}
    _d, files = fs.listdir('def/company')
    for f in files:
        if f.endswith('.sui'):
            t = fs.read('def/company/' + f).decode('utf-8', 'replace')
            for name, body in units(t, 'company_permanent').items():
                out[name.rsplit('.', 1)[1]] = field(body, 'name') or name
    return out


def city_names(fs):
    out = {}
    for t in sii_texts(fs, 'def', 'city'):
        for name, body in units(t, 'city_data').items():
            out[name.split('.', 1)[1]] = field(body, 'city_name') or name
    _d, files = fs.listdir('def/city')
    for f in files:
        if f.endswith('.sui'):
            t = fs.read('def/city/' + f).decode('utf-8', 'replace')
            for name, body in units(t, 'city_data').items():
                out[name.split('.', 1)[1]] = field(body, 'city_name') or name
    return out


# ---------- prefabs (.ppd) ----------

def read_ppd(b):
    """nœuds [(x, z, dx, dz)], map points [(x, z, voisins, nœud de contrôle|-1, route?)] et points d'apparition [(genre, x, z)] d'un .ppd."""
    ver = struct.unpack_from('<i', b, 0)[0]
    if ver < 0x15:
        return None
    nn = struct.unpack_from('<i', b, 4)[0]
    nmp = struct.unpack_from('<i', b, 0x20)[0]
    o = 0x2C + (4 if ver > 0x15 else 0)      # table des positions (v25 : nœuds en 0x30, map points en 0x50)
    node_off = struct.unpack_from('<i', b, o)[0]
    mp_off = struct.unpack_from('<i', b, o + 0x20)[0]
    nodes = []
    for i in range(nn):
        p = node_off + i * 0x68
        x, _y, z, dx, _dy, dz = struct.unpack_from('<6f', b, p + 0x10)
        nodes.append((x, z, dx, dz))
    ctl = {1: 0, 2: 1, 4: 2, 8: 3, 16: 4, 32: 5}
    mps = []
    for i in range(nmp):
        p = mp_off + i * 0x30
        lanes = b[p + 1] & 0x0F
        cn = ctl.get(struct.unpack_from('<b', b, p + 4)[0], -1)
        x, _y, z = struct.unpack_from('<3f', b, p + 8)
        nc = struct.unpack_from('<i', b, p + 0x14 + 4 * 6)[0]
        nb = list(struct.unpack_from(f'<{min(nc, 6)}i', b, p + 0x14)) if nc > 0 else []
        mps.append((x, z, nb, cn, lanes != 13))
    sp_n = struct.unpack_from('<i', b, 0x14)[0]
    sp_off = struct.unpack_from('<i', b, o + 0x10)[0]
    size = 0x24 if ver >= 24 else 0x20
    spawns = []
    for i in range(max(0, min(sp_n, 512))):
        p = sp_off + i * size
        x, _y, z = struct.unpack_from('<3f', b, p)
        spawns.append((struct.unpack_from('<I', b, p + 0x1C)[0], x, z))
    return nodes, mps, spawns


RING_MAX = 2.0       # rapport entre le plus grand et le plus petit rayon d'un rond-point (à deux voies : 1,8 ; boucle de station ou d'échangeur : 3 et plus)
RING_STEP = math.pi / 6


def read_ring(b):
    """rond-point d'un .ppd, d'après ses courbes de circulation (seules à porter le sens), None s'il n'y en a pas :
    [(x, z, nœud dont la sortie part d'ici|-1)] dans le sens de circulation, {nœud: (rang d'arrivée sur l'anneau, points d'approche)}
    et {nœud: points de la sortie}."""
    ver, nn, nc = struct.unpack_from('<3i', b, 0)
    if ver < 0x15 or nc <= 0:
        return None
    o = 0x2C + (4 if ver > 0x15 else 0)
    node_off, cur_off, end = struct.unpack_from('<3i', b, o)
    if end - cur_off != nc * 132:            # autre format de courbe : le dessin de la carte suffira
        return None
    beg, fin, nxt, prv = [], [], [], [[] for _ in range(nc)]
    for i in range(nc):
        p = cur_off + i * 132
        x, _y, z, u, _v, w = struct.unpack_from('<6f', b, p + 0x10)
        beg.append((x, z))
        fin.append((u, w))
        nxt.append([k for k in struct.unpack_from('<4i', b, p + 0x4C) if 0 <= k < nc])
        for k in nxt[i]:
            prv[k].append(i)

    def reach(starts, links, stop=()):
        """{courbe atteinte: courbe d'où l'on vient}, sans aller au-delà de « stop »."""
        came, todo = dict.fromkeys(starts), list(starts)
        for v in todo:
            if v not in stop:
                for k in links[v]:
                    if k not in came:
                        came[k] = v
                        todo.append(k)
        return came
    ring = {i for i in range(nc) if i in reach(nxt[i], nxt)}      # courbes d'où l'on revient à soi-même
    if len(ring) < 3:
        return None
    cx = sum(beg[i][0] for i in ring) / len(ring)
    cz = sum(beg[i][1] for i in ring) / len(ring)
    rays = [math.dist(beg[i], (cx, cz)) for i in ring]
    if max(rays) > RING_MAX * min(rays):
        return None
    way = 1 if sum((beg[i][0] - cx) * (fin[i][1] - cz) - (beg[i][1] - cz) * (fin[i][0] - cx) for i in ring) > 0 else -1
    r, turn = sum(rays) / len(rays), 2 * math.pi

    def angle(p):                            # croissant dans le sens de circulation
        return way * math.atan2(p[1] - cz, p[0] - cx) % turn
    axes, gaps, legs_in, legs_out = [], {}, {}, {}
    for i in range(nn):
        p = node_off + i * 0x68
        axis = angle(struct.unpack_from('<3f', b, p + 0x10)[::2])
        axes.append((axis, i))
        for at, links, ends, legs in ((0x28, nxt, beg, legs_in), (0x48, prv, fin, legs_out)):
            lanes = [k for k in struct.unpack_from('<8i', b, p + at) if 0 <= k < nc]
            if not lanes:
                continue
            came = reach(lanes, links, ring)
            hits = [k for k in came if k in ring]
            if not hits:                     # branche qui ne touche pas l'anneau
                return None
            # plusieurs voies : la plus proche de la branche, pour que l'entrée précède toujours la sortie suivante
            gap = (lambda k: (angle(ends[k]) - axis) % turn) if legs is legs_in else (lambda k: (axis - angle(ends[k])) % turn)
            k = min(hits, key=gap)
            gaps[i, legs is legs_out] = gap(k)
            leg, k = [], came[k]
            while k is not None:
                leg.append(ends[k])
                k = came[k]
            legs[i] = leg[:-1]               # de l'anneau vers la branche, sans le bord de la branche
    if not legs_in or not legs_out:
        return None
    axes.sort()
    marks = []                               # (angle, nœud, sortie ?), dans l'ordre : entrée d'une branche, sortie de la suivante
    for q, (axis, i) in enumerate(axes):
        after, j = axes[(q + 1) % len(axes)]
        room = (after - axis) % turn or turn
        a, z = gaps.get((i, False)), gaps.get((j, True))
        if a is not None and z is not None and a > room - z - 0.08:   # même point pour les deux (à l'arrondi près) : l'entrée d'abord
            mid = min(max((a + room - z) / 2, 0.04), room - 0.04)
            a, z = mid - 0.04, room - mid - 0.04
        if a is not None:
            marks.append(((axis + a) % turn, i, False))
        if z is not None:
            marks.append(((after - z) % turn, j, True))
    marks.sort()
    pts, rank = [], {}
    for q, (a, i, out) in enumerate(marks):
        if not out:
            rank[i] = len(pts)
        n = max(1, math.ceil(((marks[(q + 1) % len(marks)][0] - a) % turn) / RING_STEP))
        for k in range(n):
            t = way * (a + ((marks[(q + 1) % len(marks)][0] - a) % turn) * k / n)
            pts.append((cx + r * math.cos(t), cz + r * math.sin(t), i if out and not k else -1))
    return pts, {i: (rank[i], leg[::-1]) for i, leg in legs_in.items()}, legs_out


def fit(src, dst):
    """Transformation rigide 2D (rotation + translation) qui amène src sur dst (moindres carrés)."""
    n = len(src)
    sx = sum(p[0] for p in src) / n
    sz = sum(p[1] for p in src) / n
    dx = sum(p[0] for p in dst) / n
    dz = sum(p[1] for p in dst) / n
    a = b = 0.0
    for (x, z), (u, v) in zip(src, dst):
        x, z, u, v = x - sx, z - sz, u - dx, v - dz
        a += x * u + z * v
        b += x * v - z * u
    th = math.atan2(b, a)
    c, s = math.cos(th), math.sin(th)

    def f(x, z):
        x, z = x - sx, z - sz
        return (dx + c * x - s * z, dz + s * x + c * z)
    return f, th


# ---------- courbes ----------

def fwd(q):
    """avant d'un nœud : q·(0, 0, -1), projeté sur x, z."""
    w, x, y, z = q
    return (-2 * (x * z + w * y), -(1 - 2 * (x * x + y * y)))


def hermite(a, b, ta, tb):
    """points de la courbe de a à b (tangentes unitaires ta, tb), pas d'environ STEP."""
    L = math.dist(a, b)
    n = max(1, int(L / STEP))
    pts = []
    for i in range(1, n):
        t = i / n
        h00, h10 = 2 * t ** 3 - 3 * t ** 2 + 1, t ** 3 - 2 * t ** 2 + t
        h01, h11 = -2 * t ** 3 + 3 * t ** 2, t ** 3 - t ** 2
        pts.append((h00 * a[0] + h10 * L * ta[0] + h01 * b[0] + h11 * L * tb[0],
                    h00 * a[1] + h10 * L * ta[1] + h01 * b[1] + h11 * L * tb[1]))
    return pts


# ---------- construction ----------

def game_archives(game):
    names = ['base.scs', 'base_share.scs', 'base_map.scs', 'base_vehicle.scs', 'def.scs', 'core.scs']
    paths = [os.path.join(game, n) for n in names if os.path.exists(os.path.join(game, n))]
    paths += sorted(glob.glob(os.path.join(game, 'dlc_*.scs')))
    return paths


# points d'apparition des prefabs (types de SCS, cf. ts-map TsSpawnPointType) -> genre de lieu (zcPin)
SPAWN_KINDS = {3: 'gas', 4: 'repair', 5: 'truckstop', 6: 'weigh', 7: 'dealer', 8: 'hotel', 10: 'parking', 15: 'garage', 16: 'recruit', 17: 'viewpoint'}
# 10 = « Parking » de ts-map : l'aire où l'on dort (lit sur la carte du jeu) ; écarté dans les prefabs d'entreprise (points de chargement, remorques, dépôt)
COMPANY_SPAWNS = {1, 2, 13, 19, 20, 21, 23, 24, 25}
ROAD_LABEL = re.compile(r'[a-z]{1,3}_[a-z0-9]{1,8}')  # étiquette de route de la carte du jeu (overlay de type 0) : fr_a31, fr_e21, de_a3…
OVERLAY_KINDS = {'toll_ico': 'toll', 'border_ico': 'border', 'weigh_ico': 'weigh'}  # icônes de la carte du jeu gardées


RADAR_SKIP = re.compile(r'sign|warning|end\b|announce|fake|weather', re.I)


def radar_models(fs):
    """jetons des modèles de radar (def/world/model*.sii, sign*.sii) : {octets du jeton: nom}, sans les panneaux d'annonce."""
    want = {}
    _d, df = fs.listdir('def/world')
    for f in df:
        if not f.endswith('.sii') or not f.startswith(('sign', 'model')):
            continue
        t = fs.read('def/world/' + f).decode('utf-8', 'replace')
        for m in re.finditer(r'\w+\s*:\s*(?:sign|model)\.(\w+)\s*\{([^}]*)\}', t):
            body = m.group(2)
            if not re.search(r'speed_?cam|speed camera', body, re.I):
                continue
            nm = re.search(r'(?:sign_name|name)\s*:\s*"([^"]*)"', body)
            label = nm.group(1) if nm else m.group(1)
            # Panneau de limitation dont le dessin comporte un radar (vu le 18/12/2026 : « 3lane speedlimit 100 no
            # overtaking trucks 60 speed camera », traffic_rule.limit_100_60) : il impose une règle de circulation,
            # il ne flashe pas. Les vrais radars n'ont pas de traffic_rule, ou alors ils se déclarent speedcamera.
            if 'traffic_rule:' in body and 'category: "speedcamera"' not in body:
                continue
            if RADAR_SKIP.search(label + ' ' + re.sub(r'.*/', '', re.search(r'model_desc\s*:\s*"([^"]*)"', body).group(1) if 'model_desc' in body else '')):
                continue
            v = jeton(m.group(1))
            if v is None:          # nom hors alphabet des jetons (vu dans des mods) : pas repérable ainsi
                continue
            want[struct.pack('<Q', v)] = label
    return want


def jeton(nom):
    """Jeton SCS d'un nom d'unité, ou None s'il n'en est pas un (12 caractères au plus, alphabet de mapread)."""
    if len(nom) > 12:
        return None
    v = 0
    for c in reversed(nom):
        i = mapread._LETTERS.find(c)
        if i < 0:
            return None
        v = v * 38 + i
    return v


def radars(fs, region, want):
    """positions des radars, avec le modèle qui les a fait repérer : (x, z, modèle). Jeton du modèle cherché dans les
    secteurs (.base et .aux), objet modèle (5) ou bord de route (36) dont le jeton est à +0x39 du début ;
    position = (x, z) de l'en-tête. Sans lecteur .aux complet (format non documenté).
    Le modèle est gardé avec le lieu : c'est ce qui permet de voir d'où viennent des radars annoncés à tort."""
    out = []
    _d, files = fs.listdir('map/' + region)
    for f in files:
        if not f.endswith(('.aux', '.base')):
            continue
        try:
            b = fs.read(f'map/{region}/{f}')
        except (ValueError, OSError):   # secteur de mod illisible
            continue
        # on cherche les en-têtes de type (un find par type) puis on lit le jeton à +0x39 : 20 fois plus rapide qu'un find par jeton (91 jetons)
        for ty in (mapread.T_MODEL, mapread.T_ROADSIDE):
            pat = struct.pack('<I', ty)
            s0 = b.find(pat)
            while s0 >= 0:
                mod = want.get(b[s0 + 0x39:s0 + 0x41])
                if mod is not None:
                    x, z = struct.unpack_from('<f', b, s0 + 0x0C)[0], struct.unpack_from('<f', b, s0 + 0x14)[0]
                    if math.isfinite(x) and math.isfinite(z) and abs(x) < 1e6 and abs(z) < 1e6:
                        out.append((x, z, mod))
                s0 = b.find(pat, s0 + 1)
    return out


def garder_echantillon(nom, octets, err):
    """garde un secteur qu'on n'a pas su lire, pour que le joueur puisse l'envoyer : c'est le seul moyen d'écrire
    la lecture des versions qu'on ne connaît pas encore. Plafonné pour que le fichier reste envoyable."""
    n, total = ECHANTILLONS_MAX
    if len(echantillons) >= n or sum(len(e[2]) for e in echantillons) + len(octets) > total:
        return
    echantillons.append((nom, str(err), octets))


def ecrire_echantillons(dst, region, jeu=''):
    """écrit (toujours, même vide) le zip des secteurs illisibles à côté de la carte : un manifeste et les secteurs bruts.
    Fichier remplacé à chaque construction, donc jamais de restes d'un ancien jeu de mods."""
    m = [f'secteurs illisibles : {len(echantillons)}', f'jeu : {jeu or region}', f'carte : {region}',
         f'construit : {time.strftime("%d/%m/%Y %H:%M")}', '']
    m += [f'{nom} : {err}' for nom, err, _o in echantillons]
    tmp = dst + '.tmp'
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('manifeste.txt', '\n'.join(m) + '\n')
        for nom, _e, octets in echantillons:
            z.writestr(f'{region}/{nom}', octets)
    os.replace(tmp, dst)
    return dst


def progress(pct, label):
    """étape suivante pour la barre de progression du lanceur (ligne lue sur la sortie standard)."""
    print(f'#progress {pct} {label}', flush=True)


def build(game, mods=()):
    t0 = time.time()
    progress(1, 'Lecture des archives du jeu')
    fs = hashfs.FileSystem(game_archives(game), mods)
    _d, mbd = fs.listdir('map')
    region = [f[:-4] for f in mbd if f.endswith('.mbd')]
    region = 'usa' if 'usa' in region else 'europe'
    print(f'archives : {len(fs.archives)}, carte : {region} ({time.time() - t0:.1f} s)')
    progress(5, 'Définitions des routes et des villes')

    table = dlc_guards.ATS if region == 'usa' else dlc_guards.ETS2
    owned = {os.path.basename(p)[:-4] for p in glob.glob(os.path.join(game, 'dlc_*.scs'))}
    allowed = dlc_guards.allowed(table, owned)
    print(f'régions de carte possédées : {sorted(table[g] for g in allowed if g)}')

    looks, descs, cities = road_classes(fs), prefab_descs(fs), city_names(fs)
    print(f'définitions : {len(looks)} routes, {len(descs)} prefabs, {len(cities)} villes')
    progress(10, 'Secteurs de la carte')

    items, mnodes, bad, versions = [], {}, [], {}
    del echantillons[:]
    _d, files = fs.listdir('map/' + region)
    for f in files:
        if f.endswith('.base'):
            octets = fs.read(f'map/{region}/{f}')
            try:
                _v, it, nd = mapread.parse_sector(octets)
                versions[_v] = versions.get(_v, 0) + 1
            except (ValueError, struct.error, IndexError, KeyError) as e:
                if not mods:
                    raise
                bad.append(f'{f} ({e})')   # secteur d'un mod fait pour une autre version du jeu : laissé vide
                garder_echantillon(f, octets, e)
                continue
            items += [i for i in it if i.get('dlc', 0) in allowed]   # régions des DLC non possédés : écartées
            mnodes.update(nd)
    print(f'secteurs : {sum(f.endswith(".base") for f in files)}, objets {len(items)}, nœuds {len(mnodes)} '
          f'({time.time() - t0:.1f} s)')
    print('versions de secteurs : ' + ', '.join(f'{v} ({n})' for v, n in sorted(versions.items())))
    if bad:
        print(f'#mods_secteurs {len(bad)} illisibles : ' + ', '.join(bad[:5]))
    progress(30, 'Réseau routier et carrefours')

    V, vid = [], {}          # sommets du graphe

    def vertex(key, p):
        if key not in vid:
            vid[key] = len(V)
            V.append((round(p[0], 1), round(p[1], 1)))
        return vid[key]

    def node_v(uid):
        n = mnodes[uid]
        return vertex(uid, (n['x'], n['z']))

    E = []

    def chain(keys_pts, cl, flags):
        """relie une suite de sommets [(clé|None, point)] par des tronçons droits."""
        prev = None
        for k, p in keys_pts:
            v = vertex(k if k is not None else ('p', len(V)), p)
            if prev is not None and prev != v:
                ln = math.dist(V[prev], V[v])
                E.append((prev, v, round(ln, 1), -1, cl, flags))
            prev = v

    nroad = skipped = navoid = 0
    for it in items:
        if it['type'] != mapread.T_ROAD:   # « cachée » = absente de la carte du jeu, mais praticable
            continue
        lk = looks.get(it['look'], (3, 0))
        if lk is None:
            skipped += 1
            continue
        a, b = mnodes.get(it['start']), mnodes.get(it['end'])
        if not a or not b:
            continue
        pa, pb = (a['x'], a['z']), (b['x'], b['z'])
        mid = hermite(pa, pb, fwd(a['q']), fwd(b['q']))
        seq = [(it['start'], pa)] + [(None, p) for p in mid] + [(it['end'], pb)]
        chain(seq[::-1] if lk[1] < 0 else seq, lk[0], (1 if lk[1] else 0) | (16 if it.get('avoid') else 0))
        nroad += 1
        navoid += bool(it.get('avoid'))

    ppd_cache, nprefab, badfit, nclique, nfixed, nring = {}, 0, 0, 0, 0, 0
    prefab_pois = []
    for it in items:
        if it['type'] != mapread.T_PREFAB:   # « caché » = absent de la carte du jeu, mais praticable
            continue
        nodes = [u for u in it['nodes'] if u in mnodes]
        d = descs.get(it['model'])
        if d and d not in ppd_cache:
            try:
                b = fs.read(d)
                pp = read_ppd(b)
                ppd_cache[d] = pp and pp + (read_ring(b),)
            except (FileNotFoundError, struct.error, ValueError):
                ppd_cache[d] = None
        pp = ppd_cache.get(d)
        if not pp or len(pp[0]) != len(it['nodes']) or len(nodes) != len(it['nodes']) \
                or not any(m[4] for m in pp[1]):
            # pas de dessin exploitable : entrées reliées deux à deux en ligne droite
            for i in range(len(nodes)):
                for j in range(i + 1, len(nodes)):
                    a, b = node_v(nodes[i]), node_v(nodes[j])
                    E.append((a, b, round(math.dist(V[a], V[b]), 1), -1, 4, 0))
            nclique += 1
            continue
        pn, mps, spawns, ring = pp
        n = len(pn)
        src = [(pn[(i + it['origin']) % n][0], pn[(i + it['origin']) % n][1]) for i in range(n)]
        dst = [(mnodes[u]['x'], mnodes[u]['z']) for u in nodes]
        if n == 1:   # un seul nœud : orientation d'après sa direction
            pdx, pdz = pn[it['origin']][2], pn[it['origin']][3]
            mdx, mdz = fwd(mnodes[nodes[0]]['q'])
            th = math.atan2(mdz, mdx) - math.atan2(pdz, pdx)
            c, s = math.cos(th), math.sin(th)
            sx, sz = src[0]
            tf = (lambda c, s, sx, sz, d0: lambda x, z: (d0[0] + c * (x - sx) - s * (z - sz),
                                                        d0[1] + s * (x - sx) + c * (z - sz)))(c, s, sx, sz, dst[0])
        else:
            tf, _th = fit(src, dst)
            if max(math.dist(tf(*p), q) for p, q in zip(src, dst)) > FIT_MAX:
                badfit += 1
                continue
        company_prefab = any(st in COMPANY_SPAWNS for st, _x, _z in spawns)
        for st, x, z in spawns:  # lieux du prefab (station, atelier, concessionnaire…), placés comme ses routes
            if st in SPAWN_KINDS and not (st == 10 and company_prefab):  # places de parking des entreprises : pas des aires de repos
                prefab_pois.append((SPAWN_KINDS[st],) + tuple(tf(x, z)))
        if ring:                                      # rond-point : anneau à sens unique, chaque branche y entre et en sort
            pts, legs_in, legs_out = ring
            rv = [vertex(('r', it['uid'], j), tf(x, z)) for j, (x, z, _i) in enumerate(pts)]

            def path(vs, flags):
                for a, b in zip(vs, vs[1:]):
                    E.append((a, b, round(math.dist(V[a], V[b]), 1), -1, 4, flags))

            def leg(i, way, ps):
                return [vertex(('r', it['uid'], way, i, q), tf(*p)) for q, p in enumerate(ps)]
            path(rv + rv[:1], 1 | 2)
            for i, (j, ps) in legs_in.items():
                path([node_v(nodes[(i - it['origin']) % n])] + leg(i, 'in', ps) + [rv[j]], 1 | 32)
            for j, (_x, _z, i) in enumerate(pts):
                if i >= 0:
                    path([rv[j]] + leg(i, 'out', legs_out[i]) + [node_v(nodes[(i - it['origin']) % n])], 1 | 32)
            nring += 1
            nprefab += 1
            continue
        # map points : sommets ; un point de contrôle rejoint le nœud de carte correspondant
        e0 = len(E)
        idx = {}
        for j, (x, z, _nb, cn, road) in enumerate(mps):
            if not road:
                continue
            if 0 <= cn < n:                           # point de contrôle = nœud cn du carrefour
                idx[j] = node_v(nodes[(cn - it['origin']) % n])
            else:
                idx[j] = vertex(('m', it['uid'], j), tf(x, z))
        seen = set()
        for j, (_x, _z, nb, _cn, road) in enumerate(mps):
            if j not in idx:
                continue
            for k in nb:
                if k in idx and (k, j) not in seen and idx[j] != idx[k]:
                    seen.add((j, k))
                    E.append((idx[j], idx[k], round(math.dist(V[idx[j]], V[idx[k]]), 1), -1, 4, 0))
        # contrôle : toutes les entrées du carrefour doivent se rejoindre par son dessin, sinon lien direct
        par = {}

        def root(x):
            while par.get(x, x) != x:
                x = par[x]
            return x
        for a, b, *_r in E[e0:]:
            par[root(a)] = root(b)
        ent = [node_v(u) for u in nodes]
        for a in ent[1:]:
            if root(a) != root(ent[0]):
                E.append((ent[0], a, round(math.dist(V[ent[0]], V[a]), 1), -1, 4, 0))
                par[root(a)] = root(ent[0])
                nfixed += 1
        nprefab += 1
    print(f'routes : {nroad} (sans véhicules : {skipped}, évitées par le GPS du jeu : {navoid}), carrefours : {nprefab} (ronds-points : {nring}, mal placés : {badfit}, reliés en direct : {nclique}, entrées raccordées : {nfixed}), '
          f'graphe : {len(V)} sommets, {len(E)} tronçons ({time.time() - t0:.1f} s)')
    progress(55, 'Ferries et morceaux isolés')

    # ferries : liaisons de def/ferry/connection entre ports possédés (tronçon drapeau 8)
    ports = {}
    for it in items:
        if it['type'] == mapread.T_FERRY:
            n = mnodes.get(it['node'])
            ports[it['name']] = (n['x'], n['z']) if n else (it['x'], it['z'])
    grid = {}
    for i, (x, z) in enumerate(V):
        grid.setdefault((int(x // 100), int(z // 100)), []).append(i)

    def nearest(p, r=500.0):
        best, bd = None, r
        for cx in range(int(p[0] // 100) - 5, int(p[0] // 100) + 6):
            for cz in range(int(p[1] // 100) - 5, int(p[1] // 100) + 6):
                for i in grid.get((cx, cz), ()):
                    d = math.dist(V[i], p)
                    if d < bd:
                        best, bd = i, d
        return best
    nferry = 0
    _d, files = fs.listdir('def/ferry/connection')
    for f in files:
        parts = f.split('.')
        if any(x.startswith('dlc_') and x not in owned for x in parts[1:-1]):
            continue
        for name, body in units(fs.read('def/ferry/connection/' + f).decode('utf-8', 'replace'),
                                'ferry_connection').items():
            _c, pa, pb = name.split('.')[:3]
            if pa not in ports or pb not in ports:
                continue
            va, vb = nearest(ports[pa]), nearest(ports[pb])
            if va is None or vb is None:
                continue
            minutes = float(field(body, 'time') or 60)
            # coût en mètres équivalents : durée de traversée à 60 km/h (échelle du monde du jeu)
            E.append((va, vb, round(max(math.dist(V[va], V[vb]), minutes * 1000 / 19), 1), -1, 7, 8))
            nferry += 1

    # îlots de décor (routes cachées sans issue) : écartés pour que la projection ne s'y accroche pas
    vis = set()
    for it in items:
        if it['type'] == mapread.T_ROAD and not it.get('hidden'):
            for u in (it['start'], it['end']):
                if u in vid:
                    vis.add(vid[u])
    par = list(range(len(V)))

    def root(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for a_, b_, *_r in E:
        par[root(a_)] = root(b_)
    size = {}
    for i in range(len(V)):
        size[root(i)] = size.get(root(i), 0) + 1
    biggest = max(size.values(), default=0)
    # gardés : morceaux qui touchent une route visible et pèsent au moins 1 % du plus grand
    # (les miettes de quelques sommets, souvent l'intérieur d'un dépôt, piégeaient la projection)
    keep_roots = {root(v) for v in vis if size[root(v)] >= biggest / 100}
    keep = [root(i) in keep_roots for i in range(len(V))]
    newid, V2 = {}, []
    for i, p in enumerate(V):
        if keep[i]:
            newid[i] = len(V2)
            V2.append(p)
    E2 = [(newid[a_], newid[b_]) + tuple(r) for a_, b_, *r in E if keep[a_]]
    print(f'ferries : {nferry} ; graphe gardé : {len(V2)} sommets sur {len(V)}, {len(E2)} tronçons')
    progress(65, 'Villes, entreprises et lieux')

    # villes et entreprises : l'arrivée vise une entrée du dépôt (prefab de l'entreprise) reliée au réseau
    city_pos = {}
    places = []
    for it in items:
        if it['type'] == mapread.T_CITY and not it.get('hidden'):
            nm = cities.get(it['name'], it['name'])
            cx, cz = it['x'] + it['w'] / 2, it['z'] + it['h'] / 2
            city_pos[it['name']] = (nm, round(cx), round(cz))
            places.append([nm, 'city', round(cx), round(cz)])
    byuid = {it['uid']: it for it in items if it['type'] == mapread.T_PREFAB}
    grid2 = {}  # sommets gardés par case de 300 m : dépôt sans entrée reliée -> sommet le plus proche à 300 m au plus
    for v, (x, z) in enumerate(V2):
        grid2.setdefault((int(x // 300), int(z // 300)), []).append(v)
    companies, bus_stops, lost = {}, [], 0
    for it in items:
        if it['type'] not in (mapread.T_COMPANY, mapread.T_BUSSTOP):
            continue
        n = mnodes.get(it['node'])
        x, z = (n['x'], n['z']) if n else (it['x'], it['z'])
        near = min(city_pos.items(), key=lambda kv: (kv[1][1] - x) ** 2 + (kv[1][2] - z) ** 2)[0] if city_pos else ''
        pf = byuid.get(it['prefab'])
        ent = [newid[vid[u]] for u in (pf['nodes'] if pf else []) if u in vid and vid[u] in newid]
        if ent:
            g = min(ent, key=lambda v: math.dist(V2[v], (x, z)))
        else:   # dépôt sans entrée reliée : point du réseau le plus proche
            cand = [v for dx in (-1, 0, 1) for dz in (-1, 0, 1) for v in grid2.get((int(x // 300) + dx, int(z // 300) + dz), ())]
            g = min(cand, key=lambda v: (V2[v][0] - x) ** 2 + (V2[v][1] - z) ** 2) if cand else None
            if g is None or math.dist(V2[g], (x, z)) > 300:
                lost += 1
                continue
        if it['type'] == mapread.T_BUSSTOP:   # arrêt de ligne d'autocar : [ville, x, z, sommet x, sommet z]
            bus_stops.append([it['city'], round(x, 1), round(z, 1), V2[g][0], V2[g][1]])
            continue
        companies.setdefault(it['name'], []).append([round(x, 1), round(z, 1), near, V2[g][0], V2[g][1]])
    # lieux de la carte du jeu (genres de zcPin) ; un parking = plusieurs déclencheurs : un seul par case de 200 m
    seen = set()
    for it in items:
        t, kind = it['type'], None
        if t == mapread.T_FUELPUMP:
            kind = 'gas'
        # T_SERVICE écarté : ~840 objets de natures mêlées (pas seulement des ateliers), icône non fiable
        elif t == mapread.T_GARAGE:
            kind = 'garage'
        elif t == mapread.T_MAPOVERLAY:
            kind = 'landmark' if it.get('overlay_type') == 4 else OVERLAY_KINDS.get(it.get('name'))
            if kind is None and it.get('overlay_type') == 0 and ROAD_LABEL.fullmatch(it.get('name') or '') and not it['name'].endswith('_ico'):
                kind = 'road'
        elif t == mapread.T_TRIGGER and 'hud_parking' in it.get('actions', ()):
            kind = 'parking'
        if kind is None:
            continue
        road = it['name'] if kind == 'road' else ''
        cell = (kind, road, round(it['x'] / 200), round(it['z'] / 200))
        if cell in seen:
            continue
        seen.add(cell)
        places.append([road, kind, round(it['x']), round(it['z'])])
    for kind, x, z in prefab_pois:
        cell = (kind, '', round(x / 200), round(z / 200))
        if cell not in seen:
            seen.add(cell)
            places.append(['', kind, round(x), round(z)])
    progress(75, 'Radars')
    # radars : seulement près du réseau gardé (écarte les régions de DLC non possédées), un par 50 m
    grid = {}
    for v, (x, z) in enumerate(V2):
        grid.setdefault((int(x // 150), int(z // 150)), []).append(v)
    nr = collections.Counter()
    for x, z, mod in radars(fs, region, radar_models(fs)):
        cx, cz = int(x // 150), int(z // 150)
        near = any(math.dist(V2[v], (x, z)) < 150 for dx in (-1, 0, 1) for dz in (-1, 0, 1) for v in grid.get((cx + dx, cz + dz), ()))
        cell = ('radar', round(x / 50), round(z / 50))
        if near and cell not in seen:
            seen.add(cell)
            places.append([mod, 'radar', round(x), round(z)])
            nr[mod] += 1
    # détail par modèle : un modèle qui en pose beaucoup et que le joueur ne voit jamais flasher est un décor à écarter
    print(f'radars : {sum(nr.values())} (' + ', '.join(f'{m} {n}' for m, n in nr.most_common()) + ')')
    print(f'villes : {len(city_pos)}, entreprises : {sum(len(v) for v in companies.values())}, arrêts de bus : {len(bus_stops)} (sans accès : {lost})')
    progress(90, 'Écriture de la carte')
    build.debug = dict(vid=vid, V=V2, E=E2, newid=newid, mnodes=mnodes, items=items)
    return dict(format='zcoach-gps', version=2, map=region, classes=CLASSES + ['ferry'],
                nodes=[c for p in V2 for c in p], names=[], edges=[c for e in E2 for c in e],
                places=places, cities=city_pos, companies=companies, bus_stops=bus_stops,
                company_names=company_names(fs))


def main():
    game = sys.argv[1]
    dst = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gps_map.json')
    mods = []
    if len(sys.argv) > 3:
        with open(sys.argv[3], encoding='utf-8') as f:
            mods = json.load(f)
    data = build(game, mods)
    try:
        ecrire_echantillons(os.path.splitext(dst)[0] + '_secteurs.zip', data['map'])
    except OSError as e:          # pas de place ou dossier en lecture seule : la carte compte plus que l'échantillon
        print(f'secteurs illisibles non gardés : {e}')
    with open(dst, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
    print(f'écrit : {dst} ({os.path.getsize(dst) / 1e6:.1f} Mo)')
    progress(100, 'Carte prête')


if __name__ == '__main__':
    main()
