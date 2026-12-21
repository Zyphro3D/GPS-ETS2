"""Rapport de bug ZGPS : tampon des dernières minutes, contenu du rapport, allègement et envoi.

Le point d'entrée réel n'est jamais appelé ici : un petit serveur local tient sa place.
"""
import json, os, sys, threading, time, http.server

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'app'))
import gps, rapport  # noqa: E402


def ok(c, m):
    print(('OK   ' if c else 'ÉCHEC'), m)
    assert c, m


# ---- tampon
T = rapport.Tampon()
t0 = time.time()
for i in range(40):
    T.ajoute({"ok": True, "car": [100.0 + i, 200.0], "heading": 1.0, "speed": 50, "limit": 50,
              "state": "guiding", "next": {"type": "right", "at": 87.0, "name": "B 12", "inutile": 1},
              "dist_next": 87.0, "remaining": 4000, "scale": 3.0,
              "job": {"dst_company": "Exomar", "dst_city": "München", "cargo": "Bouteur", "autre": 1}},
             t=t0 + i * 2.0)
ok(len(T.points) == 40, "un instantané par passage espacé")
T.ajoute({"ok": True, "car": [1.0, 2.0]}, t=t0 + 39 * 2.0 + 0.1)
ok(len(T.points) == 40, "deux états trop rapprochés ne font qu'un instantané")
T.ajoute({"ok": False}, t=t0 + 100000)
ok(len(T.points) == 40, "un état sans position n'entre pas dans le tampon")
ok(set(T.points[0]["next"]) <= {"type", "at", "name", "angle", "exit"}, "la manœuvre est réduite aux champs utiles")
ok(set(T.points[0]["job"]) == {"dst_company", "dst_city", "cargo"}, "la mission est réduite aux champs utiles")
ex = T.extrait(t=t0 + 39 * 2.0)
ok(ex[-1]["t"] == 0.0 and ex[0]["t"] < 0, "les temps de l'extrait sont relatifs à l'envoi")
vieux = rapport.Tampon()
vieux.ajoute({"ok": True, "car": [0.0, 0.0]}, t=t0)
vieux.ajoute({"ok": True, "car": [1.0, 1.0]}, t=t0 + rapport.TAMPON_S + 10)
ok(len(vieux.points) == 1, "au-delà de TAMPON_S, les vieux instantanés sortent")

# ---- réseau joint : petit graphe à la main
data = {"nodes": [0.0, 0.0, 100.0, 0.0, 100.0, 100.0, 5000.0, 5000.0],
        "names": ["B 12"], "classes": ["motorway", "residential"],
        "edges": [0, 1, 100.0, 0, 1, 0,
                  1, 2, 100.0, -1, 1, 1,
                  2, 3, 7000.0, -1, 0, 4],
        "places": []}


class FauxRouter:
    def __init__(self):
        self.g = gps.Graph(data)
        self.guide = gps.Guide()


R = FauxRouter()
res = rapport.reseau(R, 50.0, 10.0, r=300.0)
ok(res["centre"] == [50.0, 10.0] and len(res["nodes"]) >= 6, "le réseau autour du point est joint")
par_k = {e[0]: dict(zip(res["champs"], e)) for e in res["edges"]}
ok(par_k[0]["nom"] == "B 12" and par_k[0]["classe"] == "residential"
   and par_k[2]["classe"] == "motorway", "nom et classe des tronçons sont lisibles")
ok(par_k[1]["drapeaux"] == 1 and par_k[2]["drapeaux"] == 4,
   "sens unique (1) et hors trafic du jeu (4) sont conservés : ce sont eux qui expliquent un mauvais virage")
ok(all(e[0] is not None for e in res["edges"]), "chaque tronçon porte son numéro")

# ---- rapport complet
corps = rapport.construire("il me fait tourner dans une route barrée", {}, "DIAGNOSTIC", T, R, jeu="ets2")
ok(corps["appli"] == "zgps" and corps["jeu"] == "ets2" and corps["diagnostic"] == "DIAGNOSTIC", "entête du rapport")
ok(corps["description"].startswith("il me fait"), "description reprise")
ok(len(corps["tampon"]) == 40 and corps["reseau"] is not None, "tampon et réseau joints")
ok(corps["itineraire"] is None, "sans guidage en cours, pas d'itinéraire")
long = rapport.construire("x" * (rapport.DESCRIPTION_MAX + 100), {}, "D", T, R)
ok(len(long["description"]) == rapport.DESCRIPTION_MAX, "description tronquée")

# ---- allègement
gros = rapport.construire("pareil", {}, "D" * 1000, T, R)
gros["reseau"]["edges"] = gros["reseau"]["edges"] * 400
avant = rapport.poids(gros)
rapport.alleger(gros, 20000)
ok(rapport.poids(gros) <= 20000 < avant, "un rapport trop gros est allégé sous la limite")

# ---- envoi : serveur local à la place du point d'entrée
recu = {}


class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0)
        recu['corps'] = json.loads(self.rfile.read(n).decode())
        rep = json.dumps({'ok': True, 'id': 'abc123'}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(rep)))
        self.end_headers()
        self.wfile.write(rep)

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(('127.0.0.1', 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = 'http://127.0.0.1:%d/api/gps' % srv.server_address[1]
bon, info = rapport.envoyer(corps, url=url, timeout=10)
ok(bon and info == 'abc123', "envoi accepté : l'identifiant du rapport revient")
ok(recu['corps']['description'].startswith('il me fait'), "le point d'entrée reçoit bien le rapport")
srv.shutdown()
bon, info = rapport.envoyer(corps, url=url, timeout=2)
ok(not bon and info, "point d'entrée injoignable : échec rendu proprement, sans exception")
print('tout bon')
