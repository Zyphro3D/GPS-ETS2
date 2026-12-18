"""Échelle de la carte (km du jeu / km du monde) : d'où vient le facteur, et dans quel sens il s'applique.

Les longueurs de la carte sont des mètres du monde du jeu, déjà compressés (~1:19) : pour parler comme le GPS
du jeu, on MULTIPLIE. Les manœuvres, elles, restent en mètres du monde."""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app'))
import gps
import server


def ok(c, m):
    print(('OK   ' if c else 'ÉCHEC'), m)
    assert c, m


# ---- le canal local.scale du jeu remonte jusqu'à la page ----
def etat(**kw):
    d = dict(paused=0, x=0.0, y=0.0, z=0.0, heading=0.0, pitch=0.0, roll=0.0, speed=25.0, speed_limit=25.0,
             nav_distance=0.0, nav_time=0.0, game_time=600, on_job=0)
    d.update(kw)
    return d


ok(server.to_view(etat(local_scale=19.0))['game_scale'] == 19.0, 'local.scale du jeu transmis tel quel')
ok(server.to_view(etat(local_scale=-1.0))['game_scale'] is None, 'carte au 1:1 (canal absent) : pas d\'échelle')
ok(server.to_view(etat())['game_scale'] is None, 'plugin ancien (sans le champ) : pas d\'échelle')

# ---- route droite de 2 km (mètres du monde), camion au départ, dépôt à l'arrivée ----
CARTE = dict(format='zcoach-gps', version=2, map='essai', classes=list(gps.CLASSES) if hasattr(gps, 'CLASSES') else
             ['motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'residential', 'service', 'track', 'ferry'],
             nodes=[0, 0, 0, 1000, 0, 2000], names=['Route A'],
             edges=[0, 1, 1000, 0, 1, 0, 1, 2, 1000, 0, 1, 0],
             places=[], cities={'ville': ['Ville']}, companies={'depot': [[0, 2000, 'ville', 0, 1950]]},
             company_names={'depot': 'Dépôt'})


def routeur():
    f = tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8')
    json.dump(CARTE, f)
    f.close()
    return server.Router(f.name)


def trame(r, t, **kw):
    # cap 0,5 tour = plein sud dans le repère SCS, soit vers +z : le camion regarde le dépôt
    m = server.to_view(etat(x=0.0, z=100.0, heading=0.5, **kw))
    m['job'] = dict(dst_company='Dépôt', dst_city='Ville', src_city='Ville', cargo='Essai',
                    delivery_time=2000, income=1, planned_km=36, cargo_mass=0)
    r.update(m, t)
    return m


R = routeur()
m = trame(R, 0.0, local_scale=19.0)
ok(m['scale'] == 19.0, 'sans route posée en jeu : l\'échelle vient de local.scale (%s)' % m['scale'])
ok(m['remaining'] > 30000, 'les ~1,9 km du monde restants sont annoncés en km du jeu : %d m' % m['remaining'])
ok(1700 < m['dist_next'] < 1900, 'la manœuvre reste en mètres du monde, non multipliés : %d m' % m['dist_next'])
ok(m['eta_s'] > m['eta_real_s'], 'arrivée : temps de jeu plus long que le temps réel (%s vs %s)' % (m['eta_s'], m['eta_real_s']))

# en ville le jeu annonce une échelle plus petite : on garde celle d'hors agglomération pour le reste du trajet
m = trame(R, 1.0, local_scale=3.0)
ok(m['scale'] == 19.0, 'échelle de ville (3) reçue : on garde 19 pour la distance restante (%s)' % m['scale'])

# dès que le GPS du jeu donne sa distance, c'est lui qui fait foi
R2 = routeur()
m = trame(R2, 0.0, local_scale=19.0, nav_distance=33000.0, nav_time=1800.0)
ok(m['remaining'] == 33000, 'route posée en jeu : la distance du jeu est reprise telle quelle (%s)' % m['remaining'])
ok(m['eta_s'] == 1800, 'et son estimation de durée aussi')
ok(16 < m['scale'] < 19, 'l\'échelle est alors mesurée sur ses chiffres (%s)' % m['scale'])
print('tests de l\'échelle terminés')
