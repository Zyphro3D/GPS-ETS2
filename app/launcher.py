"""Lanceur du GPS Zyphro pour ETS2 / ATS (Windows).

Lancé par ZGPS.exe (option --fenetre) ou à la main (console, essais) :
1. lance le serveur tout de suite, en HTTP sur le réseau local : le téléphone ouvre l'adresse du PC par le Wi-Fi (QR code), sans site ni
   internet ni certificat. Seuls les appareils autorisés sur ce PC (pairing.py) reçoivent quelque chose ;
   avec --fenetre, écrit « ZGPS-PRET <port> » sur la sortie standard (lue par ZGPS.exe) puis journalise dans donnees\\journal.txt ;
2. trouve les jeux dans les bibliothèques Steam (registre + libraryfolders.vdf) et pose ou met à jour le plugin zgps_ets2.dll ;
3. construit en arrière-plan la carte de chaque jeu au premier lancement (lecture seule des archives .scs), puis seulement quand le jeu
   a été mis à jour ou que ses mods de carte ont changé (mods.py) ; la page du PC montre l'avancement.
4. cherche une nouvelle version sur GitHub (update.py) ; elle n'est installée que sur un clic.
Les cartes sont rangées dans le dossier cartes\\ du GPS (rien n'est écrit ailleurs que le plugin).
--https : même chose avec l'autorité locale (tlscert.py) ; le téléphone affiche alors une alerte de certificat.
"""
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser

import diagnostic
import langue
from version import VERSION

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PLUGIN = os.path.join(ROOT, "plugin", "zgps_ets2.dll")
DATA = os.path.join(ROOT, "cartes")  # à côté du GPS : rien dans le profil, tout part avec le dossier
diagnostic.CARTES = DATA             # le fichier de diagnostic et les journaux vivent là
PORT = 9765  # pas 8765 : ZCoach écoute sur 127.0.0.1:8765, et VS Code renvoie des ports 87xx en local (constaté le 11/12/2026)
PORTS = range(PORT, PORT + 20)


def port_free(port, bind="127.0.0.1"):
    """libre si personne ne répond en local ET si l'on peut l'ouvrir sur l'adresse d'écoute (Windows : un programme sur 127.0.0.1:port
    prendrait les requêtes locales même si notre écoute sur 0.0.0.0 réussit)."""
    import socket
    with socket.socket() as c:
        c.settimeout(0.3)
        if c.connect_ex(("127.0.0.1", port)) == 0:
            return False
    try:
        with socket.socket() as s:
            s.bind((bind, port))
        return True
    except OSError:
        return False


def choose_port(bind="127.0.0.1"):
    """port gardé d'une fois sur l'autre (les téléphones gardent la même adresse) ; un autre seulement si celui-ci est pris."""
    if os.environ.get("ZGPS_PORT"):  # essai à côté d'un GPS déjà lancé
        return int(os.environ["ZGPS_PORT"])
    keep = os.path.join(ROOT, "donnees", "port.txt")
    try:
        old = int(open(keep).read().strip())
    except (OSError, ValueError):
        old = None
    for p in ([old] if old in PORTS else []) + list(PORTS):
        if port_free(p, bind):
            if p != old:
                os.makedirs(os.path.dirname(keep), exist_ok=True)
                open(keep, "w").write(str(p))
            return p
    return PORT
MAP_FORMAT = 10  # à monter quand build_map change ce qu'il écrit : la carte est refaite chez le joueur
GAMES = {"ets2": ("Euro Truck Simulator 2", "eurotrucks2.exe"), "ats": ("American Truck Simulator", "amtrucks.exe")}


def steam_libraries():
    """dossiers steamapps de toutes les bibliothèques Steam."""
    roots = []
    try:
        import winreg
        for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                          (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    for name in ("SteamPath", "InstallPath"):
                        try:
                            roots.append(winreg.QueryValueEx(k, name)[0])
                        except OSError:
                            pass
            except OSError:
                pass
    except ImportError:
        pass
    roots.append(r"C:\Program Files (x86)\Steam")
    libs = []
    for r in roots:
        vdf = os.path.join(r, "steamapps", "libraryfolders.vdf")
        try:
            with open(vdf, encoding="utf-8", errors="replace") as f:
                libs += [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', f.read())]
        except OSError:
            pass
        libs.append(r)
    seen, out = set(), []
    for lib in libs:
        sa = os.path.normcase(os.path.normpath(os.path.join(lib, "steamapps")))
        if sa not in seen and os.path.isdir(sa):
            seen.add(sa)
            out.append(sa)
    return out


def find_games():
    found = {}
    for sa in steam_libraries():
        for g, (folder, exe) in GAMES.items():
            d = os.path.join(sa, "common", folder)
            if g not in found and os.path.exists(os.path.join(d, "bin", "win_x64", exe)):
                found[g] = d
    return found


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def install_plugin(game_dir, name):
    dst_dir = os.path.join(game_dir, "bin", "win_x64", "plugins")
    dst = os.path.join(dst_dir, "zgps_ets2.dll")
    """état pour la page du PC : « a_jour », « installe » (accepter « SDK features » au prochain lancement du jeu) ou « verrouille »."""
    if os.path.exists(dst) and sha(dst) == sha(PLUGIN):
        print(f"  plugin : déjà à jour")
        return "a_jour"
    try:
        os.makedirs(dst_dir, exist_ok=True)
        shutil.copyfile(PLUGIN, dst)
        print(f"  plugin : installé ({dst})")
        print(f"  -> au prochain lancement de {name}, accepter la fenêtre « SDK features » (OK).")
        return "installe"
    except OSError as e:
        print(f"  plugin : copie impossible ({e}).")
        print(f"  -> ferme {name} puis relance ce GPS (le jeu verrouille le fichier quand il tourne).")
        return "verrouille"


def map_stamp(game_dir, mods=()):
    """empreinte des archives lues par build_map : taille et date de chaque .scs et de chaque mod de carte."""
    parts = []
    for p in sorted(glob.glob(os.path.join(game_dir, "*.scs"))):
        st = os.stat(p)
        parts.append(f"{os.path.basename(p)}:{st.st_size}:{int(st.st_mtime)}")
    for p in mods:  # dans l'ordre : il décide de qui l'emporte
        st = os.stat(p) if os.path.exists(p) else None  # « mod.scs/base » : dossier dans l'archive
        parts.append(f"mod:{p}:{st.st_size}:{int(st.st_mtime)}" if st else f"mod:{p}")
    parts.append(f"format:{MAP_FORMAT}")
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def ensure_map(g, game_dir, report=lambda pct, label: None, mods=()):
    """chemin de la carte du jeu (refaite si les archives ou MAP_FORMAT ont changé) ; None si elle n'a jamais pu être faite,
    ou si la construction avec les mods a échoué.
    report(pourcentage, étape) suit l'avancement de build_map (lignes « #progress »)."""
    out = os.path.join(DATA, f"gps_map_{g}.json")
    stamp_file = out + ".stamp"
    stamp = map_stamp(game_dir, mods)
    try:
        with open(stamp_file, encoding="utf-8") as f:
            if f.read().strip() == stamp and os.path.exists(out):
                print("  carte : à jour")
                return out
    except OSError:
        pass
    print("  carte : construction depuis les fichiers du jeu (lecture seule)…", flush=True)
    t = time.time()
    tmp = out + ".tmp"
    log = []
    cmd = [sys.executable, "-X", "utf8", os.path.join(HERE, "build_map.py"), game_dir, tmp]
    if mods:
        with open(out + ".mods", "w", encoding="utf-8") as f:
            json.dump(list(mods), f)
        cmd.append(out + ".mods")
    p = subprocess.Popen(cmd,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for line in p.stdout:
        log.append(line)
        if line.startswith("#progress "):
            pct, _, label = line[10:].strip().partition(" ")
            if pct.isdigit():
                report(int(pct), label)
    p.wait()
    logf = os.path.join(DATA, f"build_map_{g}.log")
    try:
        with open(logf, "w", encoding="utf-8") as f:   # gardé même en cas de réussite : le diagnostic s'en sert
            f.writelines(log)
    except OSError:
        logf = None
    for ligne in log:
        if ligne.startswith(("versions de secteurs", "#mods_secteurs", "secteurs :", "archives :", "régions de carte")):
            diagnostic.note(f"carte {g} : {ligne.strip()}")
    if p.returncode != 0 or not os.path.exists(tmp):
        diagnostic.note(f"carte {g} : échec (code {p.returncode}), {len(mods)} mod(s)")
        print(f"  carte : échec, le GPS marchera sans itinéraire. Détail : {logf}")
        return out if os.path.exists(out) and not mods else None  # avec des mods : l'appelant refait la carte sans eux
    os.replace(tmp, out)
    with open(stamp_file, "w", encoding="utf-8") as f:
        f.write(stamp)
    print(f"  carte : prête en {time.time() - t:.0f} s")
    diagnostic.note(f"carte {g} : prête en {time.time() - t:.0f} s, {len(mods)} mod(s)")
    return out


class Hooks:
    """ce que le lanceur ajoute au serveur : état de la préparation (plugin, cartes) pour la page du PC, ouverture du GPS sur ce PC."""
    ACTIONS = ("ouvrir_ecran", "update_check", "update_apply")

    def __init__(self, updater):
        self.updater = updater
        self.port, self.scheme = 0, "http"
        self.games, self.plugin, self.prep = {}, {}, {}
        self.lock = threading.Lock()

    def report(self, g, **kw):
        with self.lock:
            self.prep.setdefault(g, {}).update(kw)

    def status(self, lang="fr"):
        with self.lock:
            return {"jeux": sorted(self.games), "plugin": dict(self.plugin),
                    "preparation": {g: {**v, "etape": langue.tr(lang, v.get("etape", ""))} for g, v in self.prep.items()},
                    "version": VERSION, "maj": self.updater.etat(lang)}

    def action(self, act, d):
        if act == "ouvrir_ecran":  # écran secondaire : la page du GPS dans le navigateur de ce PC (localhost : rien à accepter)
            webbrowser.open(f"{self.scheme}://127.0.0.1:{self.port}/")
            return True
        return self.updater.action(act)


JOURNAUX = {}  # {jeu: (empreinte du journal, mods lus)} : relu seulement s'il a changé


def mods_connus(g):
    """derniers mods actifs vus dans le journal du jeu. Gardés d'un lancement à l'autre avec le dossier -homedir du joueur :
    le journal est vidé quand le jeu démarre, et l'option ne se lit que pendant qu'il tourne."""
    import mods
    import server
    keep = os.path.join(DATA, f"mods_{g}.json")
    try:
        with open(keep, encoding="utf-8") as f:
            d = json.load(f)
        old = {"homedir": d["homedir"], "mods": [str(x) for x in d["mods"]]}
    except (OSError, ValueError, TypeError, KeyError):
        old = {"homedir": None, "mods": []}
    new = dict(old)
    try:
        pid = server.programmes().get(next(exe for exe, j in server.GAME_EXE.items() if j == g))
        if pid:
            new["homedir"] = mods.homedir(server.arguments(pid))
    except OSError as e:
        print(f"option -homedir non lue : {e}", flush=True)
    log = mods.journal(g, new["homedir"])
    try:
        st = os.stat(log)
        marque = (log, st.st_size, st.st_mtime_ns)
        if JOURNAUX.get(g, (None,))[0] != marque:
            JOURNAUX[g] = (marque, mods.actifs(g, new["homedir"]))
        if JOURNAUX[g][1] is not None:
            new["mods"] = JOURNAUX[g][1]
    except OSError:  # jeu jamais lancé
        pass
    if new != old:
        with open(keep, "w", encoding="utf-8") as f:
            json.dump(new, f)
    return new["mods"]


def faire_carte(g, d, hooks, maps, actifs):
    """carte du jeu avec ses mods de carte ; sans eux s'ils la font échouer (la page du PC le dit)."""
    import mods
    de_carte, illisibles = mods.de_carte(actifs)
    hooks.report(g, etat="construction", pct=0, etape="Vérification de la carte", mods=len(de_carte), mods_illisibles=illisibles, mods_echec=False)
    suivi = lambda pct, label: hooks.report(g, pct=pct, etape=label)
    m = os.path.join(DATA, f"gps_map_{g}.json")
    if os.path.exists(m):  # la carte précédente sert en attendant la nouvelle
        maps.set(g, m)
    m = None
    for essai in ([de_carte, []] if de_carte else [[]]):
        try:
            m = ensure_map(g, d, suivi, essai)
        except Exception as e:  # une carte ratée ne doit pas arrêter le GPS
            print(f"  carte : erreur ({e})")
        if m:
            break
        if essai:
            print("  carte : échec avec les mods, nouvel essai avec le jeu seul", flush=True)
            hooks.report(g, mods_echec=True)
    if m:
        maps.set(g, m)
    hooks.report(g, etat="prete" if m else "echec", pct=100)


def prepare(hooks, maps):
    """plugin puis cartes, jeu par jeu ; chaque carte prête est donnée au serveur aussitôt. Rend les mods vus : {jeu: chemins}."""
    os.makedirs(DATA, exist_ok=True)
    games = find_games()
    hooks.games = games
    vus = {}
    if not games:
        print("Aucun jeu trouvé dans les bibliothèques Steam (ETS2 ou ATS) : le GPS tourne sans carte.")
    for g, d in games.items():
        name = GAMES[g][0]
        print(f"{name} : {d}")
        hooks.plugin[g] = install_plugin(d, name)
        vus[g] = mods_connus(g)
        faire_carte(g, d, hooks, maps, vus[g])
        print(flush=True)
    return vus


def suivre_mods(hooks, maps, vus):
    """le jeu n'écrit ses mods qu'à l'ouverture du profil : la carte est refaite si la liste a changé."""
    for g, d in hooks.games.items():
        now = mods_connus(g)
        if now != vus[g]:
            print(f"{GAMES[g][0]} : liste des mods changée ({len(now)} actifs)", flush=True)
            vus[g] = now
            faire_carte(g, d, hooks, maps, now)


def journal(path):
    """sortie et erreurs vers le journal du GPS (pas de console avec ZGPS.exe) ; l'ancien journal passe en .1 au-delà de 1 Mo."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        if os.path.getsize(path) > 1 << 20:
            os.replace(path, path + ".1")
    except OSError:
        pass
    f = open(path, "a", encoding="utf-8", buffering=1)
    f.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
    sys.stdout = sys.stderr = f


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    fenetre, https = "--fenetre" in argv, "--https" in argv
    sys.path.insert(0, HERE)
    import server
    from update import Updater
    data_dir = os.path.join(ROOT, "donnees")
    bind = "0.0.0.0"
    port = choose_port(bind)
    updater = Updater(ROOT, installable=fenetre)
    hooks = Hooks(updater)
    hooks.port = port
    maps = server.Maps({})  # cartes données par prepare() quand elles sont prêtes
    if os.environ.get("ZGPS_DEMO"):  # essai sans jeu
        source = server.Demo()
    else:
        from telemetry import Telemetry
        source = Telemetry()
    srv, _ = server.make_server(port, source, maps, data_dir, hooks=hooks, bind=bind, tls=https)
    hooks.scheme = srv.scheme
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    if fenetre:
        print(f"ZGPS-PRET {port}", flush=True)  # lu par ZGPS.exe, qui ouvre alors sa fenêtre sur /pc
        journal(os.path.join(data_dir, "journal.txt"))
    print(f"GPS Zyphro : page du PC {srv.scheme}://127.0.0.1:{port}/pc ; écran secondaire {srv.scheme}://127.0.0.1:{port}/", flush=True)
    if not fenetre and not os.environ.get("ZGPS_NOBROWSER"):  # console : la page s'ouvre dans le navigateur
        threading.Timer(1.0, lambda: webbrowser.open(f"{srv.scheme}://127.0.0.1:{port}/pc")).start()
    updater.surveiller()
    vus = prepare(hooks, maps)
    print("Prêt." + ("" if fenetre else " Fermer cette fenêtre arrête le GPS."), flush=True)
    try:
        while True:
            time.sleep(15)
            try:
                suivre_mods(hooks, maps, vus)
            except Exception as e:  # le suivi des mods ne doit pas arrêter le GPS
                print(f"mods : suivi impossible ({type(e).__name__} : {e})", flush=True)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"\nErreur : {e}", flush=True)
        if "--fenetre" not in sys.argv and sys.stdin and sys.stdin.isatty():  # console : la fenêtre reste ouverte pour lire l'erreur
            input("Entrée pour fermer…")
        sys.exit(1)
