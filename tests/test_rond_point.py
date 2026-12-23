"""Ronds-points : anneau lu dans les courbes de circulation d'un .ppd, puis « prends la n-ième sortie »."""
import math
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import build_map                                                      # noqa: E402
import gps                                                            # noqa: E402

OUEST_EST = [180, 90, 0, -90]                                         # branches 0 à 3, tous les 90°


def ppd(axes, way, entree=30, sortie=30, etire=1.0):
    """.ppd v25 réduit aux nœuds et aux courbes : à chaque branche, une voie entre et une autre sort.
    way : 1 = angles croissants (Royaume-Uni), -1 = décroissants (continent)."""
    def pt(deg, r):
        return r * math.cos(math.radians(deg)) * etire, r * math.sin(math.radians(deg))
    n, marks = len(axes), []
    for i, a in enumerate(axes):
        marks += [((a + way * entree) * way % 360, i, 0), ((a - way * sortie) * way % 360, i, 1)]
    marks.sort()
    m = len(marks)                                                    # courbes 0..m-1 : anneau ; puis entrées ; puis sorties
    curves = [[pt(way * marks[q][0], 15), pt(way * marks[(q + 1) % m][0], 15), [(q + 1) % m]] for q in range(m)]
    lanes = [[0, 0] for _ in axes]
    for q, (deg, i, out) in enumerate(marks):
        lanes[i][out] = len(curves)
        if out:
            curves[q - 1][2].append(len(curves))
            curves.append([pt(way * deg, 15), pt(axes[i] - way * 5, 40), []])
        else:
            curves.append([pt(axes[i] + way * 5, 40), pt(way * deg, 15), [q]])
    node_off = 0x80
    cur_off = node_off + n * 0x68
    b = bytearray(cur_off + len(curves) * 132)
    struct.pack_into('<3i', b, 0, 25, n, len(curves))
    struct.pack_into('<3i', b, 0x30, node_off, cur_off, len(b))
    for i, a in enumerate(axes):
        x, z = pt(a, 40)
        struct.pack_into('<3f', b, node_off + i * 0x68 + 0x10, x, 0, z)
        struct.pack_into('<16i', b, node_off + i * 0x68 + 0x28, lanes[i][0], *[-1] * 7, lanes[i][1], *[-1] * 7)
    for k, (p, q, nx) in enumerate(curves):
        struct.pack_into('<6f', b, cur_off + k * 132 + 0x10, p[0], 0, p[1], q[0], 0, q[1])
        struct.pack_into('<4i', b, cur_off + k * 132 + 0x4C, *(nx + [-1] * 4)[:4])
    return bytes(b)


def sorties(ring, i):
    """nœuds dont on croise la sortie, dans l'ordre, en entrant par la branche i."""
    pts, legs_in, _out = ring
    r = legs_in[i][0]
    return [n for n in (pts[(r + q) % len(pts)][2] for q in range(1, len(pts) + 1)) if n >= 0]


@pytest.mark.parametrize('way', [1, -1])
@pytest.mark.parametrize('ecart', [30, 45, 47])                       # 45 : entrée et sortie suivante au même point ; 47 : croisées
def test_ordre_des_sorties(way, ecart):
    ring = build_map.read_ring(ppd(OUEST_EST, way, ecart, ecart))
    for i in range(4):
        assert sorties(ring, i) == [(i - way * k) % 4 for k in (1, 2, 3, 4)]


def test_boucle_allongee_ecartee():
    """boucle d'une station-service : pas un rond-point."""
    assert build_map.read_ring(ppd(OUEST_EST, -1, 5, 5, etire=3.0)) is None


def test_carrefour_sans_anneau():
    b = bytearray(ppd(OUEST_EST, -1))
    cur = struct.unpack_from('<i', b, 0x34)[0]
    struct.pack_into('<4i', b, cur + 0x4C, -1, -1, -1, -1)            # anneau coupé : on n'y tourne plus
    assert build_map.read_ring(bytes(b)) is None


def test_consigne_unique():
    """traversée : une seule consigne avec le bon numéro, aucun virage sur les voies d'accès, jamais à contresens."""
    pts, legs_in, legs_out = build_map.read_ring(ppd(OUEST_EST, -1))
    n = len(pts)
    axes = [(40 * math.cos(math.radians(a)), 40 * math.sin(math.radians(a))) for a in OUEST_EST]
    xy = [p[:2] for p in pts] + axes + [(x * 6, z * 6) for x, z in axes]
    E = [(k, (k + 1) % n, 3) for k in range(n)]
    E += [(n + i, r, 33) for i, (r, _l) in legs_in.items()]
    E += [(k, n + p[2], 33) for k, p in enumerate(pts) if p[2] >= 0]
    E += [(n + i, n + 4 + i, 0) for i in range(4)]
    g = gps.Graph(dict(nodes=[c for p in xy for c in p], names=[], places=[],
                       edges=[v for a, b, f in E for v in (a, b, math.dist(xy[a], xy[b]), -1, 4, f)]))
    for i in range(4):
        for k in (1, 2, 3):
            j = (i + k) % 4
            r = g.route(tuple(c * .8 for c in xy[n + 4 + i]), tuple(c * .8 for c in xy[n + 4 + j]))
            assert [(m['kind'], m['exit']) for m in g.instructions(r)] == [('roundabout', k), ('arrive', None)]
