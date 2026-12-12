#!/usr/bin/env bash
# Fabrique zgps_ets2.dll (plugin de télémétrie ETS2/ATS du GPS Zyphro) par compilation croisée zig.
# SDK officiel SCS (MIT) téléchargé une fois dans build/.cache/scs_sdk (non redistribué). Sortie : build/compiled/zgps_ets2.dll.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd); OUT="$ROOT/build/compiled"; mkdir -p "$OUT"
CACHE="$ROOT/build/.cache"
ZIG=$(find "$CACHE/cc/" -name zig -type f -perm -u+x | head -1); [ -n "$ZIG" ] || { echo "zig absent : lancer build/setup.sh"; exit 1; }
SDK="$CACHE/scs_sdk"
if [ ! -d "$SDK/include" ]; then
  mkdir -p "$SDK"; curl -fsSL -o "$SDK/sdk.zip" https://download.eurotrucksimulator2.com/scs_sdk_1_17.zip
  python3 -c "import zipfile,sys;zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" "$SDK/sdk.zip" "$SDK"
fi
INC=$(dirname "$(find "$SDK" -name scssdk_telemetry.h | head -1)")
"$ZIG" c++ -target x86_64-windows-gnu -std=c++17 -O2 -s -shared -I"$INC" "$ROOT/plugin/zgps_ets2.cpp" -o "$OUT/zgps_ets2.dll" 2>&1 || exit 1
ls -la "$OUT/zgps_ets2.dll"
