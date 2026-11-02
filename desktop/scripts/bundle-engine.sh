#!/bin/sh
# Stage the Python runtime and engine for the app bundle under src-tauri/resources/.
# The runtime is a pinned python-build-standalone build, verified by SHA-256 before use.
set -eu

HERE=$(cd "$(dirname "$0")/.." && pwd)
REPO=$(cd "$HERE/.." && pwd)
OUT="$HERE/src-tauri/resources"
CACHE="${AGENT_STUDIO_CACHE:-$HOME/Library/Caches/agent-studio-build}"

PBS_TAG=20261026
PBS_FILE="cpython-3.12.16+${PBS_TAG}-aarch64-apple-darwin-install_only_stripped.tar.gz"
PBS_SHA=353d5f1b4fd2715e7053f12f068435d5bbad16b91e057006b5d01e0925709a7e
PBS_URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PBS_TAG}/$(printf %s "$PBS_FILE" | sed 's/+/%2B/')"

mkdir -p "$CACHE"
if [ ! -f "$CACHE/$PBS_FILE" ]; then
  curl -fsSL -o "$CACHE/$PBS_FILE.part" "$PBS_URL"
  mv "$CACHE/$PBS_FILE.part" "$CACHE/$PBS_FILE"
fi
echo "$PBS_SHA  $CACHE/$PBS_FILE" | shasum -a 256 -c -

rm -rf "$OUT"
mkdir -p "$OUT/engine"
tar -xzf "$CACHE/$PBS_FILE" -C "$OUT"

# Trim what the engine never loads: headers, docs, Tk, tests, pip, and bin symlinks.
P="$OUT/python"
rm -rf "$P/include" "$P/share" "$P/lib/pkgconfig" "$P/lib"/tcl* "$P/lib"/tk* "$P/lib"/itcl* "$P/lib"/thread* \
       "$P/lib"/libtcl* "$P/lib/python3.12/test" "$P/lib/python3.12/idlelib" "$P/lib/python3.12/tkinter" \
       "$P/lib/python3.12/turtledemo" "$P/lib/python3.12/ensurepip" "$P/lib/python3.12/site-packages"/pip* \
       "$P/lib/python3.12/lib2to3" "$P/lib/python3.12/config-3.12-darwin"
rm -f "$P/lib/python3.12/lib-dynload"/_tkinter*
find "$P/bin" -mindepth 1 ! -name python3.12 -exec rm -f {} +
find "$P" -type l -delete
find "$P" -name __pycache__ -type d -prune -exec rm -rf {} +

cp -R "$REPO/src/agent_workflow" "$OUT/engine/"
find "$OUT/engine" -name __pycache__ -type d -prune -exec rm -rf {} +
cp "$HERE/engine/m0_engine.py" "$OUT/engine/"
# Installed-distribution metadata, so importlib.metadata reports the version without pyproject.toml.
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' "$REPO/pyproject.toml" | head -1)
DIST="$OUT/engine/three_layer_agent_workflow-$VERSION.dist-info"
mkdir -p "$DIST"
printf 'Metadata-Version: 2.1\nName: three-layer-agent-workflow\nVersion: %s\n' "$VERSION" > "$DIST/METADATA"

"$P/bin/python3.12" -I -c "import sqlite3, ssl, json; print('python ok', sqlite3.sqlite_version)"
du -sh "$P" "$OUT/engine"
