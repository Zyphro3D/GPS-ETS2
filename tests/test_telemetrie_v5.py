"""Plugin v5 : mission chargée ou non, ligne d'autocar étape par étape, voyants, événements (amendes, péages, fin de mission)."""
import os
import re
import struct
import sys

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ICI, '..', 'app'))
import server
import telemetry


def donnees(**k):
    d = telemetry.decode(5, bytes(telemetry.SIZE5))
    d.update(local_scale=-1.0, bus_satisfaction=-1.0, consumption=-1.0, odometer=-1.0, cargo_loaded=telemetry.NO_U32, special=telemetry.NO_U32)
    d.update(k)
    return d


def arret(dst, **k):
    return dict(dict(dst=dst, dep_plan=None, dep_real=None, arr_plan=None, arr_real=None, entering=None, leaving=None), **k)


def evt(num, kind, **k):
    return dict(dict(num=num, kind=kind, job_kind=1, game_time=100, amount=1000, xp=5, damage=.02, distance=207.0, satisfaction=-1.0,
                     duration=60, limit=160, fines=0, fees=0, text='', **{'from': 'A', 'to': 'B'}), **k)


def ligne(etape, vitesse=20.0, **k):
    S = [arret('Genève', dep_plan=480, dep_real=481, arr_plan=587, entering=32, leaving=8),
         arret('Bern', dep_plan=600, arr_plan=725, entering=11, leaving=14), arret('Zürich', dep_plan=735, arr_plan=830, entering=6, leaving=27)]
    for i, v in k.items():
        S[int(i[1])].update(v)
    return server.ligne_autocar(donnees(stops=S, bus_stage=etape, bus_stages=3, bus_origin='Lyon', speed=vitesse))


def test_taille_v5_egale_au_plugin():
    cpp = open(os.path.join(ICI, '..', 'plugin', 'zgps_ets2.cpp'), encoding='utf-8').read()
    assert telemetry.SIZE5 == int(re.search(r'sizeof\(zgps_t\) == (\d+)', cpp).group(1)) <= 4096
    assert len(telemetry.FIELDS5) == len(struct.unpack(telemetry.FMT5, bytes(telemetry.SIZE5)))


def test_voyants_moteur_coupe():
    tout = {'warn_' + k: 1 for k in 'fuel air air_emergency oil water battery'.split()}
    assert server.voyants(donnees(engine_on=1, **tout)) == ['air_urgence', 'eau', 'huile', 'batterie', 'carburant']
    assert server.voyants(donnees(engine_on=0, **tout)) == ['carburant']


def test_voyageurs_a_bord():
    assert ligne(0)['a_bord'] == 32
    assert ligne(1, s0=dict(arr_real=590))['a_bord'] == 35
    assert ligne(1, s1=dict(arr_real=720))['a_bord'] == 21       # arrivé à Bern : 14 sont descendus
    assert ligne(1, s0=dict(leaving=None))['a_bord'] is None     # un nombre manque : on n'invente rien


def test_a_quai():
    assert ligne(0, 0.0, s0=dict(dep_real=None))['quai'] == 0     # pas encore parti de Lyon
    assert ligne(1, 0.0, s1=dict(dep_real=600))['quai'] is None   # arrêté au feu, déjà reparti
    assert ligne(1, 0.0)['quai'] == 1                             # départ de Genève pas encore donné
    assert ligne(1, 0.0, s0=dict(dep_real=None))['quai'] is None  # le jeu ne donne aucune heure réelle : on ne conclut rien
    assert ligne(1, 0.0, s1=dict(arr_real=720))['quai'] == 2
    assert ligne(1, 20.0)['quai'] is None


def test_mission_v5_et_ancien_plugin():
    J = server.to_view(donnees(on_job=1, job_kind=1, cargo_loaded=0, special=1, job_market='cargo_market', trip_fines=550))['job']
    assert J['loaded'] is False and J['special'] is True and J['loaded_time'] is None and J['fines'] == 550
    v4 = {k: v for k, v in donnees(on_job=1, job_kind=1).items() if k in telemetry.FIELDS4}
    assert 'market' not in server.to_view(v4)['job']


def suivi(ev, t, vitesse, *e):
    m = {}
    ev.ajoute(m, donnees(speed=vitesse, event_count=max([x['num'] for x in e], default=0), events=list(e)), t)
    return [a['genre'] for a in m['annonces']], m['bilan'] and m['bilan']['genre']


def test_evenements_annonces_et_bilan():
    ev = server.Evenements()
    assert suivi(ev, 0, 0, evt(1, 3)) == ([], None)                         # avant le lancement du GPS
    assert suivi(ev, 1, 20, evt(1, 3), evt(2, 4)) == (['peage'], None)
    assert suivi(ev, 5, 20, evt(1, 3), evt(2, 4)) == (['peage'], None)
    assert suivi(ev, 9.5, 20, evt(1, 3), evt(2, 4)) == ([], None)           # 8 secondes
    assert suivi(ev, 10, 0, evt(2, 4), evt(3, 1)) == ([], 'livraison')
    assert suivi(ev, 500, 1.0, evt(2, 4), evt(3, 1)) == ([], 'livraison')   # reste tant qu'on ne roule pas
    assert suivi(ev, 501, 3.0, evt(2, 4), evt(3, 1)) == ([], None)
    assert suivi(ev, 502, 0, evt(2, 4), evt(3, 1)) == ([], None)            # ne revient pas à l'arrêt suivant
    assert suivi(ev, 503, 20, evt(4, 2)) == (['annulation'], None)          # en roulant : jamais en plein écran
    assert suivi(ev, 504, 0, evt(1, 1)) == ([], 'livraison')                # jeu relancé, compteur reparti


def test_bilan_valeurs():
    ev, m = server.Evenements(), {}
    ev.ajoute({}, donnees(events=[], event_count=0), 0)
    ev.ajoute(m, donnees(events=[evt(1, 1, fines=550)], event_count=1), 1)
    b = m['bilan']
    assert (b['damage'], b['satisfaction'], b['km'], b['avance'], b['fines']) == (2, None, 207, 60, 550)


def test_guidage_vers_le_chargement():
    """le vrai Router : tant que la remorque n'est pas chargée, le dépôt cherché est celui de l'expéditeur"""
    r, vus = server.Router.__new__(server.Router), []
    r.key, r.goal = None, None
    r.guide = type('G', (), {'clear': lambda self: None})()
    r.depot = lambda company, city, x, z, company_id='', city_id='': vus.append((company, city, company_id, city_id))
    for charge in (0, 0, 1, telemetry.NO_U32):
        r.update(server.to_view(donnees(on_job=1, job_kind=1, cargo_loaded=charge, src_company='Posped', src_city='Nürnberg', src_company_id='posped',
                                        src_city_id='nurnberg', dst_company='TransiNet', dst_city='München', dst_company_id='transinet', dst_city_id='munchen')), 0)
    assert vus == [('Posped', 'Nürnberg', 'posped', 'nurnberg'), ('TransiNet', 'München', 'transinet', 'munchen')]
