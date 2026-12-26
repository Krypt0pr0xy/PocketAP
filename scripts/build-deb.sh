#!/usr/bin/env bash
# Baut linux/build/pocketap_<version>_all.deb (Raspberry Pi, BeagleBone, jedes Debian/Ubuntu/Raspberry Pi OS).
# Reticulum (rns) und LXMF werden unverändert als Wheels von PyPI geholt (Hash geprüft) und mitgeliefert.
set -euo pipefail
cd "$(dirname "$0")/../linux"
BUILD_ID=${1:-$(date +%s)}
VER=$(python3 -c 'import pocketapd; print(pocketapd.VERSION)')
RNS_WHL=rns-1.6.2-py3-none-any.whl;  RNS_SHA=37257114f991c6d7717c94a4969dc549e46d1d1635f1c83e9d03065ddb200e16
LXMF_WHL=lxmf-1.3.2-py3-none-any.whl; LXMF_SHA=4246d790d9c06ef695e0d3d2d13238f0f2b8b5cec9b80f5e10db88047569e8f9
CACHE=build/cache; mkdir -p "$CACHE"
fetch() { # file sha url
  if ! echo "$2  $CACHE/$1" | sha256sum -c --status 2>/dev/null; then
    curl -sfL -o "$CACHE/$1" "$3"
    echo "$2  $CACHE/$1" | sha256sum -c --status || { echo "Prüfsumme falsch: $1" >&2; exit 1; }
  fi
}
fetch "$RNS_WHL" "$RNS_SHA" "https://files.pythonhosted.org/packages/py3/r/rns/$RNS_WHL"
fetch "$LXMF_WHL" "$LXMF_SHA" "https://files.pythonhosted.org/packages/py3/l/lxmf/$LXMF_WHL"
[ -s "$CACHE/LICENSE.rns" ] || curl -sfL -o "$CACHE/LICENSE.rns" https://raw.githubusercontent.com/markqvist/Reticulum/1.6.2/LICENSE
[ -s "$CACHE/LICENSE.lxmf" ] || curl -sfL -o "$CACHE/LICENSE.lxmf" https://raw.githubusercontent.com/markqvist/LXMF/1.3.2/LICENSE

R=build/root; rm -rf "$R"; mkdir -p "$R/DEBIAN"
L=$R/usr/lib/pocketap
mkdir -p "$L/vendor" "$R/usr/share/pocketap" "$R/usr/bin" "$R/lib/systemd/system" "$R/usr/share/doc/pocketap"
cp -r pocketapd "$L/"; find "$L" -name __pycache__ -prune -exec rm -rf {} +
echo "$BUILD_ID" > "$L/pocketapd/BUILD_ID"
python3 -m zipfile -e "$CACHE/$RNS_WHL" "$L/vendor"
python3 -m zipfile -e "$CACHE/$LXMF_WHL" "$L/vendor"
cp -r ../webui "$R/usr/share/pocketap/webui"
install -m755 packaging/pocketapd "$R/usr/bin/pocketapd"
install -m755 packaging/pocketap "$R/usr/bin/pocketap"
install -m644 packaging/pocketapd.service "$R/lib/systemd/system/"
for f in postinst prerm postrm; do install -m755 "packaging/$f" "$R/DEBIAN/$f"; done
cp "$CACHE/LICENSE.rns" "$R/usr/share/doc/pocketap/LICENSE.Reticulum"
cp "$CACHE/LICENSE.lxmf" "$R/usr/share/doc/pocketap/LICENSE.LXMF"
cp ../webui/vendor/LICENSE* "$R/usr/share/doc/pocketap/" 2>/dev/null || true
cat > "$R/usr/share/doc/pocketap/copyright" <<TXT
PocketAP für Linux – https://github.com/Krypt0pr0xy/PocketAP
Mitgeliefert (unverändert): Reticulum (rns 1.6.2) und LXMF 1.3.2 von Mark Qvist, Reticulum License
(siehe LICENSE.Reticulum, LICENSE.LXMF); qrcode-generator von Kazuhiko Arase, MIT-Lizenz.
TXT
SIZE=$(du -sk "$R" | cut -f1)
cat > "$R/DEBIAN/control" <<TXT
Package: pocketap
Version: $VER
Architecture: all
Maintainer: PocketAP <pocketap@users.noreply.github.com>
Installed-Size: $SIZE
Depends: python3 (>= 3.9), python3-cryptography, python3-serial, hostapd, dnsmasq-base, samba, nftables, iw, iproute2, procps
Recommends: rtl-sdr, iputils-ping, firmware-realtek, firmware-mediatek, firmware-atheros, firmware-misc-nonfree, openssl, gpiod
Suggests: usbmuxd, libimobiledevice-utils, wireguard-tools, openvpn, tor, stubby, miniupnpd-nftables, tailscale, zerotier-one
Section: net
Priority: optional
Homepage: https://github.com/Krypt0pr0xy/PocketAP
Description: WLAN-Access-Point, Dateifreigabe, RTL-SDR-Server und Reticulum-Knoten
 Headless-Version der PocketAP-App für Raspberry Pi, BeagleBone und andere
 Debian-Systeme: eigenes WLAN mit NAT und IPv6, SMB- und Web-Dateifreigabe,
 Werbe-/Tracker-Blocking per DNS, rtl_tcp für RTL-SDR-Sticks, Reticulum-
 Transport-Knoten mit RNode-LoRa und LXMF-Chat. Bedienung über ein Web-GUI.
TXT
OUT=build/pocketap_${VER}_all.deb
fakeroot dpkg-deb -Zxz --build "$R" "$OUT" >/dev/null
# Signatur für Updates ohne Internet (pocketapd/debsign.py). Der private Schlüssel liegt nur auf dem Build-Server.
KEY=${POCKETAP_SIGN_KEY:-$HOME/.config/pocketap/update-key.pem}
if [ -s "$KEY" ]; then
  python3 -c 'import sys; from pocketapd import debsign as d; d.sign(sys.argv[1], sys.argv[2]); d.verify(open(sys.argv[1], "rb").read())' "$OUT" "$KEY" \
    || { echo "Signieren fehlgeschlagen (passt der Schlüssel zu PUBLIC_KEYS?)" >&2; exit 1; }
else
  echo "WARNUNG: kein Signaturschlüssel ($KEY) – Paket ist unsigniert, Installation aus Datei im Web-GUI geht damit nicht" >&2
fi
echo "$OUT"
