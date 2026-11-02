#!/bin/sh
# Stage the Python runtime with the engine installed into it, under src-tauri/resources/python.
# The runtime is a pinned python-build-standalone build, verified by SHA-256 before use.
# The shell then runs `python3.12 -I -B -m agent_workflow studio …`.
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
mkdir -p "$OUT"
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

# Install the engine as a regular distribution, so `-I -m agent_workflow` finds it and
# importlib.metadata reports its version without pyproject.toml.
SITE="$P/lib/python3.12/site-packages"
cp -R "$REPO/src/agent_workflow" "$SITE/"
find "$SITE/agent_workflow" -name __pycache__ -type d -prune -exec rm -rf {} +
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' "$REPO/pyproject.toml" | head -1)
DIST="$SITE/three_layer_agent_workflow-$VERSION.dist-info"
mkdir -p "$DIST"
printf 'Metadata-Version: 2.1\nName: three-layer-agent-workflow\nVersion: %s\n' "$VERSION" > "$DIST/METADATA"
# Precompile once at build time; the shell passes -B so nothing is written into the app bundle.
"$P/bin/python3.12" -I -m compileall -q -j 0 --invalidation-mode unchecked-hash "$P/lib/python3.12" >/dev/null

"$P/bin/python3.12" -I -B -c "import sqlite3, agent_workflow.studio; from importlib.metadata import version; print('engine ok', version('three-layer-agent-workflow'), 'sqlite', sqlite3.sqlite_version)"
du -sh "$P"
