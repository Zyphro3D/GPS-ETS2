"""Découpage des unités d'un .sii et sens des routes qui en dépend.

Bug du 19/12/2026 (chaussée de gauche empruntée en Macédoine et en Grèce) : les unités de
`def/world/road_look.template.sii` ferment sur une accolade INDENTÉE. En cherchant « \\n} », le corps
d'une unité courait jusqu'au bout du fichier et ramassait les voies des unités suivantes : les routes
à sens unique de la famille `blkw` (Balkans de l'Ouest) étaient lues à double sens, et leur classe
était fausse. Le réseau du jeu de base, lui, n'en était pas touché."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app'))
import build_map


# Deux unités indentées comme celles du jeu : la première est à sens unique (voies de droite seules),
# la seconde est une route ordinaire à deux voies. Mal découpée, la première hérite des voies de la seconde.
SII_INDENTE = '''
road_look : road.blkw1ow
	{
		name: "blkw road 1 one way tmpl"
		template_right: "/road_template/blkw/blkw_road_1_one_way.pmd"

		lanes_right[]: traffic_lane.road.local
	}

road_look : road.blkw2
	{
		name: "blkw road 2"

		lanes_left[]: traffic_lane.road.expressway
		lanes_right[]: traffic_lane.road.expressway
	}
'''

# Accolades fermantes en début de ligne : la forme déjà gérée avant, qui doit continuer à l'être.
SII_PLAT = '''
road_look : road.plat1
{
	lanes_right[]: traffic_lane.road.motorway
}
road_look : road.plat2
{
	lanes_left[]: traffic_lane.road.local
	lanes_right[]: traffic_lane.road.local
}
'''

SII_ACCOLADE_DANS_TEXTE = '''
road_look : road.citation
{
	name: "voie { bizarre }"
	lanes_right[]: traffic_lane.road.local
}
road_look : road.suivante
{
	lanes_left[]: traffic_lane.road.motorway
	lanes_right[]: traffic_lane.road.motorway
}
'''


class FauxFS:
    """le minimum que demande road_classes : un seul .sii dans def/world."""

    def __init__(self, texte):
        self.texte = texte

    def listdir(self, folder):
        return ([], ['road_look.test.sii']) if folder == 'def/world' else ([], [])

    def read(self, path):
        return self.texte.encode('utf-8')



class DecoupageTest(unittest.TestCase):

    def test_unite_indentee_sarrete_a_sa_propre_accolade(self):
        u = build_map.units(SII_INDENTE, 'road_look')
        self.assertEqual(sorted(u), ['road.blkw1ow', 'road.blkw2'])
        self.assertIn('lanes_right[]: traffic_lane.road.local', u['road.blkw1ow'])
        # le corps de la première ne doit RIEN contenir de la seconde
        self.assertNotIn('lanes_left', u['road.blkw1ow'])
        self.assertNotIn('expressway', u['road.blkw1ow'])

    def test_unite_a_plat_toujours_decoupee(self):
        u = build_map.units(SII_PLAT, 'road_look')
        self.assertEqual(sorted(u), ['road.plat1', 'road.plat2'])
        self.assertNotIn('lanes_left', u['road.plat1'])

    def test_accolade_dans_une_chaine_ne_compte_pas(self):
        u = build_map.units(SII_ACCOLADE_DANS_TEXTE, 'road_look')
        self.assertEqual(sorted(u), ['road.citation', 'road.suivante'])
        self.assertNotIn('motorway', u['road.citation'])

    def test_sens_unique_des_routes_indentees(self):
        """le vrai effet : (classe, sens) juste pour une route à sens unique indentée."""
        looks = build_map.road_classes(FauxFS(SII_INDENTE))
        self.assertEqual(looks['blkw1ow'], (3, 1))     # ordinaire, sens unique start -> end
        self.assertEqual(looks['blkw2'], (1, 0))       # voie rapide, deux sens

    def test_sens_unique_des_routes_a_plat(self):
        looks = build_map.road_classes(FauxFS(SII_PLAT))
        self.assertEqual(looks['plat1'], (0, 1))
        self.assertEqual(looks['plat2'], (3, 0))


if __name__ == '__main__':
    unittest.main()
