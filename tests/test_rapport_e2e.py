"""Bouton « Signaler un problème » : essai bout en bout par les vraies routes HTTP.

Serveur ZGPS en démo d'un côté, faux point d'entrée de l'autre : on vérifie que le GPS rassemble
seul ce qu'il faut, qu'il tient sous la limite d'envoi, et qu'un point d'entrée injoignable ne
l'empêche jamais de guider (le rapport est alors rendu pour être enregistré).
"""
import json, os, sys, tempfile, threading, time, http.server, http.client

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app'))
import server, rapport  # noqa: E402

recu = {}


class Entree(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0)
        recu['corps'] = json.loads(self.rfile.read(n).decode())
        r = json.dumps({'ok': True, 'id': 'essai42'}).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(r))); self.end_headers(); self.wfile.write(r)

    def log_message(self, *a):
        pass


e = http.server.HTTPServer(('127.0.0.1', 0), Entree)
threading.Thread(target=e.serve_forever, daemon=True).start()
rapport.URL = 'http://127.0.0.1:%d/api/gps' % e.server_address[1]

tmp = tempfile.mkdtemp()
a = server.parse_args(['--demo', '--http', '--port', '0', '--data', tmp])
source, maps = server.build(a)
srv, _ = server.make_server(0, source, maps, tmp, bind='127.0.0.1', tls=False)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
print('ZGPS de démo sur', port)


def req(method, path, body=None):
    c = http.client.HTTPConnection('127.0.0.1', port, timeout=60)   # le GPS peut attendre le délai d'envoi
    h = {'X-ZGPS': 'pc'}
    if body is not None:
        h['Content-Type'] = 'application/json'
    c.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=h)
    r = c.getresponse()
    return r.status, json.loads(r.read().decode() or '{}')


def ok(c, m):
    print(('OK   ' if c else 'ÉCHEC'), m)
    assert c, m


# le téléphone lit l'état : c'est ce qui remplit le tampon
for _ in range(8):
    s, _m = req('GET', '/state')
    time.sleep(0.7)
ok(s == 200, "l'état se lit")

s, r = req('POST', '/api/pc/rapport', {'description': ''})
ok(s == 400, "rapport sans description refusé")

s, r = req('POST', '/api/pc/rapport', {'description': 'il me fait tourner à droite dans une route barrée'})
ok(s == 200 and r.get('ok') and r.get('id') == 'essai42', "rapport envoyé, identifiant rendu")
c = recu['corps']
ok(c['description'].startswith('il me fait') and c['appli'] == 'zgps', "le point d'entrée reçoit description et version")
ok('diagnostic' in c and c['diagnostic'], "le diagnostic est joint sans que le joueur le fasse")
ok(len(c['tampon']) >= 3, "les dernières minutes de guidage sont jointes (%d instantanés)" % len(c['tampon']))
ok(rapport.poids(c) < 2_000_000, "le rapport tient sous la limite du point d'entrée (%d Ko)" % (rapport.poids(c) // 1024))

# enregistrement local : rien n'est envoyé
recu.clear()
s, r = req('POST', '/api/pc/rapport', {'description': 'pareil', 'sans_envoi': True})
ok(s == 200 and r.get('ok') and r.get('rapport') and not recu, "« enregistrer » rend le rapport sans rien envoyer")

# point d'entrée injoignable : le rapport revient pour être enregistré à la main
e.shutdown()
e.server_close()   # fermer l'écoute aussi : sinon la connexion est acceptée et le GPS attend son délai
s, r = req('POST', '/api/pc/rapport', {'description': 'sans internet'})
ok(s == 200 and r.get('ok') is False and r.get('rapport'), "envoi impossible : le rapport est rendu, le GPS continue")
s, _m = req('GET', '/state')
ok(s == 200, "le GPS marche toujours après un envoi raté")
print('tout bon')
