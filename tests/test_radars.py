"""Choix des modèles de radar dans les définitions du jeu (def/world/sign*.sii, model*.sii).

Un radar annoncé là où il n'y en a pas vient d'un modèle retenu à tort : les panneaux de limitation dont le
dessin comporte un radar mentionnent « speed camera » dans leur description sans jamais flasher."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app'))
import build_map

SII = '''
sign_model : sign.1
{
	sign_name: "Speedcamera hw de"
	model_desc: "/model/speedcamera/speedcamera_hw_de.pmd"
	category: "speedcamera"
}
sign_model : sign.2
{
	sign_name: "speedcamera dk"
	model_desc: "/model/speedcamera/speedcamera_dk.pmd"
}
sign_model : sign.3
{
	sign_name: "3lane speedlimit 100 no overtaking trucks 60 speed camera"
	model_desc: "/model/sign/traffic/de/3lane_speedlimit_100_no_overtaking_trucks_60_sc.pmd"
	traffic_rule: traffic_rule.limit_100_60
}
sign_model : sign.4
{
	sign_name: "speedcamera sign - sk"
	model_desc: "/model/sign/traffic/sk/speedcamera_sign.pmd"
	category: "speedcamera"
	traffic_rule: traffic_rule.limit_50
}
sign_model : sign.5
{
	sign_name: "speed camera warning it"
	model_desc: "/model/sign/traffic/it/speed_camera_warning.pmd"
}
'''


class FS:
    def listdir(self, d):
        return [], ['sign.sii'] if d == 'def/world' else []

    def read(self, path):
        return SII.encode('utf-8')


noms = set(build_map.radar_models(FS()).values())
print('modèles retenus :', sorted(noms))
assert 'Speedcamera hw de' in noms, 'un radar déclaré speedcamera est gardé'
assert 'speedcamera dk' in noms, 'un radar sans catégorie (cas fréquent) est gardé aussi'
assert '3lane speedlimit 100 no overtaking trucks 60 speed camera' not in noms, \
    'panneau de limitation (traffic_rule, pas de catégorie radar) : écarté'
assert 'speedcamera sign - sk' not in noms, 'panneau d\'annonce : écarté (« sign » dans le nom)'
assert 'speed camera warning it' not in noms, 'panneau d\'avertissement : écarté (« warning »)'
print('tests des modèles de radar terminés')
