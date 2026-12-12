#!/usr/bin/env bash
# Fabrique le programme du GPS Zyphro (ETS2 / ATS) par compilation croisée Linux -> Windows avec zig :
#   ZGPS.exe       fenêtre native WebView2 + zone de notification (build/launcher/zgps_win.cc), celui que le joueur lance ;
#   ZGPSMoteur.exe hôte Python (build/launcher/pyhost.c) : le moteur caché porte le nom et l'icône du GPS dans le Gestionnaire des tâches.
# Dépendances (webview MIT, en-têtes WebView2 BSD-3) : build/.cache/launcher, téléchargées par build/setup.sh. Sortie : build/compiled/.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd); OUT="$ROOT/build/compiled"; mkdir -p "$OUT"
CACHE="$ROOT/build/.cache"
C="$CACHE/launcher"; [ -f "$C/webview/core/include/webview/webview.h" ] || { echo "webview absent : lancer build/setup.sh"; exit 1; }
[ "$(grep -c PathCombineW "$C/webview/core/include/webview/webview.h")" = 1 ] || { echo "webview : PathCombineW n'est plus unique, revoir zg_profil dans zgps_win.cc"; exit 1; }
PY="$CACHE/cc/.venv/bin/python"
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
"$PY" "$ROOT/build/make_icon.py" "$W/zgps.ico" "$OUT/zgps.png"
VER=$(sed -n 's/^VERSION = "\(.*\)"$/\1/p' "$ROOT/app/version.py"); VC=${VER//./,},0
for spec in "ZGPS|GPS Zyphro" "ZGPSMoteur|GPS Zyphro – moteur"; do
  exe=${spec%%|*}; desc=${spec#*|}
  cat > "$W/$exe.rc" <<RC
#pragma code_page(65001)
1 ICON "zgps.ico"
1 VERSIONINFO
FILEVERSION $VC
PRODUCTVERSION $VC
BEGIN
  BLOCK "StringFileInfo"
  BEGIN
    BLOCK "040C04B0"
    BEGIN
      VALUE "CompanyName", "Zyphro"
      VALUE "FileDescription", "$desc"
      VALUE "ProductName", "GPS Zyphro"
      VALUE "ProductVersion", "$VER"
      VALUE "OriginalFilename", "$exe.exe"
      VALUE "LegalCopyright", "Zyphro"
    END
  END
  BLOCK "VarFileInfo"
  BEGIN
    VALUE "Translation", 0x040C, 1200
  END
END
RC
done
cd "$W"
"$PY" -m ziglang c++ -target x86_64-windows-gnu -std=c++17 -O2 -s -I"$ROOT/build/launcher/shim" -I"$C/webview/core/include" -I"$C/wv2/build/native/include" -DWEBVIEW_STATIC \
  "$ROOT/build/launcher/zgps_win.cc" ZGPS.rc -o "$OUT/ZGPS.exe" -lole32 -lshlwapi -lversion -luser32 -ladvapi32 -lshell32 -lgdi32 -Wl,--subsystem,windows
"$PY" -m ziglang cc -target x86_64-windows-gnu -O2 -s -municode -Wl,--subsystem,windows "$ROOT/build/launcher/pyhost.c" ZGPSMoteur.rc -lshell32 -o "$OUT/ZGPSMoteur.exe"
ls -la "$OUT/ZGPS.exe" "$OUT/ZGPSMoteur.exe"
