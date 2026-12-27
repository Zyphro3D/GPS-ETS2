"""GPS ETS2/ATS : appairage des téléphones, garde réseau, HTTPS (app/pairing.py, app/tlscert.py, app/server.py)."""
import http.client
import json
import os
import socket
import ssl
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
import pairing as P  # noqa: E402
import tlscert  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class GuardTest(unittest.TestCase):
    def test_local_clients(self):
        for ip in ("192.168.1.20", "10.0.0.5", "172.20.1.1", "127.0.0.1", "::1", "fe80::1%3", "::ffff:192.168.1.2", "169.254.3.4"):
            self.assertTrue(P.is_local_client(ip), ip)
        for ip in ("8.8.8.8", "2a01:e0a::1", "::ffff:8.8.8.8", "0.0.0.0", "nimporte"):
            self.assertFalse(P.is_local_client(ip), ip)

    def test_host_header(self):
        for h in ("192.168.1.20:8765", "localhost:8765", "[fe80::1]:8765", "pc-salon.local", socket.gethostname()):
            self.assertTrue(P.host_ok(h), h)
        for h in ("evil.example.com", "attaque.fr:8765", "", None, "a" * 300):
            self.assertFalse(P.host_ok(h), h)


class PairingTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.clock = Clock()
        self.calls = []
        self.p = P.Pairing(os.path.join(self.dir, "appareils.json"), on_request=lambda: self.calls.append(1), now=self.clock)

    def pair(self, ip="192.168.1.30", allow=True):
        inv = self.p.current_invite()
        code, r = self.p.start(ip, "Mozilla/5.0 (Linux; Android 14) Chrome/130 Mobile", token=inv["token"])
        self.assertEqual(code, 200)
        self.assertTrue(self.p.decide(r["rid"], allow))
        return self.p.wait(r["rid"], r["secret"])

    def test_full_flow_and_cookie(self):
        state, cookie = self.pair()
        self.assertEqual(state["etat"], "ok")
        self.assertEqual(self.calls, [1])  # la fenêtre du PC a été prévenue
        did = self.p.check_cookie(f"autre=1; zgps={cookie}")
        self.assertIsNotNone(did)
        self.assertEqual(self.p.snapshot()["devices"][0]["name"], "Téléphone Android · Chrome")
        stored = open(os.path.join(self.dir, "appareils.json"), encoding="utf-8").read()
        self.assertNotIn(cookie.split(".")[1], stored)  # seul le SHA-256 du secret est gardé
        # le cookie n'est remis qu'une fois
        self.assertEqual(self.p.wait("x", "y")[0]["etat"], "inconnue")
        # rechargé depuis le fichier
        p2 = P.Pairing(self.p.store, now=self.clock)
        self.assertEqual(p2.check_cookie(f"zgps={cookie}"), did)
        self.assertTrue(p2.revoke(did))
        self.assertIsNone(p2.check_cookie(f"zgps={cookie}"))
        self.assertIsNone(P.Pairing(self.p.store).check_cookie(f"zgps={cookie}"))

    def test_bad_cookies(self):
        _s, cookie = self.pair()
        did = cookie.split(".")[0]
        for c in ("", "zgps=", f"zgps={did}.faux", f"zgps={did}", "zgps=" + "a" * 200, f"zgps=inconnu.{cookie.split('.')[1]}"):
            self.assertIsNone(self.p.check_cookie(c), c)

    def test_refused_and_expired(self):
        state, cookie = self.pair(allow=False)
        self.assertEqual((state["etat"], cookie), ("refusee", None))
        inv = self.p.current_invite()
        _c, r = self.p.start("192.168.1.31", "", token=inv["token"])
        self.clock.t += P.REQ_TTL + 1
        self.assertFalse(self.p.decide(r["rid"], True))  # trop tard pour autoriser
        self.assertEqual(self.p.wait(r["rid"], r["secret"])[0]["etat"], "expiree")

    def test_wrong_secret_cannot_take_cookie(self):
        inv = self.p.current_invite()
        _c, r = self.p.start("192.168.1.32", "", token=inv["token"])
        self.p.decide(r["rid"], True)
        self.assertEqual(self.p.wait(r["rid"], "pas-le-bon")[0]["etat"], "inconnue")
        self.assertEqual(self.p.wait(r["rid"], r["secret"])[0]["etat"], "ok")

    def test_manual_code_and_rate_limit(self):
        inv = self.p.current_invite()
        wrong = "%06d" % ((int(inv["code"]) + 1) % 1000000)
        for _ in range(P.FAIL_MAX):
            self.assertEqual(self.p.start("192.168.1.40", "", code=wrong)[0], 403)
        code, r = self.p.start("192.168.1.40", "", code=inv["code"])
        self.assertEqual(code, 429)  # bloqué même avec le bon code
        self.assertEqual(self.p.start("192.168.1.41", "", code=inv["code"][:3] + " " + inv["code"][3:])[0], 200)  # autre appareil : accepté
        self.clock.t += P.FAIL_WINDOW + 1
        self.assertEqual(self.p.start("192.168.1.40", "", token=self.p.current_invite()["token"])[0], 200)

    def test_global_guessing_rotates_invite(self):
        inv = self.p.current_invite()
        for i in range(P.GLOBAL_FAIL_MAX):
            self.p.start(f"192.168.2.{i}", "", code="000000" if inv["code"] != "000000" else "111111")
        self.assertEqual(self.p.start("192.168.3.1", "", token=inv["token"])[0], 403)  # ancien jeton : plus valable
        self.assertNotEqual(self.p.current_invite()["token"], inv["token"])

    def test_invite_expiry_and_pending_cap(self):
        inv = self.p.current_invite()
        for i in range(P.MAX_PENDING):
            self.assertEqual(self.p.start(f"192.168.1.{50 + i}", "", token=inv["token"])[0], 200)
        self.assertEqual(self.p.start("192.168.1.60", "", token=inv["token"])[0], 429)
        self.clock.t += P.INVITE_TTL + 1
        self.assertEqual(self.p.start("192.168.1.61", "", token=inv["token"])[0], 403)

    def test_rename_cleans(self):
        _s, cookie = self.pair()
        did = cookie.split(".")[0]
        self.assertTrue(self.p.rename(did, '<b>Tablette</b> "cabine"'))
        self.assertEqual(self.p.snapshot()["devices"][0]["name"], "bTablette/b cabine")
        self.assertFalse(self.p.rename(did, "   "))
        self.assertFalse(self.p.rename("inconnu", "x"))


class TlsTest(unittest.TestCase):
    def test_certificates_load_and_renew(self):
        d = tempfile.mkdtemp()
        crt, key, ca = tlscert.ensure(d, ["192.168.1.20"])
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(crt, key)  # OpenSSL accepte certificat et clé
        cli = ssl.create_default_context(cafile=ca)
        self.assertTrue(cli.get_ca_certs())
        before = open(crt).read()
        self.assertEqual(tlscert.ensure(d, ["192.168.1.20"])[0], crt)
        self.assertEqual(open(crt).read(), before)  # rien à refaire
        tlscert.ensure(d, ["192.168.1.99"])  # nouvelle adresse : certificat du serveur refait, autorité gardée
        self.assertNotEqual(open(crt).read(), before)
        self.assertEqual(tlscert.fingerprint(ca), tlscert.fingerprint(os.path.join(d, "ca.crt")))


def lan_address():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


class ServerTest(unittest.TestCase):
    """bout en bout : serveur HTTPS, client par l'adresse du réseau local (comme un téléphone) et par 127.0.0.1 (le PC)."""
    scheme = "https"

    @classmethod
    def setUpClass(cls):
        import server
        cls.ip = lan_address()
        if not cls.ip or not P.is_local_client(cls.ip) or P.is_loopback(cls.ip):
            raise unittest.SkipTest("pas d'adresse de réseau local")
        cls.dir = tempfile.mkdtemp()
        maps = server.Maps({})
        cls.srv, cls.pairing = server.make_server(0, server.Demo(), maps, cls.dir)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.ca = os.path.join(cls.dir, "tls", "ca.crt")

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def req(self, method, path, host=None, body=None, headers=None, verify=True):
        ctx = ssl.create_default_context(cafile=self.ca) if verify else ssl._create_unverified_context()
        c = http.client.HTTPSConnection(host or self.ip, self.port, context=ctx, timeout=10)
        h = dict(headers or {})
        if body is not None:
            body = json.dumps(body)
            h.setdefault("Content-Type", "application/json")
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data

    def test_certificate_verifies_by_ip(self):
        r, _ = self.req("GET", "/p")  # vérification complète : chaîne + adresse IP dans le certificat
        self.assertEqual(r.status, 200)
        csp = r.getheader("Content-Security-Policy")
        self.assertIn("script-src 'nonce-", csp)
        self.assertEqual(r.getheader("X-Frame-Options"), "DENY")

    def test_phone_needs_pairing(self):
        r, _ = self.req("GET", "/")
        self.assertEqual((r.status, r.getheader("Location")), (302, "/p"))
        self.assertEqual(self.req("GET", "/state")[0].status, 401)
        self.assertEqual(self.req("GET", "/pc")[0].status, 403)
        self.assertEqual(self.req("GET", "/api/pc/status", headers={"X-ZGPS": "pc"})[0].status, 403)
        self.assertEqual(self.req("POST", "/api/pc/decide", body={"rid": "x", "allow": True}, headers={"X-ZGPS": "pc"})[0].status, 403)

    def test_secteurs_reserves_au_pc(self):
        """le zip des secteurs illisibles suit les mêmes règles que le reste de la page du PC."""
        self.assertEqual(self.req("GET", "/api/pc/secteurs", headers={"X-ZGPS": "pc"})[0].status, 403, "refusé depuis le réseau")
        self.assertEqual(self.req("GET", "/api/pc/secteurs", host="127.0.0.1", verify=False)[0].status, 403, "en-tête exigé")
        r, _d = self.req("GET", "/api/pc/secteurs", host="127.0.0.1", headers={"X-ZGPS": "pc"}, verify=False)
        self.assertEqual(r.status, 404, "aucune carte construite : rien à enregistrer")

    def test_admin_needs_header_and_loopback(self):
        self.assertEqual(self.req("GET", "/api/pc/status", host="127.0.0.1", verify=False)[0].status, 403)
        r, data = self.req("GET", "/api/pc/status", host="127.0.0.1", headers={"X-ZGPS": "pc"}, verify=False)
        self.assertEqual(r.status, 200)
        st = json.loads(data)
        self.assertTrue(st["invite"]["url"].startswith(self.scheme + "://"))
        self.assertIn("<svg", st["invite"]["qr"])
        self.assertNotIn("token", json.dumps(st["invite"]).replace(st["invite"]["qr"], ""))  # jeton seulement dans le QR

    def test_dns_rebinding_refused(self):
        self.assertEqual(self.req("GET", "/p", headers={"Host": "attaque.example.com"}, verify=False)[0].status, 400)

    def test_plain_http_redirects(self):
        c = http.client.HTTPConnection(self.ip, self.port, timeout=5)
        c.request("GET", "/p")
        r = c.getresponse()
        self.assertEqual(r.status, 301)
        self.assertEqual(r.getheader("Location"), f"https://{self.ip}:{self.port}/p")

    def test_pair_end_to_end(self):
        inv = self.pairing.current_invite()
        r, data = self.req("POST", "/api/pair", body={"t": inv["token"]}, headers={"User-Agent": "iPhone Safari/605"})
        self.assertEqual(r.status, 200)
        j = json.loads(data)
        _r, st = self.req("GET", "/api/pc/status", host="127.0.0.1", headers={"X-ZGPS": "pc"}, verify=False)
        pend = json.loads(st)["pending"]
        self.assertEqual([p["confirm"] for p in pend if p["rid"] == j["rid"]], [j["confirm"]])  # même code sur le PC et le téléphone
        self.assertEqual(self.req("POST", "/api/pc/decide", host="127.0.0.1", body={"rid": j["rid"], "allow": True}, headers={"X-ZGPS": "pc"}, verify=False)[0].status, 200)
        r, data = self.req("POST", "/api/pair/wait", body={"rid": j["rid"], "secret": j["secret"]})
        self.assertEqual(json.loads(data)["etat"], "ok")
        cookie = r.getheader("Set-Cookie")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        val = cookie.split(";")[0]
        r, data = self.req("GET", "/state", headers={"Cookie": val})
        self.assertEqual(r.status, 200)
        r, html = self.req("GET", "/", headers={"Cookie": val})
        self.assertEqual(r.status, 200)
        nonce = r.getheader("Content-Security-Policy").split("'nonce-")[1].split("'")[0]
        self.assertIn(f'<script nonce="{nonce}">'.encode(), html)
        self.assertNotIn(b"<script>", html)
        self.assertIn(b'<html data-choix="auto" lang="fr">', html)
        r, html = self.req("GET", "/", headers={"Cookie": val, "Accept-Language": "en-GB,en;q=0.9"})
        self.assertIn(b'<html data-choix="auto" lang="en">', html)
        self.assertIn("Connecting…".encode(), html)

    def test_body_limits(self):
        self.assertEqual(self.req("POST", "/api/pair", body={"t": "x" * 5000})[0].status, 400)
        self.assertEqual(self.req("POST", "/api/pair", body={}, headers={"Content-Type": "text/plain"})[0].status, 400)


class HttpTest(ServerTest):
    """mode livré : les mêmes essais en HTTP simple par l'adresse du réseau local (sans site, sans certificat)."""
    scheme = "http"
    test_certificate_verifies_by_ip = test_plain_http_redirects = None

    @classmethod
    def setUpClass(cls):
        import server
        make = server.make_server
        server.make_server = lambda *a, **k: make(*a, **{**k, "tls": False})
        try:
            super().setUpClass()
        finally:
            server.make_server = make

    def req(self, method, path, host=None, body=None, headers=None, verify=True):
        c = http.client.HTTPConnection(host or self.ip, self.port, timeout=10)
        h = dict(headers or {})
        if body is not None:
            body = json.dumps(body)
            h.setdefault("Content-Type", "application/json")
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data


class NoGameTest(unittest.TestCase):
    """jeu fermé : la télémétrie renvoie None ; la page du PC et /state répondent quand même."""

    def test_status_without_game(self):
        import server

        class NoGame:
            def read(self):
                return None

        srv, _p = server.make_server(0, NoGame(), server.Maps({}), tempfile.mkdtemp(), bind="127.0.0.1")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            ctx = ssl._create_unverified_context()
            for path in ("/api/pc/status", "/state"):
                c = http.client.HTTPSConnection("127.0.0.1", srv.server_address[1], context=ctx, timeout=10)
                c.request("GET", path, headers={"X-ZGPS": "pc"})
                r = c.getresponse()
                body = json.loads(r.read())
                self.assertEqual(r.status, 200, path)
                if path == "/state":
                    self.assertFalse(body["ok"])
                else:
                    self.assertFalse(body["telemetrie"])
        finally:
            srv.shutdown()
            srv.server_close()


class JeuLanceTest(unittest.TestCase):
    """deux jeux installés : la carte suit celui qui tourne (0.7.0 : jamais reconnu sur un Windows en français)."""

    def test_deux_cartes(self):
        import server
        self.addCleanup(setattr, server, "programmes", server.programmes)
        with tempfile.TemporaryDirectory() as d:
            paths = {}
            for g in ("ets2", "ats"):
                paths[g] = os.path.join(d, g)
                open(paths[g], "w").close()
            for noms, attendu in (({"amtrucks.exe", "café.exe"}, "ats"), ({"eurotrucks2.exe"}, "ets2"), ({"explorer.exe"}, None)):
                server.programmes = lambda noms=noms: noms
                self.assertEqual(server.Maps(paths).running(), attendu)

            def rate():
                raise OSError("refusé")
            m = server.Maps(paths)
            m.game, server.programmes = "ats", rate
            self.assertEqual(m.running(), "ats", "liste illisible : dernier jeu connu gardé")


class AffichageTest(unittest.TestCase):
    """choix d'affichage faits sur la page du PC."""


    def test_garde_et_controle(self):
        import server
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "donnees", "affichage.json")
            a = server.Affichage(p)
            self.assertIn("gas", a.genres)
            self.assertIn("village", a.genres)
            self.assertEqual(len(a.genres), 17)
            self.assertTrue(a.regler({"masques": ["gas", "inconnu", 3], "vue": "carte"}))
            # sans les clés ajoutées après coup (fichier d'une version antérieure, ou page du PC ancienne) : les défauts
            self.assertEqual(server.Affichage(p).d, {"masques": ["gas"], "vue": "carte", "unites": "jeu",
                                                     "texte": "normal", "theme": "sombre", "voix": False, "langue": "auto"})
            self.assertTrue(a.regler({"masques": [], "vue": "carte", "unites": "monde"}))
            self.assertEqual(server.Affichage(p).d["unites"], "monde")
            self.assertTrue(a.regler({"masques": [], "vue": "carte", "unites": "x"}))
            self.assertEqual(a.d["unites"], "jeu")
            # taille de l'écriture, thème et voix : valeurs contrôlées une à une, chacune retombe sur son défaut
            self.assertTrue(a.regler({"masques": [], "vue": "carte", "texte": "grand", "theme": "clair", "voix": 1}))
            self.assertEqual(server.Affichage(p).d["texte"], "grand")
            self.assertEqual(server.Affichage(p).d["theme"], "clair")
            self.assertIs(server.Affichage(p).d["voix"], True)
            self.assertTrue(a.regler({"masques": [], "vue": "carte", "texte": "x", "theme": "x"}))
            self.assertEqual((a.d["texte"], a.d["theme"], a.d["voix"]), ("normal", "sombre", False))
            for mauvais in ({}, {"masques": "gas", "vue": "carte"}, {"masques": [], "vue": "x"}, []):
                self.assertFalse(a.regler(mauvais))
            self.assertEqual(a.d["vue"], "carte")
            with open(p, "w") as f:
                f.write("abîmé")
            self.assertEqual(server.Affichage(p).d["vue"], "guidage")


if __name__ == "__main__":
    unittest.main()
