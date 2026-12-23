"""Lecture des secteurs de carte SCS (.base, ETS2/ATS), format 900 et plus.

Les tailles de bloc suivent ts-map (https://github.com/dariowouters/ts-map,
licence MIT, (c) dariowouters) ; seules les branches de version >= 900 sont
gardées. Les fichiers du jeu sont lus chez le joueur, jamais redistribués.

shortcut: seules les versions >= 900 sont gérées ; migrer si SCS change le
format (le contrôle de fin de fichier de parse_sector le signale tout de suite).
"""
import struct

_U8, _I32, _U32, _U64, _F32 = (struct.Struct(f).unpack_from for f in ('<B', '<i', '<I', '<Q', '<f'))
_LETTERS = '\0' + '0123456789abcdefghijklmnopqrstuvwxyz_'
VEG_SPHERE = 0x14

T_TERRAIN, T_BUILDING, T_ROAD, T_PREFAB, T_MODEL, T_COMPANY, T_SERVICE, T_CUTPLANE = 1, 2, 3, 4, 5, 6, 7, 8
T_CITY, T_MAPOVERLAY, T_FERRY, T_GARAGE, T_TRIGGER, T_FUELPUMP, T_ROADSIDE = 12, 18, 19, 22, 34, 35, 36
T_BUSSTOP, T_TRAFFICRULE, T_BEZIER, T_TRAJECTORY, T_MAPAREA, T_CURVE, T_CUTSCENE, T_VISAREA = 37, 38, 39, 41, 42, 44, 46, 48


def token(v):
    """Jeton SCS (base 38, premier caractère = poids faible) vers texte."""
    s = []
    while v:
        v, r = divmod(v, 38)
        s.append(_LETTERS[r])
    return ''.join(s).rstrip('\0')


def i32(b, o): return _I32(b, o)[0]
def u8(b, o): return b[o]
def u64(b, o): return _U64(b, o)[0]


def _quad(b, o):
    s = o
    mat = struct.unpack_from('<H', b, o)[0]
    o += 2 + 0x0A * mat
    col = struct.unpack_from('<H', b, o)[0]
    o += 2 + 4 * col + 4
    o += 4 + 4 * i32(b, o)
    o += 4 + 0x10 * i32(b, o)
    o += 4 + 0x10 * i32(b, o)
    return o - s


def _counted(b, o, size):
    """Saute un tableau précédé de son nombre (int32)."""
    return o + 4 + size * i32(b, o)


def _item(b, s, v, it):
    """Lit l'objet qui commence en s ; renvoie la fin du bloc, remplit it."""
    t = it['type']
    f = s + 0x34                      # début des drapeaux
    if t == T_TERRAIN:
        o = _counted(b, f + 0x05 + (0xEE if v >= 903 else 0xEA), VEG_SPHERE)
        o += _quad(b, o)
        o += _quad(b, o)
        return o + 0x20
    if t == T_BUILDING:
        return _counted(b, f + 0x05 + 0x2C, 4)
    if t == T_ROAD:
        it['hidden'] = bool(b[f + 3] & 0x02)
        it['secret'] = bool(b[f + 2] & 0x01)
        it['dlc'] = b[f + 6]
        it['avoid'] = bool(b[f + 8] & 0x10)   # « GPS avoid » : le GPS du jeu n'y passe pas
        it['look'] = token(u64(b, f + 9))
        o = f + 9 + 8 + 0xB4
        it['start'], it['end'] = u64(b, o), u64(b, o + 8)
        return o + 0x10 + 0x04
    if t == T_PREFAB:
        it['hidden'] = bool(b[f + 2] & 0x02)
        it['secret'] = bool(b[f] & 0x20)
        it['dlc'] = b[f + 1]
        it['model'] = token(u64(b, f + 5))
        it['variant'] = token(u64(b, f + 5 + 8))
        o = _counted(b, f + 5 + 0x10, 8)
        n = i32(b, o)
        o += 4
        it['nodes'] = list(struct.unpack_from(f'<{n}Q', b, o))
        o += 8 * n
        o = _counted(b, o, 8) + 8
        it['origin'] = b[o]
        o += 0x02 + n * 0x0C
        return o + (0x08 if v >= 855 else 0)
    if t == T_MODEL:
        it['model'] = token(u64(b, f + 5))
        return _counted(b, f + 0x05 + 0x18, 8) + 0x24
    if t == T_COMPANY:
        it['dlc'] = b[f + 1]
        it['prefab'] = u64(b, f + 5 + 8)
        it['name'] = token(u64(b, f + 5 + 0x10))
        it['node'] = u64(b, f + 5 + 0x18)
        return _counted(b, f + 5 + 0x20, 0x0C)
    if t in (T_SERVICE, T_FUELPUMP):
        it['prefab'] = u64(b, f + 5)
        it['node'] = u64(b, f + 5 + 8)
        return _counted(b, f + 0x05 + 0x10, 8)
    if t == T_GARAGE:
        it['city'] = token(u64(b, f + 5))
        return _counted(b, f + 0x05 + 0x1C, 8)
    if t == T_CUTPLANE:
        return _counted(b, f + 0x05, 8)
    if t == T_CITY:
        it['hidden'] = bool(b[f] & 0x01)
        it['name'] = token(u64(b, f + 5))
        it['w'], it['h'] = _F32(b, f + 0x0D)[0], _F32(b, f + 0x11)[0]
        it['node'] = u64(b, f + 0x15)
        return f + 0x1D
    if t == T_MAPOVERLAY:
        it['overlay_type'] = b[f] & 0x0F
        it['name'] = token(u64(b, f + 5))
        it['node'] = u64(b, f + 0x0D)
        return f + 0x15
    if t == T_FERRY:
        it['train'] = b[f] != 0
        it['name'] = token(u64(b, f + 5))
        it['node'] = u64(b, f + 0x15)
        return f + 0x1D + 0x0C
    if t == T_BUSSTOP:
        # ordre vérifié le 23/12/2026 sur ETS2 (secteurs 907) : 90 nœuds connus sur 90 ; ville vide pour quelques arrêts
        it['city'] = token(u64(b, f + 5))
        it['prefab'] = u64(b, f + 5 + 8)
        it['node'] = u64(b, f + 5 + 0x10)
        return f + 0x05 + 0x08 + 0x08 + 0x08
    if t == T_TRIGGER:
        o = _counted(b, f + 0x05, 8)
        nodes = i32(b, o)
        o = _counted(b, o, 8)
        acts = i32(b, o)
        o += 4
        it['actions'] = []
        for _ in range(acts):
            it['actions'].append(token(u64(b, o)))
            o += 8
            ov = i32(b, o)
            o += 4
            if ov < 0:
                continue
            o += 4 * ov
            pc = i32(b, o)
            o += 4
            for _ in range(pc):
                o += 8 + i32(b, o)
            o = _counted(b, o, 8) + 8
        return o + (4 if nodes == 1 else 0)
    if t == T_ROADSIDE:
        o = f + 0x05 + 0x20
        o += 1 + b[o] * 0x18                       # panneaux (int8 signé en C#)
        tl = i32(b, o)
        if v < 906:                                # 900..905 : pas de bloc « panneaux remplacés » (ts-map TsRoadSideItem875)
            o += 4 + tl if tl else 0               # beaucoup de mods de carte (ProMods) sont encore dans cette forme
            o += 4
            return _remplacements(b, o)
        o += 8 + tl                                # longueur sur 8 octets
        if tl == 0:                                # sans modèle : bloc fini (vu en 907)
            return o
        bo = i32(b, o)
        o += 4
        for _ in range(bo):
            fl = b[o + 8]
            o += 9
            if fl & 0x01:
                o += 2
            if fl & 0x02:
                o += 8
        return _remplacements(b, o)
    if t == T_TRAFFICRULE:
        o = _counted(b, f + 0x05, 8)
        it['rule'] = [token(u64(b, o + 4 + 8 * i)) for i in range(min(4, i32(b, o)))]
        return _counted(b, o, 8) + 0x0C
    if t == T_BEZIER:
        o = _counted(b, f + 0x05 + 0xF1, VEG_SPHERE)
        return o + _quad(b, o)
    if t == T_TRAJECTORY:
        o = _counted(b, f + 0x05, 8) + 8
        o = _counted(b, o, 0x1C)
        o = _counted(b, o, 0x10)
        return _counted(b, o, 8)
    if t == T_MAPAREA:
        it['secret'] = bool(b[f] & 0x10)
        n = i32(b, f + 5)
        it['nodes'] = list(struct.unpack_from(f'<{n}Q', b, f + 9))
        o = f + 9 + 8 * n
        it['color'] = _U32(b, o)[0]
        return o + 4
    if t == T_CURVE:
        if v < 907:                                # forme ancienne : une seule hauteur, pas de sous-courbes (ts-map TsCurveItem896)
            return _counted(b, f + 0x05 + 0x6C, 4)
        mask = i32(b, f + 0x05 + 0x20 + 0x04)
        o = f + 0x05 + 0x24 + 0x04
        for _ in range(bin(mask & 0xFFFFFFFF).count('1')):
            o += 0x4C
            o = _counted(b, o, 4) + 0x14
        return o
    if t == T_CUTSCENE:
        o = _counted(b, f + 0x05, 8) + 8
        acts = i32(b, o)
        o += 4
        for _ in range(acts):
            o = _counted(b, o, 4)
            sc = i32(b, o)
            o += 4
            for _ in range(sc):
                o += 8 + i32(b, o)
            o = _counted(b, o, 8) + 8
        return o
    if t == T_VISAREA:
        return _counted(b, f + 0x05 + 0x10, 8)
    raise ValueError(f'type d\'objet inconnu {t} @ 0x{s:X}')


def _remplacements(b, o):
    """Textes et valeurs qui remplacent ceux du panneau (sign_override), même forme de 900 à 907."""
    so = i32(b, o)
    o += 4
    for _ in range(so):
        o += 0x0C
        ac = i32(b, o)
        o += 4
        for _ in range(ac):
            at = struct.unpack_from('<h', b, o)[0]
            o += 6
            if at == 5:
                o += 8 + i32(b, o)
            elif at == 6:
                o += 8
            elif at == 1:
                o += 1
            else:
                o += 4
    return o


def parse_sector(b):
    """Renvoie (version, objets, nœuds) ; lève ValueError si la lecture déborde."""
    v = i32(b, 0)
    if v < 900:
        raise ValueError(f'version de secteur {v} non gérée (>= 900)')
    n = _U32(b, 0x10)[0]
    o = 0x14
    items = []
    for _ in range(n):
        it = {'type': _U32(b, o)[0], 'uid': u64(b, o + 4),
              'x': _F32(b, o + 0x0C)[0], 'z': _F32(b, o + 0x14)[0]}
        o = _item(b, o, v, it)
        items.append(it)
    nn = i32(b, o)
    o += 4
    nodes = {}
    for _ in range(nn):                   # 0x38 par nœud (0x34 dans ts-map)
        uid = u64(b, o)
        x, y, z = struct.unpack_from('<iii', b, o + 8)
        qw, qx, qy, qz = struct.unpack_from('<4f', b, o + 0x14)
        back, fwd = u64(b, o + 0x24), u64(b, o + 0x2C)
        nodes[uid] = {'x': x / 256.0, 'y': y / 256.0, 'z': z / 256.0,
                      'q': (qw, qx, qy, qz), 'back': back, 'fwd': fwd,
                      'flags': _U32(b, o + 0x34)[0]}
        o += 0x38
    o = _counted(b, o, 8)                 # enfants des zones de visibilité
    if o != len(b):
        raise ValueError(f'lecture arrêtée à 0x{o:X} sur 0x{len(b):X} octets')
    return v, items, nodes
