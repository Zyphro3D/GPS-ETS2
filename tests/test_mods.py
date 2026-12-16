"""Mods de carte : journal du jeu, lecture des zip / dossiers / HashFS, priorité, suivi des changements (mods.py, hashfs.py, launcher.py)."""
import json
import os
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
import hashfs as H  # noqa: E402
import launcher as L  # noqa: E402
import mods  # noqa: E402
import server  # noqa: E402

DEBUT = "00:00:01.0 : [fs] device C:/Jeu/base.scs mounted to scs pool.\n00:00:05.2 : [zipfs] a.scs: Created, 5 entries\n"
PROFIL = "00:00:18.9 : New profile selected: 'X'\n"
FIN = "00:00:21.8 : [ufs] mod pool: 1 packs, 5 files, 5 dirs\n"


def monte(p):
    return f"00:00:21.8 : [fs] device {p} mounted to mod pool.\n"


def zippe(path, fichiers):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in fichiers.items():
            z.writestr(n, b)


def hashfs_v1(path, fichiers, sel=0):
    """petite archive HashFS v1 ; fichiers : {chemin: octets}, listes de dossiers comprises."""
    s = str(sel) if sel else ""
    corps, ent = b"", []
    for n, (b, dossier) in fichiers.items():
        z = zlib.compress(b)
        ent.append((H.path_hash(s + n), 0x40 + len(corps), (1 if dossier else 0) | 2, 0, len(b), len(z)))
        corps += z
    with open(path, "wb") as f:
        f.write(struct.pack("<IHHIII", 0x23534353, 1, sel, 1498696003, len(ent), 0x40 + len(corps)).ljust(0x40, b"\0") + corps
                + b"".join(struct.pack("<QQIIII", *e) for e in ent))


class JournalTest(unittest.TestCase):
    def lire(self, t):
        return mods.lire_journal(t.splitlines(True))

    def test_menu(self):
        self.assertIsNone(self.lire(DEBUT), "profil pas encore choisi : on ne sait pas")

    def test_ordre(self):
        t = DEBUT + PROFIL + "x : [mods] Active 2 mods (local: 1, workshop: 1)\n" + monte("C:/D é/mod/a b.scs") + monte("D:/w/227300/1/universal/base") + FIN
        self.assertEqual(self.lire(t), ["C:/D é/mod/a b.scs", "D:/w/227300/1/universal/base"])

    def test_changement_de_profil(self):
        t = DEBUT + PROFIL + monte("C:/a.scs") + FIN
        self.assertEqual(self.lire(t + PROFIL), ["C:/a.scs"], "montage en cours : ancienne liste gardée")
        self.assertEqual(self.lire(t + PROFIL + "x : Loading save. Type: 0\n"), [], "profil sans mod")


class HomedirTest(unittest.TestCase):
    def test_option(self):
        d = os.path.abspath("/Mes Mods")
        self.assertEqual(mods.homedir(["eurotrucks2.exe", "-nointro", "-homedir", d]), d)
        for a in (["x.exe"], ["x.exe", "-homedir"], ["x.exe", "-homedir", "relatif"], []):
            self.assertIsNone(mods.homedir(a))


class ArchivesTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name

    def p(self, n):
        return os.path.join(self.d, n)

    def ecrire(self, n, b):
        with open(self.p(n), "wb") as f:
            f.write(b)

    def ouvrir(self, path):
        a = H.ouvrir(path)
        self.addCleanup(a.fermer)
        return a

    def test_zip(self):
        zippe(self.p("m.scs"), {"map/europe/s.base": b"x" * 5000, "manifest.sii": b"m"})
        a = self.ouvrir(self.p("m.scs"))
        self.assertEqual(a.listdir(""), (["map"], ["manifest.sii"]))
        self.assertEqual(a.listdir("map/europe"), ([], ["s.base"]))
        self.assertEqual(a.read("map/europe/s.base"), b"x" * 5000)
        self.assertFalse(a.has_file("map"))

    def test_zip_au_bit_de_chiffrement(self):
        zippe(self.p("m.scs"), {"map/a": b"abc" * 100})
        with open(self.p("m.scs"), "rb") as f:
            b = bytearray(f.read())
        c = b.index(b"PK\x01\x02")
        b[c + 8] |= 1
        b[c + 16:c + 20] = b"\1\2\3\4"
        self.ecrire("m.scs", b)
        self.assertEqual(self.ouvrir(self.p("m.scs")).read("map/a"), b"abc" * 100)

    def test_hashfs_avec_sel(self):
        for sel in (0, 18708):
            hashfs_v1(self.p("h.scs"), {"": (b"*map\nmanifest.sii", True), "map": (b"a.mbd", True), "map/a.mbd": (b"carte", False)}, sel)
            a = self.ouvrir(self.p("h.scs"))
            self.assertEqual(a.listdir(""), (["map"], ["manifest.sii"]))
            self.assertEqual(a.read("map/a.mbd"), b"carte")

    def test_sous_dossier_et_dossier(self):
        zippe(self.p("m.zip"), {"base/def/a.sii": b"1", "dlc_fr/def/a.sii": b"2"})
        self.assertEqual(self.ouvrir(self.p("m.zip") + "/dlc_fr").read("def/a.sii"), b"2")
        os.makedirs(self.p("w/map"))
        self.ecrire("w/map/x", b"")
        self.assertEqual(self.ouvrir(self.p("w")).listdir("map"), ([], ["x"]))
        self.assertRaises(FileNotFoundError, H.ouvrir, self.p("absent.scs"))

    def test_tri(self):
        zippe(self.p("carte.scs"), {"map/europe/s.base": b""})
        zippe(self.p("camion.scs"), {"def/x.sii": b""})
        self.ecrire("casse.scs", b"nimporte quoi")
        hashfs_v1(self.p("verrou.scs"), {"map": (b"", True), "map/a": (b"", False)})  # sans liste racine (ProMods)
        hashfs_v1(self.p("textures.scs"), {"material/x": (b"", False)})                # sans liste racine, sans carte
        c, t, x, v, mt = (self.p(n + ".scs") for n in ("carte", "camion", "casse", "verrou", "textures"))
        self.assertEqual(mods.de_carte([t]), ([], []))
        self.assertEqual(mods.de_carte([v]), ([v], []), "carte trouvée par empreinte sans liste racine")
        self.assertEqual(mods.de_carte([t, mt]), ([], []), "sans carte : rien à reconstruire, rien d'illisible")
        self.assertEqual(mods.de_carte([t, c, x, v, mt]), ([t, c, v, mt], ["casse.scs"]))

    def test_priorite(self):
        hashfs_v1(self.p("base.scs"), {"a": (b"jeu", False), "b": (b"jeu", False)})
        zippe(self.p("1.scs"), {"a": b"un"})
        zippe(self.p("2.scs"), {"a": b"deux"})
        fs = H.FileSystem([self.p("base.scs")], [self.p("1.scs"), self.p("2.scs")])
        for a in fs.archives:
            self.addCleanup(a.fermer)
        self.assertEqual((fs.read("a"), fs.read("b")), (b"deux", b"jeu"))


class SuiviTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name
        for m, n, v in ((L, "DATA", self.d), (L, "ensure_map", self.ensure), (mods, "documents", lambda: self.d)):
            self.addCleanup(setattr, m, n, getattr(m, n))
            setattr(m, n, v)
        self.faites, self.rate = [], False
        L.JOURNAUX.clear()
        os.makedirs(os.path.join(self.d, mods.DOSSIERS["ets2"]))
        self.mod = os.path.join(self.d, "carte.scs")
        zippe(self.mod, {"map/europe/s.base": b""})
        self.h, self.donnees = L.Hooks(None), []
        self.h.games = {"ets2": "jeu"}

    def set(self, g, m):
        self.donnees.append((g, m))

    def ensure(self, g, d, suivi, mods_=()):
        self.faites.append(list(mods_))
        return None if self.rate and mods_ else "carte.json"

    def journal(self, t):
        with open(os.path.join(self.d, mods.DOSSIERS["ets2"], "game.log.txt"), "w", encoding="utf-8") as f:
            f.write(t)

    def test_suivi(self):
        vus = {"ets2": L.mods_connus("ets2")}
        self.assertEqual(vus["ets2"], [])
        self.journal(DEBUT + PROFIL + monte(self.mod) + FIN)
        L.suivre_mods(self.h, self, vus)
        L.suivre_mods(self.h, self, vus)
        self.assertEqual(self.faites, [[self.mod]], "refaite une seule fois")
        self.journal(DEBUT)  # jeu relancé, au menu : la liste connue reste
        L.suivre_mods(self.h, self, vus)
        self.assertEqual(len(self.faites), 1)
        self.assertEqual(L.mods_connus("ets2"), [self.mod])

    def test_homedir(self):
        """jeu lancé avec -homedir : son journal n'est pas dans Documents ; le dossier reste connu une fois le jeu fermé."""
        ailleurs = os.path.join(self.d, "E")
        os.makedirs(os.path.join(ailleurs, mods.DOSSIERS["ets2"]))
        self.journal(DEBUT + PROFIL + FIN)
        with open(mods.journal("ets2", ailleurs), "w", encoding="utf-8") as f:
            f.write(DEBUT + PROFIL + monte(self.mod) + FIN)
        self.assertEqual(L.mods_connus("ets2"), [])
        for n in ("programmes", "arguments"):
            self.addCleanup(setattr, server, n, getattr(server, n))
        server.programmes = lambda: {"eurotrucks2.exe": 42}
        server.arguments = lambda pid: ["eurotrucks2.exe", "-homedir", ailleurs]
        self.assertEqual(L.mods_connus("ets2"), [self.mod])
        server.programmes = lambda: {}
        self.assertEqual(L.mods_connus("ets2"), [self.mod])
        server.programmes, server.arguments = lambda: {"eurotrucks2.exe": 42}, lambda pid: ["eurotrucks2.exe"]
        self.assertEqual(L.mods_connus("ets2"), [], "option retirée : retour à Documents")

    def test_echec_avec_mods(self):
        self.rate = True
        L.faire_carte("ets2", "jeu", self.h, self, [self.mod])
        self.assertEqual(self.faites, [[self.mod], []])
        self.assertTrue(self.h.prep["ets2"]["mods_echec"])
        self.assertEqual((self.donnees, self.h.prep["ets2"]["etat"]), ([("ets2", "carte.json")], "prete"))


def secteur(u, x0, look=0):
    """secteur .base d'une seule route visible, de (x0, 0) à (x0 + 400, 0) ; u : identifiant de départ des nœuds."""
    f = bytearray(0x34 + 9 + 8 + 0xB4 + 0x14)
    struct.pack_into("<IQ", f, 0, 3, u + 10)
    struct.pack_into("<QQ", f, 0x34 + 9 + 8 + 0xB4, u, u + 1)
    noeuds = b"".join(struct.pack("<Qiii4fQQI", u + i, int((x0 + 400 * i) * 256), 0, 0, 1, 0, 0, 0, 0, 0, 0) for i in (0, 1))
    return struct.pack("<i", 903).ljust(0x10, b"\0") + struct.pack("<I", 1) + bytes(f) + struct.pack("<i", 2) + noeuds + struct.pack("<i", 0)


class ChaineTest(unittest.TestCase):
    """vraie construction (build_map.py en sous-processus) sur un jeu miniature."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name
        self.addCleanup(setattr, L, "DATA", L.DATA)
        L.DATA = os.path.join(self.d, "cartes")
        self.jeu = os.path.join(self.d, "jeu")
        os.makedirs(L.DATA)
        os.makedirs(self.jeu)
        hashfs_v1(os.path.join(self.jeu, "base_map.scs"), {
            "map": (b"*europe\neurope.mbd", True), "map/europe": (b"sec+0000+0000.base", True),
            "map/europe.mbd": (b"", False), "map/europe/sec+0000+0000.base": (secteur(100, 0), False)})
        self.h, self.carte = L.Hooks(None), None

    def set(self, g, m):
        with open(m, encoding="utf-8") as f:
            self.carte = json.load(f)

    def mod(self, n, fichiers):
        p = os.path.join(self.d, n)
        zippe(p, {"map/europe/" + k: v for k, v in fichiers.items()})
        return p

    def faire(self, *m):
        self.carte = None
        L.faire_carte("ets2", self.jeu, self.h, self, list(m))
        return sorted(self.carte["nodes"][::2])[-1], self.h.prep["ets2"]

    def test_chaine(self):
        self.assertEqual(self.faire()[0], 400, "jeu seul")
        ajout = self.mod("ajout é.scs", {"sec+0001+0000.base": secteur(200, 4000)})
        x, e = self.faire(ajout)
        self.assertEqual((x, e["mods"], e["mods_echec"]), (4400, 1, False), "route du mod ajoutée")
        self.assertIn(0, self.carte["nodes"][::2], "route du jeu gardée")
        remplace = self.mod("remplace.scs", {"sec+0001+0000.base": secteur(200, 6000)})
        self.assertEqual(self.faire(ajout, remplace)[0], 6400, "le dernier mod l'emporte")
        self.assertEqual(self.faire(remplace, ajout)[0], 4400)
        abime = self.mod("abime.zip", {"sec+0002+0000.base": secteur(300, 9000)[:200], "sec+0003+0000.base": struct.pack("<i", 800) * 40})
        x, e = self.faire(ajout, abime)
        self.assertEqual((x, e["mods_echec"]), (4400, False), "secteurs illisibles laissés vides")
        self.assertEqual(self.faire()[0], 400, "mods retirés")

    def test_echec_apres_une_carte_reussie(self):
        self.faire()
        p = os.path.join(self.d, "piege.scs")
        zippe(p, {"map/x": b""})
        with zipfile.ZipFile(p, "a", zipfile.ZIP_BZIP2) as z:  # compression non gérée : le fichier du jeu sert à la place
            z.writestr("map/europe/sec+0000+0000.base", b"x")
        x, e = self.faire(p)
        self.assertEqual((x, e["mods_echec"]), (400, False))
        sys_exe, L.sys.executable = L.sys.executable, "/bin/false"  # construction impossible avec le mod
        self.addCleanup(setattr, L.sys, "executable", sys_exe)
        vrai = L.ensure_map
        self.addCleanup(setattr, L, "ensure_map", vrai)

        def ensure(g, d, suivi, m):
            L.sys.executable = "/bin/false" if m else sys_exe
            return vrai(g, d, suivi, m)
        L.ensure_map = ensure
        zippe(p, {"map/autre": b"plus long"})
        x, e = self.faire(p)
        self.assertEqual((x, e["mods_echec"], e["etat"]), (400, True, "prete"))


if __name__ == "__main__":
    unittest.main()
