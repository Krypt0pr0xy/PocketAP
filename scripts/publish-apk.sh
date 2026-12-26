#!/usr/bin/env bash
# Baut die Release-APK und legt sie auf den Branch "apk" (ein einziger Commit,
# wird jedes Mal ersetzt). Download am Handy:
#   https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP.apk
# version.json dort liest die Update-Funktion der App.
# Zusätzlich: Linux-Pakete PocketAP.deb, PocketAP.pkg.tar.zst (Arch) + linux-version.json (Update-Funktion von pocketapd).
set -euo pipefail
cd "$(dirname "$0")/.."
BUILD_ID=$(date +%s)
if [ "${1:-}" = "--no-build" ]; then BUILD_ID=0; else ./gradlew -q assembleRelease -PselfUpdate -PbuildId="$BUILD_ID"; fi
APK=app/build/outputs/apk/release/app-release.apk
VER=$(grep -oP 'versionName = "\K[^"]+' app/build.gradle.kts)
CODE=$(grep -oP 'versionCode = \K[0-9]+' app/build.gradle.kts)
REV=$(git rev-parse --short HEAD)
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
git -C "$TMP" init -q -b apk
cp "$APK" "$TMP/PocketAP.apk"
DEB=linux/$(scripts/build-deb.sh "$BUILD_ID")
cp "$DEB" "$TMP/PocketAP.deb"
(cd linux && python3 -c 'import sys; from pocketapd import debsign; debsign.verify(open(sys.argv[1], "rb").read())' "$TMP/PocketAP.deb") # nie unsigniert veröffentlichen
PKG=linux/$(scripts/build-arch.sh "$BUILD_ID")
cp "$PKG" "$TMP/PocketAP.pkg.tar.zst"
# iPhone-Unterstützung ohne Internet (Debian-Pakete für den BeagleBone) mit den Quelltexten daneben (GPL)
scripts/build-iphone-bundle.sh armhf >/dev/null 2>&1 || [ -s linux/build/PocketAP-iPhone-armhf.deb ]
cp linux/build/PocketAP-iPhone-armhf.deb linux/build/PocketAP-iPhone-Quellen.tar "$TMP/"
LVER=$(cd linux && python3 -c 'import pocketapd; print(pocketapd.VERSION)')
printf '{"version":"%s","buildId":%s,"commit":"%s","sha256":"%s","url":"https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP.deb","arch":{"sha256":"%s","url":"https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP.pkg.tar.zst"}}\n' \
  "$LVER" "$BUILD_ID" "$REV" "$(sha256sum "$TMP/PocketAP.deb" | cut -d' ' -f1)" "$(sha256sum "$TMP/PocketAP.pkg.tar.zst" | cut -d' ' -f1)" > "$TMP/linux-version.json"
SHA=$(sha256sum "$APK" | cut -d' ' -f1)
printf '{"versionCode":%s,"buildId":%s,"versionName":"%s","commit":"%s","sha256":"%s","url":"https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP.apk"}\n' \
  "$CODE" "$BUILD_ID" "$VER" "$REV" "$SHA" > "$TMP/version.json"
printf 'PocketAP %s (Commit %s)\n\nAndroid: https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP.apk\nLinux (Raspberry Pi, BeagleBone, Debian): https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP.deb\nArch Linux: https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP.pkg.tar.zst\niPhone-Unterstützung ohne Internet (Debian 13, armhf): https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP-iPhone-armhf.deb (Quelltexte: PocketAP-iPhone-Quellen.tar)\n' "$VER" "$REV" > "$TMP/README.md"
git -C "$TMP" add -A
git -C "$TMP" -c user.name="$(git config user.name)" -c user.email="$(git config user.email)" commit -qm "APK $VER, Linux $LVER ($REV)"
git fetch -q "$TMP" apk
git push -qf origin FETCH_HEAD:refs/heads/apk
echo "https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP.apk"
