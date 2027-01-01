#!/bin/bash
# Build the portable Windows bundle for the Candles Clinics program.
# usage: build_bundle.sh <source-tree> <version-label> [out-zip]
set -euo pipefail

SRC="${1:?source tree}"
VER="${2:?version label}"
OUT="${3:-/downloads/CandlesClinics-Windows-$VER.zip}"
ASSETS=/workspace/build/assets
EMBED=/workspace/build/python-3.12.8-embed-amd64.zip
STAGE=/tmp/bundle/CandlesClinics

rm -rf /tmp/bundle && mkdir -p "$STAGE"

# 1. embedded Python runtime (no install needed on the user's PC)
unzip -q "$EMBED" -d "$STAGE/python"

# 2. the program itself
mkdir -p "$STAGE/app"
rsync -a --exclude '.git' --exclude '__pycache__' --exclude '*.pyc' \
      --exclude '*.db' --exclude '*.db-wal' --exclude '*.db-shm' --exclude 'backups/' \
      --exclude '*.zip' --exclude 'venv' --exclude '.venv' --exclude 'wheels/' \
      --exclude 'start.bat' --exclude 'start-silent.bat' --exclude 'install-app.bat' \
      --exclude 'install-startup.bat' --exclude 'open-firewall.bat' \
      "$SRC"/ "$STAGE/app"/

# 2b. third-party packages, if the program needs any (Windows wheels, cp312)
REQ="$SRC/requirements.txt"
if [ -f "$REQ" ]; then
  WHL=/tmp/bundle/wheels
  rm -rf "$WHL" && mkdir -p "$WHL"
  pip3 download --quiet --only-binary=:all: --platform win_amd64 \
      --python-version 3.12 --implementation cp -r "$REQ" -d "$WHL"
  mkdir -p "$STAGE/app/vendor"
  for w in "$WHL"/*.whl; do unzip -qo "$w" -d "$STAGE/app/vendor"; done
  find "$STAGE/app/vendor" -name '*.dist-info' -type d -exec rm -rf {} + 2>/dev/null || true
  echo "vendored: $(ls "$WHL" | tr '\n' ' ')"
fi

# 2c. trim what the program never uses (Pillow's AVIF decoder: 7.6 MB)
rm -f "$STAGE/app/vendor/PIL/_avif"*.pyd "$STAGE/app/vendor/PIL/AvifImagePlugin.py" \
      "$STAGE/app/vendor/PIL/_avif.pyi" 2>/dev/null || true

# 3. launchers, import/stop helpers, Arabic readme
cp "$ASSETS"/start.vbs "$ASSETS"/start.bat "$ASSETS"/stop.bat "$ASSETS"/stop.ps1 \
   "$ASSETS"/import-db.bat "$ASSETS"/import-db.ps1 "$ASSETS"/README-ar.txt "$STAGE"/
cp "$ASSETS"/app/desktop.py "$STAGE/app/desktop.py"

# 4. build stamp
{
  echo "Candles Clinics - Windows portable build"
  echo "version: $VER"
  echo "built: $(date -u '+%Y-%m-%d %H:%M UTC')"
  echo "source: $(cd "$SRC" && git log -1 --format='%H %ad %s' --date=iso 2>/dev/null || echo 'no git metadata')"
} > "$STAGE/BUILD.txt"

# 4b. package inventory (what got vendored, with sizes)
if [ -d "$STAGE/app/vendor" ]; then
  {
    echo "vendored packages:"
    du -sh "$STAGE/app/vendor"/* | sort -h
  } >> "$STAGE/BUILD.txt"
  echo "python runtime: $(du -sh "$STAGE/python" | cut -f1)" >> "$STAGE/BUILD.txt"
fi

# 5. zip it
rm -f "$OUT"
(cd /tmp/bundle && zip -qr -9 "$OUT" CandlesClinics)
ls -l "$OUT"
echo "sha256: $(sha256sum "$OUT" | cut -d' ' -f1)"
echo "unpacked: $(du -sh "$STAGE" | cut -f1)"
du -sh "$STAGE" "$STAGE/app" "$STAGE/python"
