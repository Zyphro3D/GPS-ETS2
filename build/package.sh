#!/usr/bin/env bash
# Fabrique le paquet du GPS Zyphro pour ETS2/ATS : dist/GPS-ETS2-ATS.zip
# Contenu : ZGPS.exe (ce que le joueur lance), Python Windows embarqué (bibliothèque standard seule) avec son hôte ZGPSMoteur.exe, l'appli à plat dans app\, le plugin.
# Aucune donnée du jeu dedans : la carte est construite chez le joueur au premier lancement.
set -euo pipefail
PYV=3.12.10
ROOT=$(cd "$(dirname "$0")/.." && pwd); OUT="$ROOT/dist"; PKG="$OUT/GPS-ETS2-ATS"
CACHE="$ROOT/build/.cache"
mkdir -p "$CACHE" "$OUT"
EMBED="$CACHE/python-$PYV-embed-amd64.zip"
[ -f "$EMBED" ] || curl -fsSL -o "$EMBED" "https://www.python.org/ftp/python/$PYV/python-$PYV-embed-amd64.zip"
[ -f "$ROOT/build/compiled/zgps_ets2.dll" ] || "$ROOT/build/plugin.sh"
"$ROOT/build/exe.sh" >/dev/null
[ ! -e "$PKG" ] || mv "$PKG" "$(mktemp -d "$OUT/.ancien-XXXX")/"   # jamais de rm : l'ancien paquet part de côté
mkdir -p "$PKG/app" "$PKG/plugin"
python3 -c "import zipfile,sys;zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" "$EMBED" "$PKG/python"
# chemins de l'interpréteur embarqué (relatifs à python\) : le dossier du script n'y est pas ajouté d'office
printf 'python312.zip\n.\n..\\app\nimport site\n' > "$PKG/python/python312._pth"
cp "$ROOT"/app/{launcher,server,telemetry,build_map,hashfs,mapread,dlc_guards,mods,diagnostic,pairing,tlscert,qr,gps,version,update,ed25519}.py "$ROOT"/app/{gps,pair,pc}.html "$ROOT"/app/{minimap,lieux}.js "$PKG/app/"
cp "$ROOT/build/compiled/zgps_ets2.dll" "$PKG/plugin/"
cp "$ROOT/build/compiled/ZGPS.exe" "$PKG/"; cp "$ROOT/build/compiled/ZGPSMoteur.exe" "$PKG/python/"
printf 'GPS Zyphro pour Euro Truck Simulator 2 et American Truck Simulator\r\n\r\nDouble-clic sur ZGPS.exe.\r\nAu premier lancement, le GPS pose son plugin dans le jeu et prépare la carte (une dizaine de secondes, fichiers du jeu lus sans être modifiés).\r\nLa croix de la fenêtre range le GPS près de l’horloge ; clic droit sur son icône : Quitter.\r\nRien à installer : Python est fourni dans le dossier python. Garder tous les dossiers ensemble.\r\n\r\nLicence : PolyForm Noncommercial 1.0.0 (LICENCE.txt), usage commercial interdit.\r\nMoteur Python : Python Software Foundation (licence PSF). Fenêtre : webview (MIT) et WebView2 (Microsoft). Lecture des archives inspirée de ts-map (MIT, dariowouters).\r\n' > "$PKG/LISEZMOI.txt"
cp "$ROOT/LICENSE.md" "$PKG/LICENCE.txt"; mkdir -p "$PKG/licences-tierces"; cp "$ROOT"/licences-tierces/* "$PKG/licences-tierces/"; cp "$CACHE/scs_sdk/sdk_license.txt" "$PKG/licences-tierces/SCS-SDK-MIT.txt"; LC="$CACHE/launcher"; cp "$LC/webview/LICENSE" "$PKG/licences-tierces/webview-MIT.txt" 2>/dev/null || true; cp "$LC/wv2/LICENSE.txt" "$PKG/licences-tierces/WebView2-BSD3.txt" 2>/dev/null || true
(cd "$OUT" && python3 -c "import shutil;shutil.make_archive('GPS-ETS2-ATS','zip','.','GPS-ETS2-ATS')")
ls -la "$OUT/GPS-ETS2-ATS.zip"
