#!/bin/bash
# بناء النسخة المحمولة (Windows portable) من برنامج عيادة كاندلز.
#
#   build/build_bundle.sh [رقم-الإصدار] [ملف-الإخراج.zip]
#
# مثال:
#   build/build_bundle.sh 7.15o ./CandlesClinics-Windows-7.15o.zip
#
# السكربت بيعتمد على ملفات الريبو نفسه فقط:
#   build/assets            المشغّلات (start.vbs, start.bat, stop, import-db) و app/desktop.py
#   build/python-3.12.8-embed-amd64.zip   (لو مش موجود بينزّله من python.org)
#   requirements.txt        حزم بايثون (بتنزل كـ wheels ويندوز cp312)
#
# المطلوب على الجهاز اللي بيبني: bash, rsync, zip, curl, python3/pip3.
# على ويندوز: شغّله من Git Bash أو WSL.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
VER="${1:?usage: build_bundle.sh <version-label> [out-zip]}"
OUT="${2:-$REPO/CandlesClinics-Windows-$VER.zip}"
ASSETS="$HERE/assets"
EMBED="$HERE/python-3.12.8-embed-amd64.zip"
EMBED_URL="https://www.python.org/ftp/python/3.12.8/python-3.12.8-embed-amd64.zip"
STAGE="${TMPDIR:-/tmp}/candles-bundle/CandlesClinics"

# 0. الـ runtime المضمّن (Python 3.12 embeddable, amd64)
if [ ! -f "$EMBED" ]; then
  echo "==> تنزيل Python 3.12.8 embeddable"
  curl -fL --retry 3 -o "$EMBED.part" "$EMBED_URL"
  mv "$EMBED.part" "$EMBED"
fi

rm -rf "${STAGE%/CandlesClinics}" && mkdir -p "$STAGE"

# 1. Python المضمّن
unzip -q "$EMBED" -d "$STAGE/python"

# 2. البرنامج نفسه (من غير قاعدة بيانات ولا ملفات مؤقتة)
mkdir -p "$STAGE/app"
rsync -a --exclude '.git' --exclude 'build' --exclude '__pycache__' --exclude '*.pyc' \
      --exclude '*.db' --exclude '*.db-wal' --exclude '*.db-shm' --exclude 'backups/' \
      --exclude '*.zip' --exclude 'venv' --exclude '.venv' --exclude 'wheels/' \
      --exclude 'start.bat' --exclude 'start-silent.bat' --exclude 'install-app.bat' \
      --exclude 'install-startup.bat' --exclude 'open-firewall.bat' \
      --exclude 'static/prescriptions/*' --exclude 'static/receipts/*' \
      "$REPO"/ "$STAGE/app"/

# 3. حزم بايثون: wheels ويندوز cp312 تتنسخ في app/vendor
if [ -f "$REPO/requirements.txt" ]; then
  WHL="${TMPDIR:-/tmp}/candles-bundle/wheels"
  rm -rf "$WHL" && mkdir -p "$WHL"
  pip3 download --quiet --only-binary=:all: --platform win_amd64 \
      --python-version 3.12 --implementation cp -r "$REPO/requirements.txt" -d "$WHL"
  mkdir -p "$STAGE/app/vendor"
  for w in "$WHL"/*.whl; do unzip -qo "$w" -d "$STAGE/app/vendor"; done
  find "$STAGE/app/vendor" -name '*.dist-info' -type d -exec rm -rf {} + 2>/dev/null || true
  echo "vendored: $(ls "$WHL" | tr '\n' ' ')"
fi

# 4. تقليم اللي البرنامج مش بيستخدمه (Pillow AVIF: حوالي 7.6 ميجا)
rm -f "$STAGE/app/vendor/PIL/_avif"*.pyd "$STAGE/app/vendor/PIL/AvifImagePlugin.py" \
      "$STAGE/app/vendor/PIL/_avif.pyi" 2>/dev/null || true

# 5. المشغّلات + مشغّل سطح المكتب
cp "$ASSETS"/start.vbs "$ASSETS"/start.bat "$ASSETS"/stop.bat "$ASSETS"/stop.ps1 \
   "$ASSETS"/import-db.bat "$ASSETS"/import-db.ps1 "$ASSETS"/README-ar.txt "$STAGE"/
cp "$ASSETS"/app/desktop.py "$STAGE/app/desktop.py"

# 6. بصمة البناء + قائمة الحزم
{
  echo "Candles Clinics - Windows portable build"
  echo "version: $VER"
  echo "built: $(date -u '+%Y-%m-%d %H:%M UTC')"
  echo "source: $(cd "$REPO" && git log -1 --format='%H %ad %s' --date=iso 2>/dev/null || echo 'no git metadata')"
} > "$STAGE/BUILD.txt"
if [ -d "$STAGE/app/vendor" ]; then
  { echo "vendored packages:"; du -sh "$STAGE/app/vendor"/* | sort -h; } >> "$STAGE/BUILD.txt"
  echo "python runtime: $(du -sh "$STAGE/python" | cut -f1)" >> "$STAGE/BUILD.txt"
fi

# 7. الضغط
rm -f "$OUT"
(cd "$(dirname "$STAGE")" && zip -qr -9 "$OUT" CandlesClinics)
ls -l "$OUT"
echo "sha256: $(sha256sum "$OUT" | cut -d' ' -f1)"
echo "unpacked: $(du -sh "$STAGE" | cut -f1)"
