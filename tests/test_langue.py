"""Interface en français et en anglais : pages, choix de langue, messages du serveur. python3 tests/test_langue.py"""
import json
import os
import re
import sys
import tempfile
import unittest

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app")
sys.path.insert(0, APP)
import langue  # noqa: E402
import launcher  # noqa: E402
import pairing  # noqa: E402
import server  # noqa: E402

PAGES = {"gps": ("gps.html", True), "pair": ("pair.html",), "pc": ("pc.html",)}


def lire(nom):
    with open(os.path.join(APP, nom), encoding="utf-8") as f:
        return f.read()


class Pages(unittest.TestCase):
    def test_marques(self):
        """chaque texte marqué a sa traduction, chaque traduction sert, et une chaîne JS ne peut pas être coupée par une apostrophe."""
        marques = set()
        for nom in ("gps.html", "pair.html", "pc.html", "lieux.js"):
            t = lire(nom)
            marques |= set(re.findall("⟦(.*?)⟧", t, re.S))
            for q, k in re.findall("(['\"])⟦([^⟧]*)⟧\\1", t):
                self.assertNotIn(q, langue.EN[k], k)
        self.assertEqual(marques - set(langue.EN), set())
        code = "".join(lire(n) for n in ("pairing.py", "launcher.py", "build_map.py", "update.py", "rapport.py"))
        self.assertEqual([k for k in langue.EN if k not in marques and k not in code], [])

    def test_etapes_de_la_carte(self):
        """les étapes de build_map s'affichent sur la page du PC : toutes traduites."""
        for etape in re.findall(r"progress\(\d+, '([^']+)'\)", lire("build_map.py")):
            self.assertIn(etape, langue.EN)

    def test_messages_de_mise_a_jour(self):
        t = lire("update.py")
        for m in re.findall(r'_dire\("\w+",\s*"([^"]+)"', t) + re.findall(r'else "([^"]+)", (?:m\[|e\.)', t):
            self.assertIn(m, langue.EN)

    def test_rendu(self):
        for nom, args in PAGES.items():
            p = server._page(*args)
            for l in ("fr", "en"):
                self.assertIn(f'<html lang="{l}">', p[l])
                self.assertNotRegex(p[l], "[⟦⟧]")
        # plus de français dans la page anglaise, hors commentaires, console et diagnostic
        for nom, args in PAGES.items():
            t = server._page(*args)["en"]
            t = re.sub(r"<style>.*?</style>|/\*.*?\*/|(?<!:)//[^\n]*|<!--.*?-->", "", t, flags=re.S)
            t = re.sub(r"dis\(\{[^}]*\}\)|mode:matchMedia[^\n]*", "", t)
            reste = [x for x in re.findall(r"[^<>'\"\n]*[àâçéèêëîïôùûœÀÉÈ][^<>'\"\n]*", t)
                     if x.strip() not in ("Français", "Tu roules à contresens de l’itinéraire")]
            self.assertEqual(reste, [], nom)


class Choix(unittest.TestCase):
    def test_navigateur(self):
        for entete, l in (("fr-FR,fr;q=0.9,en;q=0.8", "fr"), ("en-US,en;q=0.9,fr;q=0.8", "en"), ("de-DE,de;q=0.9", "en"),
                          ("de,fr;q=0.8,en;q=0.7", "fr"), ("*", "en"), ("", "fr"), (None, "fr")):
            self.assertEqual(langue.du_navigateur(entete), l, entete)

    def test_reglage_garde(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "affichage.json")
            a = server.Affichage(f)
            self.assertEqual(a.d["langue"], "auto")
            base = {k: v for k, v in a.d.items() if k != "langue"}
            self.assertTrue(a.regler({**base, "langue": "en"}))
            self.assertEqual(server.Affichage(f).d["langue"], "en")
            a.regler({**base, "langue": '"><script>'})
            self.assertEqual(a.d["langue"], "auto")
            with open(f, "w", encoding="utf-8") as o:   # fichier d'une version antérieure
                json.dump(base, o)
            self.assertEqual(server.Affichage(f).d["langue"], "auto")
            self.assertIn("gas", a.genres)

    def test_messages(self):
        self.assertEqual(pairing.device_name("Linux; Android 14 Chrome/130 Mobile", "en"), "Android phone · Chrome")
        import update
        u = update.Updater(tempfile.gettempdir(), False)
        u._dire("telecharge", "Téléchargement : {} %", 40)
        self.assertEqual((u.etat()["texte"], u.etat("en")["texte"]), ("Téléchargement : 40 %", "Downloading: 40%"))
        u.m = {"version": "9.9.9", "notes": ["un"], "notes_en": ["one"]}
        self.assertEqual((u.etat()["notes"], u.etat("en")["notes"]), (["un"], ["one"]))
        del u.m["notes_en"]
        self.assertEqual(u.etat("en")["notes"], ["un"])
        h = launcher.Hooks(u)
        h.report("ets2", etat="construction", etape="Secteurs de la carte")
        self.assertEqual(h.status("en")["preparation"]["ets2"]["etape"], "Map sectors")
        self.assertEqual(h.status()["preparation"]["ets2"]["etape"], "Secteurs de la carte")


if __name__ == "__main__":
    unittest.main()
