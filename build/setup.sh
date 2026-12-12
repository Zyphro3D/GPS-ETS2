#!/usr/bin/env bash
# Prépare une fois la compilation croisée Linux -> Windows, dans build/.cache : zig (compilateur C++), Pillow (icône),
# webview (MIT) et les en-têtes WebView2 (Microsoft, BSD-3). uv requis. SDK SCS et Python embarqué : téléchargés par plugin.sh et package.sh.
set -euo pipefail
C=$(cd "$(dirname "$0")" && pwd)/.cache; mkdir -p "$C/cc" "$C/launcher"
[ -d "$C/cc/.venv" ] || uv venv -q -p 3.12 "$C/cc/.venv"
uv pip install -q -p "$C/cc/.venv" ziglang pillow
L="$C/launcher"; WVTAG=0.12.0; WV2=1.0.2592.51
[ -d "$L/webview" ] || git clone -q --depth 1 --branch "$WVTAG" https://github.com/webview/webview.git "$L/webview"
if [ ! -f "$L/wv2/build/native/include/WebView2.h" ]; then
  curl -fsSL -o "$L/wv2.nupkg" "https://www.nuget.org/api/v2/package/Microsoft.Web.WebView2/$WV2"; mkdir -p "$L/wv2"
  python3 -c "import sys,zipfile;z=zipfile.ZipFile(sys.argv[1]);[z.extract(n,sys.argv[2]) for n in z.namelist() if n.startswith('build/native/include/') or n=='LICENSE.txt']" "$L/wv2.nupkg" "$L/wv2"
fi
echo "compilation croisée prête : $C"
