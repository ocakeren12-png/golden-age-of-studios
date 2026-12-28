#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
VERSION="${1:-0.1.0}"
STAGE="$ROOT/dist/deb/Golden-Age-of-Studios"
rm -rf "$STAGE"
mkdir -p "$STAGE/opt/golden-age-of-studios" "$STAGE/usr/bin" "$STAGE/usr/share/applications" "$STAGE/usr/share/metainfo" "$STAGE/usr/share/icons/hicolor/256x256/apps" "$STAGE/DEBIAN"
if [ -d "$ROOT/dist/golden-age-of-studios" ]; then
  cp -a "$ROOT/dist/golden-age-of-studios/." "$STAGE/opt/golden-age-of-studios/"
else
  mkdir -p "$STAGE/opt/golden-age-of-studios"
  cp "$ROOT/dist/golden-age-of-studios" "$STAGE/opt/golden-age-of-studios/golden-age-of-studios"
fi
cat > "$STAGE/usr/bin/golden-age-of-studios" <<'EOF'
#!/bin/sh
exec /opt/golden-age-of-studios/golden-age-of-studios "$@"
EOF
chmod 0755 "$STAGE/usr/bin/golden-age-of-studios"
cp "$ROOT/packaging/linux/golden-age-of-studios.desktop" "$STAGE/usr/share/applications/golden-age-of-studios.desktop"
cp "$ROOT/assets/golden-age-of-studios-icon-256.png" "$STAGE/usr/share/icons/hicolor/256x256/apps/golden-age-of-studios.png"
cp "$ROOT/packaging/linux/com.goldenageinteractive.goldenagestudios.appdata.xml" "$STAGE/usr/share/metainfo/com.goldenageinteractive.goldenagestudios.appdata.xml"
cat > "$STAGE/DEBIAN/control" <<EOF
Package: golden-age-of-studios
Version: ${VERSION}
Section: video
Priority: optional
Architecture: amd64
Maintainer: Golden Age Interactive
Depends: python3-tk, ffmpeg, espeak-ng
Description: Golden Age of Studios AI production application
EOF
dpkg-deb --build --root-owner-group "$STAGE" "$ROOT/dist/golden-age-of-studios-${VERSION}-amd64.deb"
