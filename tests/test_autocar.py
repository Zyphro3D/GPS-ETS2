"""Lignes d'autocar (plugin v4) : lecture de la mémoire partagée, choix de l'arrêt, mission vue par le serveur."""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app'))
import server
import telemetry


def router(stops, cities):
    r = server.Router.__new__(server.Router)
    r.cities, r.bus_by_city, r._bus_seen = cities, {}, set()
    for c, x, z, gx, gz in stops:
        r.bus_by_city.setdefault(c, []).append((x, z, gx, gz))
    return r


def test_taille_v4_egale_au_plugin():
    # static_assert(sizeof(zgps_t) == 784) dans plugin/zgps_ets2.cpp
    assert telemetry.SIZE4 == 784
    assert telemetry.LAYOUT[4][0] == telemetry.FMT4 and len(telemetry.FIELDS4) == len(struct.unpack(telemetry.FMT4, bytes(784)))


def test_arret_par_jeton_de_ville_le_plus_proche():
    r = router([['lyon', 0, 0, 1, 1], ['lyon', 1000, 0, 1001, 1], ['dijon', 50, 0, 51, 1]],
               {'lyon': ('Lyon', 500, 0), 'dijon': ('Dijon', 0, 0)})
    assert r.bus_stop('city', 'lyon', 'Lyon', 900, 0) == (1001, 1)


def test_arret_par_nom_affiche_puis_centre_de_ville():
    r = router([['lyon', 0, 0, 1, 1]], {'lyon': ('Lyon', 500, 0), 'dijon': ('Dijon', 7, 8)})
    assert r.bus_stop('station', 'xyz', 'Lyon', 0, 0) == (1, 1)
    assert r.bus_stop('city', 'dijon', 'Dijon', 0, 0) == (7, 8)     # ville sans arrêt lu
    assert r.bus_stop('station', 'inconnu', 'Nulle part', 0, 0) is None


def test_mission_autocar_dans_la_vue():
    d = dict(zip(telemetry.FIELDS4, struct.unpack(telemetry.FMT4, bytes(784))))
    for k in telemetry.TEXTS:
        d[k] = ''
    d.update(on_job=1, job_kind=3, bus_stage=1, bus_stages=4, bus_stop_type='city', bus_stop_id='lyon',
             bus_stop_name='Lyon', dst_company='Lyon', local_scale=-1.0)
    J = server.to_view(d)['job']
    assert J['kind'] == 3 and J['bus_stop_id'] == 'lyon' and J['cargo'].endswith('2/4')
