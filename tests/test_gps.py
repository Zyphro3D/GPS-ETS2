"""Moteur du GPS : itinéraire, sens uniques, gauche/droite dans le repère du jeu, rond-point, suivi et recalcul."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'app'))
import gps


def ok(c, m):
    print(('OK   ' if c else 'ÉCHEC'), m)
    assert c, m


def graph(nodes, edges, names=('Route A', 'Route B', 'Route C')):
    return gps.Graph(dict(nodes=[c for p in nodes for c in p], names=list(names), edges=[c for e in edges for c in e]))


# repère du jeu : avant = (-sin cap, cos cap), droite = (-cos cap, -sin cap) ; cap 0 → avant (0, 1), droite (-1, 0)
ok(gps.maneuver(gps.turn_angle((0, 1), (-1, 0))) == 'right', 'repère du jeu : vers -x en allant vers +z = à droite')
ok(gps.maneuver(gps.turn_angle((0, 1), (1, 0))) == 'left', 'et vers +x = à gauche')
ok(gps.maneuver(gps.turn_angle((0, 1), (0.2, 1))) == 'straight', 'petit écart : tout droit')

# carrefour en T : 0 (0,0) → 1 (0,200) ; à droite 2 (-200,200), à gauche 3 (200,200)
T = graph([(0, 0), (0, 200), (-200, 200), (200, 200)],
          [[0, 1, 200, 0, 1, 0], [1, 2, 200, 1, 1, 0], [1, 3, 200, 2, 1, 0]])
r = T.route((0, 10), (-150, 200))
st = T.instructions(r)
ok(r and st[0]['kind'] == 'right' and st[0]['name'] == 'Route B' and round(st[0]['at']) == 190, 'T : à droite sur Route B dans 190 m (%s)' % st[:1])
ok(st[-1]['kind'] == 'arrive' and round(r['length']) == 340, 'T : arrivée, 340 m')

# sens unique : 1 → 3 interdit dans l'autre sens ; on ne peut pas aller de 3 vers 1
O = graph([(0, 0), (0, 200), (200, 200)], [[0, 1, 200, 0, 1, 0], [1, 2, 200, 1, 1, 1]])
ok(O.route((0, 10), (150, 200)) is not None, 'sens unique : dans le bon sens, itinéraire')
ok(O.route((180, 200), (0, 10), direction=(-1, 0)) is None, 'sens unique : à contresens, pas d\'itinéraire')

# tronçon hors du trafic du jeu (flag 4) évité si un détour raisonnable existe
D = graph([(0, 0), (0, 300), (100, 0), (100, 300), (0, -100), (0, 400)],
          [[0, 1, 300, 0, 1, 4], [0, 2, 100, 1, 1, 0], [2, 3, 300, 1, 1, 0], [3, 1, 100, 2, 1, 0],
           [4, 0, 100, 0, 1, 0], [1, 5, 100, 0, 1, 0]])
r = D.route((0, -90), (0, 390))
ok(r and 0 not in r['edges'], 'tronçon hors du jeu évité (coût × 4) : %s' % (r and r['edges']))

# rond-point : entrée par le sud, carré de 4 sommets parcouru dans le sens des tronçons, sorties en chaque coin
R = graph([(0, -200), (0, -20), (-20, 0), (0, 20), (20, 0), (-200, 0), (0, 200), (200, 0)],
          [[0, 1, 180, 0, 1, 0],
           [1, 2, 28, 1, 1, 3], [2, 3, 28, 1, 1, 3], [3, 4, 28, 1, 1, 3], [4, 1, 28, 1, 1, 3],
           [2, 5, 180, 2, 1, 0], [3, 6, 180, 2, 1, 0], [4, 7, 180, 2, 1, 0]],
          names=('Sud', 'Rond-point', 'Sortie'))
st = R.instructions(R.route((0, -190), (0, 190)))
ok(st[0]['kind'] == 'roundabout' and st[0]['exit'] == 2, 'rond-point : 2e sortie (%s)' % st[0])
st = R.instructions(R.route((0, -190), (-190, 0)))
ok(st[0]['kind'] == 'roundabout' and st[0]['exit'] == 1, 'rond-point : 1re sortie (%s)' % st[0])

# même route qui change de nom dans un village : pas d'annonce
V = graph([(0, 0), (0, 200), (0, 400), (100, 200)],
          [[0, 1, 200, 0, 1, 0], [1, 2, 200, 1, 1, 0], [1, 3, 100, 2, 1, 0]],
          names=('B 257', 'B 257 (Hauptstraße)', 'K 1'))
st = V.instructions(V.route((0, 10), (0, 390)))
ok([m['kind'] for m in st] == ['arrive'], 'même route, autre nom de rue : rien à annoncer (%s)' % st)

# navigateur : guidage, distance à l'instruction, recalcul après 3 s hors route, arrivée
nav = gps.Navigator(T, (-150, 200))
s = nav.update(0, 10, 0.0)
ok(s['state'] == 'guiding' and s['next']['kind'] == 'right' and s['dist_next'] == 190 and s['remaining'] == 340, 'navigateur : %s' % s)
s = nav.update(0, 100, 1.0)
ok(s['dist_next'] == 100 and s['remaining'] == 250, 'navigateur : distances qui baissent')
s = nav.update(100, 150, 2.0)
ok(s['state'] == 'off_route', 'hors route : signalé avant recalcul')
s = nav.update(150, 200, 5.5)
ok(s['state'] == 'rerouted' and nav.reroutes == 1, 'hors route 3 s : recalcul (%s)' % s.get('state'))
s = nav.update(-140, 200, 8.0)
ok(s['state'] == 'arrived', 'arrivée')

# guidage : seulement vers la mission RP (pour une balade, le GPS du jeu)
G = gps.Guide()
ok(G.update(T, 0, 10, 0.0) is None, 'guide : rien sans mission')
s = G.update(T, 0, 20, 1.0, mission=dict(name='Livraison', x=150, z=200))
ok(s['to'] == 'Livraison' and s['mission'] and s['next']['kind'] == 'left', 'guide : vers la mission')
s = G.update(T, 0, 20, 1.5, mission=dict(name='Client', x=-150, z=200))
ok(s['to'] == 'Client' and s['next']['kind'] == 'right', 'guide : nouvelle étape de mission = nouvel itinéraire')
ok(G.update(T, 0, 30, 2.0) is None and G.view() is None, 'guide : mission finie, plus de guidage')
print('tests du GPS terminés')

# voix : 500 m puis 150 m avant la manœuvre, une seule fois chacune, sans nom de rue ; arrivée, recalcul, hors réseau
A = gps.Announcer()
right = dict(at=1000.0, kind='right', exit=None, name='B 258', angle=90)
rb = dict(at=1080.0, kind='roundabout', exit=2, name='L 90', angle=None)
g = lambda d, after=None: dict(state='guiding', next=right, after=after, dist_next=d, to='Adenau', mission=False)
ok(A(g(800)) is None, 'loin : rien')
ok(A(g(490)) == 'Dans 500 mètres, tourne à droite.', 'vers 500 m : annonce')
ok(A(g(470)) is None, 'même annonce : dite une fois (état lu par la page et l’overlay)')
ok(A(g(140, rb)) == 'Dans 150 mètres, tourne à droite, puis au rond-point, prends la sortie 2.', 'vers 150 m : annonce + manœuvre collée')
ok('B 258' not in 'Dans 150 mètres, tourne à droite.', 'pas de nom de rue')
ok(A(g(100)) is None, 'annonce proche dite une fois')
B = gps.Announcer()
ok(B(g(200)) is None and B(g(140)) == 'Dans 150 mètres, tourne à droite.', 'découverte à 200 m : seule l’annonce proche')
ok(B(dict(state='rerouted', next=right, after=None, dist_next=600, to='Adenau', mission=False)) == 'Nouvel itinéraire.', 'recalcul annoncé')
ok(B(g(480)) == 'Dans 500 mètres, tourne à droite.', 'après recalcul : annonces de nouveau')
ok(B(dict(state='arrived', to='Adenau', mission=False)) == 'Tu es arrivé.' and B(dict(state='arrived', to='Adenau', mission=False)) is None, 'arrivée une fois')
ok(B(dict(state='no_route', to='Ailleurs', mission=False)) == 'Destination hors réseau.', 'hors réseau, nouvelle cible')
ok(B(None) is None and B.done == set(), 'plus de guidage : remis à zéro')

# annonces choisies par le joueur (réglage gps_voice)
D, o = gps.Announcer(), dict(far=False, then=False, reroute=False, cont=True)
ok(D(g(3000), None, o) == 'Continue tout droit.' and D(g(2900), None, o) is None, '« continue » coché : dit une fois, loin de la manœuvre')
ok(D(g(490), None, o) is None, '500 m décoché : rien')
ok(D(g(140, rb), None, o) == 'Dans 150 mètres, tourne à droite.', '150 m sans « puis »')
ok(D(dict(state='rerouted', next=right, after=None, dist_next=600, to='Adenau', mission=False), None, o) is None, 'recalcul décoché : silence')
ok(gps.voice_opts({'far': 'oui', 'x': True}) == {k: v[1] for k, v in gps.VOICE.items()}, 'réglage douteux : valeurs par défaut')

# trajet réel sur le T (montée vers le carrefour, à droite) : annonces dans l'ordre
T2 = graph([(0, 0), (0, 700), (-300, 700)], [[0, 1, 700, 0, 1, 0], [1, 2, 300, 1, 1, 0]])
G, C, said = gps.Guide(), gps.Announcer(), []
for i, zz in enumerate(range(0, 700, 10)):
    s_ = C(G.update(T2, 0, zz, i * 0.5, mission=dict(name='Ici', x=-290, z=700)))
    if s_:
        said.append(s_)
for i, xx in enumerate(range(0, -300, -10)):
    s_ = C(G.update(T2, xx, 700, 100 + i * 0.5, mission=dict(name='Ici', x=-290, z=700)))
    if s_:
        said.append(s_)
ok(said == ['Dans 500 mètres, tourne à droite.', 'Dans 150 mètres, tourne à droite.', 'Tu es arrivé.'], 'trajet : 500 m, 150 m, arrivée — %s' % said)

G2 = gps.Guide()
ok(G2.view() is None, 'pas de guidage : pas de tracé')
G2.update(T2, 0, 0, 0.0, mission=dict(name='Ici', x=-290, z=700))
v = G2.view()
ok(v and v['to'] == 'Ici' and v['points'][0] == [0, 0] and v['goal'] == [-290, 700], 'tracé : points et destination — %s' % v)

# demi-tour : route droite 0 (0,0) — 1 (0,2000) ; destination derrière la voiture
D2 = graph([(0, 0), (0, 2000)], [[0, 1, 2000, 0, 1, 0]])
r = D2.route((0, 1000), (0, 200), direction=(0, 1))
ok(r and r['uturn'], 'destination derrière, en roulant vers l’avant : demi-tour annoncé')
r = D2.route((0, 1000), (0, 1800), direction=(0, 1))
ok(r and not r['uturn'], 'destination devant : pas de demi-tour')
N2, said = gps.Navigator(D2, (0, 200)), []
A2 = gps.Announcer()
for i, zz in enumerate(range(1000, 1070, 10)):
    st = N2.update(0, zz, float(i))
    said.append(A2(st))
ok('Fais demi-tour dès que possible.' in said, 'départ en arrière : « fais demi-tour » dit (%s)' % said)
# contresens : itinéraire vers l'avant, la voiture recule le long du tracé
N3, A3, said = gps.Navigator(D2, (0, 1900)), gps.Announcer(), []
for i, zz in enumerate([100, 110, 120, 130] + list(range(125, 0, -10))):
    st = N3.update(0, zz, float(i))
    said.append((st['state'], A3(st)))
ok(any(s == 'wrong_way' for s, _ in said), 'contresens sur l’itinéraire détecté')
ok(any(t == 'Fais demi-tour dès que possible.' for _, t in said), 'contresens : demi-tour demandé à la voix')
ok(any(s == 'rerouted' for s, _ in said), 'contresens qui dure : nouvel itinéraire depuis la marche réelle')
print('tests du demi-tour terminés')

# ---- mode camion (ETS2/ATS) : semi avec remorque, pas de demi-tour, la marche arrière n'est pas un contresens ----
# route droite le long de z, de -2000 à 2000 ; bretelle en x=0 vers le but au sud (z=-2000) ; le camion à z=0 regarde le nord (+z, cap 0)
L = graph([(0, -2000), (0, 0), (0, 2000), (300, 2000), (300, -2000)], [(0, 1, 2000, 0, 0, 0), (1, 2, 2000, 0, 0, 0), (2, 3, 300, 1, 0, 0), (3, 4, 4000, 1, 0, 0), (4, 0, 300, 1, 0, 0)])
car = gps.Navigator(L, (0, -1900))
st = car.update(0, 10, 0.0, heading=0.0)
ok(st['next']['kind'] == 'uturn', 'voiture tournée vers le nord, but au sud : demi-tour demandé (comportement AC EVO)')
tr = gps.Navigator(L, (0, -1900), truck=True)
st = tr.update(0, 10, 0.0, heading=0.0)
ok(st['next']['kind'] != 'uturn' and tr.route['length'] > 6000, 'camion : itinéraire vers l\'avant par la boucle, sans demi-tour')
z = 10.0
for i in range(30):                                  # marche arrière de 60 m (manœuvre) : cap nord, recule vers le sud
    z -= 2.5
    st = tr.update(0, z, 1.0 + i * 0.5, heading=0.0)
ok(st['state'] not in ('wrong_way', 'rerouted'), 'camion en marche arrière : pas de contresens')
D = graph([(0, 0), (0, 1000), (0, 2000), (-500, 1000)], [(0, 1, 1000, 0, 0, 0), (1, 2, 1000, 0, 0, 0), (1, 3, 500, 1, 0, 0)])
r = D.route((0, 1500), (-400, 1000), (0, 1), gps.TRUCK_UTURN_M, gps.TRUCK_UTURN_M)
ok(r is not None and r['length'] > 0, 'seule issue derrière : itinéraire trouvé malgré la pénalité')
print('tests du mode camion terminés')

# route barrée (flag 16, « GPS avoid » du jeu) : contournée même par un détour bien plus de 4 fois plus long, prise si c'est la seule issue
D = graph([(0, 0), (0, 100), (2000, 0), (2000, 100), (0, -100), (0, 200)],
          [[0, 1, 100, 0, 1, 16], [0, 2, 2000, 1, 1, 0], [2, 3, 100, 1, 1, 0], [3, 1, 2000, 2, 1, 0],
           [4, 0, 100, 0, 1, 0], [1, 5, 100, 0, 1, 0]])
r = D.route((0, -90), (0, 190), (0, 1), gps.TRUCK_UTURN_M, gps.TRUCK_UTURN_M)
ok(r and 0 not in r['edges'], 'route barrée contournée par un détour de 4 km : %s' % (r and r['edges']))
S = graph([(0, 0), (0, 100), (0, 200)], [[0, 1, 100, 0, 1, 0], [1, 2, 100, 0, 1, 16]])
r = S.route((0, 10), (0, 190))
ok(r and round(r['length']) == 180, 'route barrée, seule issue : prise, longueur annoncée sans la pénalité')
