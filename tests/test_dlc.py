"""Régions de carte gardées selon les DLC possédés (app/dlc_guards.py)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import dlc_guards as D  # noqa: E402


class RegionsTest(unittest.TestCase):
    def noms(self, table, *owned):
        return {table[g] for g in D.allowed(table, set(owned))}

    def test_sans_dlc(self):
        self.assertEqual(self.noms(D.ETS2, "dlc_rims"), {"No Guard"})

    def test_balkans(self):
        """0.7.1 : régions absentes, le fichier du jeu ne porte pas le nom de la région."""
        self.assertEqual(self.noms(D.ETS2, "dlc_balkan_e"), {"No Guard", "dlc_blke"})
        self.assertEqual(self.noms(D.ETS2, "dlc_balkan_w", "dlc_balkan_e"), {"No Guard", "dlc_blke", "dlc_blkw", "dlc_blkw_and_blke"})

    def test_region_a_deux_dlc(self):
        self.assertNotIn("dlc_fr_and_it", self.noms(D.ETS2, "dlc_fr"))
        self.assertIn("dlc_fr_and_it", self.noms(D.ETS2, "dlc_fr", "dlc_it"))
        self.assertIn("dlc_tx_and_nm", self.noms(D.ATS, "dlc_tx", "dlc_nm"))


if __name__ == "__main__":
    unittest.main()
