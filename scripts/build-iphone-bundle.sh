#!/usr/bin/env bash
# Baut linux/build/PocketAP-iPhone-<arch>.deb: die Debian-Pakete, die PocketAP für ein iPhone am USB-Anschluss braucht
# (usbmuxd, libimobiledevice), zum Installieren ohne Internet (Web-GUI → Update aus Datei, pocketap update install).
#   scripts/build-iphone-bundle.sh [armhf|arm64|amd64] [trixie]
# Die .deb ist nur eine signierte Hülle: PocketAP prüft die Signatur, packt sie aus und installiert die Pakete darin mit apt.
# Alles unverändert von deb.debian.org, von apt gegen den Debian-Schlüssel geprüft. Lizenzen: GPL-2+/GPL-3+/LGPL-2.1+; die
# Quelltexte kommen in PocketAP-iPhone-Quellen.tar daneben.
set -euo pipefail
cd "$(dirname "$0")/../linux"
ARCH=${1:-armhf}; SUITE=${2:-trixie}
WANT="usbmuxd libimobiledevice-utils"
OUT=build/PocketAP-iPhone-$ARCH.deb; SRC=build/PocketAP-iPhone-Quellen.tar
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
KEYRING=/usr/share/keyrings/debian-archive-keyring.gpg
[ -s "$KEYRING" ] || KEYRING=/usr/share/keyrings/debian-archive-keyring.pgp
mkdir -p "$W"/{etc/apt/apt.conf.d,etc/apt/preferences.d,var/lib/apt/lists/partial,var/cache/apt/archives/partial,var/lib/dpkg,src}
: > "$W/var/lib/dpkg/status"
for t in deb deb-src; do
  echo "$t [signed-by=$KEYRING] http://deb.debian.org/debian $SUITE main"
  echo "$t [signed-by=$KEYRING] http://deb.debian.org/debian $SUITE-updates main"
  echo "$t [signed-by=$KEYRING] http://security.debian.org/debian-security $SUITE-security main"
done > "$W/etc/apt/sources.list"
# eigenes, leeres apt-Verzeichnis: ändert nichts am Rechner, auf dem gebaut wird
APT=(-o Dir="$W" -o Dir::State::status="$W/var/lib/dpkg/status" -o APT::Architecture="$ARCH" -o APT::Architectures::="$ARCH" -o APT::Sandbox::User=root
     -o Dir::Etc::SourceParts=- -o Dir::Etc::TrustedParts=/etc/apt/trusted.gpg.d -o APT::Get::AllowUnauthenticated=false -o Acquire::Languages=none)
apt-get "${APT[@]}" -qq update
# alle Abhängigkeiten, ohne das, was jedes Debian mit PocketAP schon hat (Priorität required/important oder von Python/Samba gebraucht)
apt-get "${APT[@]}" -qq -s install --no-install-recommends $WANT | awk '/^Inst /{print $2}' | sort -u > "$W/all"
IMPORTANT=$(apt-cache "${APT[@]}" dumpavail | awk -v RS= '/\nPriority: (required|important)/{print $2}' | sort -u)
apt-get "${APT[@]}" -qq -s install --no-install-recommends python3 python3-cryptography samba hostapd nftables udev adduser systemd $IMPORTANT \
  | awk '/^Inst /{print $2}' | sort -u > "$W/base"
comm -23 "$W/all" "$W/base" > "$W/need"
R=$W/root; P=$R/usr/share/pocketap-iphone; mkdir -p "$P" "$R/DEBIAN"
( cd "$P" && xargs apt-get "${APT[@]}" -qq download < "$W/need" )
# Probe: lässt sich das auf einem Debian mit PocketAP ganz ohne Paketquellen installieren?
mkdir -p "$W"/off/{etc/apt/apt.conf.d,etc/apt/preferences.d,var/lib/apt/lists/partial,var/cache/apt/archives/partial,var/lib/dpkg}; : > "$W/off/etc/apt/sources.list"
apt-cache "${APT[@]}" dumpavail | python3 -c '
import sys
base, seen = set(open(sys.argv[1]).read().split()), set()
for b in sys.stdin.read().split("\n\n"):
    n = b.split("\n", 1)[0].removeprefix("Package: ").strip()
    if n in base and n not in seen:
        seen.add(n)
        print("Package: " + n + "\nStatus: install ok installed\n" + b.split("\n", 1)[1] + "\n")
' "$W/base" > "$W/off/var/lib/dpkg/status"
OFF=(-o Dir="$W/off" -o Dir::State::status="$W/off/var/lib/dpkg/status" -o APT::Architecture="$ARCH" -o APT::Architectures::="$ARCH" -o Dir::Etc::SourceParts=-)
apt-get "${OFF[@]}" -qq -s install --no-install-recommends "$P"/*.deb | grep -q "^Conf usbmuxd" || { echo "Bündel ist unvollständig:" >&2; apt-get "${OFF[@]}" -s install "$P"/*.deb >&2 || true; exit 1; }
{ echo "PocketAP: Programme für ein iPhone am USB-Anschluss ($SUITE, $ARCH), unverändert von deb.debian.org."
  echo "Lizenzen: Ordner licenses. Quelltexte: https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP-iPhone-Quellen.tar"
  echo "oder https://snapshot.debian.org/ (Paket und Version):"; echo
  for f in "$P"/*.deb; do dpkg-deb -W --showformat '${Package} ${Version} (Quelle: ${source:Package} ${source:Version})\n' "$f"; done; } > "$P/LIESMICH.txt"
mkdir -p "$P/licenses"
for f in "$P"/*.deb; do n=$(dpkg-deb -f "$f" Package); dpkg-deb --fsys-tarfile "$f" | tar -xO --wildcards "./usr/share/doc/$n/copyright" > "$P/licenses/$n" 2>/dev/null || rm -f "$P/licenses/$n"; done
VER=$(date -u +%Y%m%d)
cat > "$R/DEBIAN/control" <<TXT
Package: pocketap-iphone
Version: $VER
Architecture: $ARCH
Maintainer: PocketAP <pocketap@users.noreply.github.com>
Description: iPhone-Unterstützung für PocketAP zum Installieren ohne Internet ($SUITE)
 Hülle mit den Debian-Paketen usbmuxd und libimobiledevice; in PocketAP hochladen, nicht direkt installieren.
TXT
mkdir -p build; fakeroot dpkg-deb -Zxz --build "$R" "$OUT" >/dev/null
KEY=${POCKETAP_SIGN_KEY:-$HOME/.config/pocketap/update-key.pem}
python3 -c 'import sys; from pocketapd import debsign as d; d.sign(sys.argv[1], sys.argv[2]); d.verify(open(sys.argv[1], "rb").read())' "$OUT" "$KEY"
if [ -z "${NO_SOURCES:-}" ]; then
  for f in "$P"/*.deb; do dpkg-deb -W --showformat '${source:Package}=${source:Version}\n' "$f"; done | sort -u > "$W/srcs"
  ( cd "$W/src" && xargs apt-get "${APT[@]}" -qq --download-only source < "$W/srcs" ); rm -f "$W"/src/partial
  tar -C "$W/src" -cf "$SRC" .
fi
cat "$P/LIESMICH.txt" >&2
echo "$OUT"
