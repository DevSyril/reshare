#!/usr/bin/env bash
# Construit dist/Reshare-x86_64.AppImage.
# Usage : packaging/build_appimage.sh   (PYTHON=... pour choisir l'interpréteur)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-python3}"
WORK="$ROOT/build/appimage"
APPDIR="$WORK/AppDir"
TOOL="$WORK/appimagetool-x86_64.AppImage"
TOOL_URL="https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"

rm -rf "$WORK"
mkdir -p "$WORK" "$ROOT/dist"

"$PYTHON" -m PyInstaller --noconfirm --distpath "$WORK/pyi" --workpath "$WORK/pyi-build" \
    "$ROOT/packaging/reshare-linux.spec"

mkdir -p "$APPDIR/usr/lib"
cp -r "$WORK/pyi/reshare" "$APPDIR/usr/lib/reshare"
cp "$ROOT/packaging/linux/AppRun" "$APPDIR/AppRun"
chmod +x "$APPDIR/AppRun"
cp "$ROOT/packaging/linux/reshare.desktop" "$ROOT/packaging/linux/reshare.svg" "$APPDIR/"

curl -fsSL -o "$TOOL" "$TOOL_URL"
chmod +x "$TOOL"
APPIMAGE_EXTRACT_AND_RUN=1 ARCH=x86_64 "$TOOL" --no-appstream "$APPDIR" \
    "$ROOT/dist/Reshare-x86_64.AppImage"
echo "AppImage : $ROOT/dist/Reshare-x86_64.AppImage"
