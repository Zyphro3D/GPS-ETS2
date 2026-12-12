"""Mise à jour : versions, signature, contrôle du paquet, déroulé complet avec un faux GitHub local (app/update.py, build/release.py)."""
import http.server
import io
import os
import re
import sys
import tempfile
import threading
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "app"), os.path.join(ROOT, "build")]
import release  # noqa: E402
import update as U  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

CLE = Ed25519PrivateKey.generate()
PUB = release.publique(CLE)
U.time.sleep = lambda s: None


def paquet(version="9.0.0", extra=None, sans=()):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n in U.REQUIS:
            if n not in sans:
                z.writestr(f"{U.DOSSIER}/{n}", f'VERSION = "{version}"\n' if n == "app/version.py" else n)
        for n, t in (extra or {}).items():
            z.writestr(n, t)
    return b.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name
        self.addCleanup(setattr, U, "CLE_MAJ", U.CLE_MAJ)
        U.CLE_MAJ = PUB

    def signe(self, data, version="9.0.0", cle=CLE):
        p = os.path.join(self.d, "GPS-ETS2-ATS.zip")
        with open(p, "wb") as f:
            f.write(data)
        return release.signer(p, version, ["Une nouveauté"], cle, self.d)


class ControleTest(Base):
    def test_versions(self):
        self.assertLess(U.cle("0.9.0"), U.cle("0.10.0"))
        for v in ("1.0", "1.0.0-beta", "a.b.c", "", "1.0.0\n", None):
            self.assertRaises(ValueError, U.cle, v)

    def test_signature(self):
        raw, sig, _ = self.signe(paquet())
        self.assertEqual(U.lire_manifeste(raw, sig)["version"], "9.0.0")
        autre = release.publique(Ed25519PrivateKey.generate())
        for r, s, p in ((raw.replace(b"9.0.0", b"9.0.1"), sig, PUB), (raw, sig, autre), (raw, "", PUB), (raw, "é", PUB), (raw, sig, "")):
            self.assertRaises(ValueError, U.lire_manifeste, r, s, p)

    def test_chemins_refuses(self):
        D = U.DOSSIER
        for n in ("../x", f"{D}/../x", "/x", f"{D}/a\\..\\x", f"{D}/C:/x", f"{D}/donnees/port.txt", f"{D}/Cartes/x", f"{D}/maj/x",
                  f"{D}/donnees./x", f"{D}/app/x:y", "autre/x", "x"):
            with self.subTest(n), self.assertRaises(ValueError):
                U.extraire(paquet(extra={n: "x"}), os.path.join(self.d, "o"), "9.0.0")
        self.assertFalse(os.path.exists(os.path.join(self.d, "o")), "rien n'est écrit avant la fin des contrôles")

    def test_incomplet_ou_autre_version(self):
        for data in (paquet(sans=("ZGPS.exe",)), paquet("8.0.0")):
            self.assertRaises(ValueError, U.extraire, data, os.path.join(self.d, "o"), "9.0.0")

    def test_notes(self):
        self.assertEqual(release.notes("1.2.0", "# V\n\n## 1.2.0\n\n- a\n- b\n\n## 1.1.0\n- c\n"), ["a", "b"])
        self.assertEqual(release.notes("1.2", "## 1.1.0\n- c\n"), [])


class GithubTest(Base):
    """faux GitHub : /latest/download/<f> et /download/v9.0.0/<f>."""

    def setUp(self):
        super().setUp()
        test = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                test.vus.append(self.path)
                m = re.fullmatch(r"/(?:latest/download|download/v9\.0\.0)/([\w.-]+)", self.path)
                p = m and os.path.join(test.d, m.group(1))
                if not p or not os.path.exists(p):
                    return self.send_error(404)
                self.send_response(200)
                self.end_headers()
                with open(p, "rb") as f:
                    self.wfile.write(f.read())

            def log_message(self, *a):
                pass
        self.vus, self.sorties = [], []
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        self.root = os.path.join(self.d, "gps")
        self.u = U.Updater(self.root, True, self.sorties.append, f"http://127.0.0.1:{s.server_port}")

    def test_complet(self):
        self.signe(paquet())
        self.u.chercher()
        e = self.u.etat()
        self.assertEqual((e["prete"], e["version"], e["notes"]), (True, "9.0.0", ["Une nouveauté"]))
        self.assertFalse(any(v.endswith(".zip") for v in self.vus), "rien n'est téléchargé sans clic")
        self.u.installer()
        self.assertEqual(self.sorties, [42])
        self.assertTrue(os.path.exists(os.path.join(self.root, "maj", "nouveau", "ZGPS.exe")))

    def test_zip_remplace(self):
        self.signe(paquet())
        self.u.chercher()
        with open(os.path.join(self.d, "GPS-ETS2-ATS.zip"), "r+b") as f:
            f.write(b"XX")
        self.u.installer()
        self.assertEqual(self.sorties, [])
        self.assertIn("refusée", self.u.etat()["texte"])
        self.assertFalse(os.path.exists(os.path.join(self.root, "maj", "nouveau")))

    def test_mauvaise_cle(self):
        self.signe(paquet(), cle=Ed25519PrivateKey.generate())
        self.u.chercher()
        self.assertFalse(self.u.etat()["prete"])
        self.assertFalse(self.u.action("update_apply"))

    def test_pas_plus_recente(self):
        for v in (U.VERSION, "0.0.1"):
            self.signe(paquet(v), v)
            self.u.chercher()
            self.assertEqual((self.u.etat()["phase"], self.u.etat()["prete"]), ("a_jour", False))

    def test_rien_publie_puis_injoignable(self):
        self.u.chercher()
        self.assertIn("Aucune version", self.u.etat()["texte"])
        self.u.base = "http://127.0.0.1:9"
        self.u.chercher()
        self.assertIn("fonctionne normalement", self.u.etat()["texte"])

    def test_console(self):
        self.signe(paquet())
        self.u.installable = False
        self.u.chercher()
        self.assertFalse(self.u.etat()["prete"])
        self.assertFalse(self.u.action("update_apply"))

    def test_version_ratee(self):
        os.makedirs(os.path.join(self.root, "maj", "echec", "app"))
        with open(os.path.join(self.root, "maj", "echec", "app", "version.py"), "w") as f:
            f.write('VERSION = "9.0.0"\n')
        self.signe(paquet())
        u = U.Updater(self.root, True, self.sorties.append, self.u.base)
        u.chercher()
        self.assertIn("n'a pas démarré", u.etat()["texte"])


if __name__ == "__main__":
    unittest.main()
