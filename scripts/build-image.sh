#!/bin/sh
# Experimental: puts PocketAP into a Debian SD card image (BeagleBone or Raspberry Pi OS Lite).
#   scripts/build-image.sh <image.img[.xz]> [PocketAP.deb] [out.img]
# The .deb and a one-shot service go onto the root partition; at the first boot with internet
# (Ethernet or USB) the service installs PocketAP with apt and removes itself. Works without
# mounting (no loop devices, no root): the root partition is copied out, changed with debugfs
# and copied back.
set -eu
IMG=${1:?Image fehlt: build-image.sh <image.img[.xz]> [PocketAP.deb] [out.img]}
DEB=${2:-PocketAP.deb}
OUT=${3:-pocketap-$(basename "${IMG%.xz}")}
for t in sfdisk debugfs dd python3; do command -v $t >/dev/null || { echo "$t fehlt (apt install fdisk e2fsprogs)"; exit 1; }; done
[ -f "$DEB" ] || { echo "Paket $DEB fehlt – herunterladen: https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP.deb"; exit 1; }
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

case "$IMG" in
  *.xz) echo "Entpacke $IMG …"; xz -dc "$IMG" > "$OUT" ;;
  *) cp "$IMG" "$OUT" ;;
esac

# biggest Linux partition = root file system
set -- $(sfdisk --json "$OUT" | python3 -c '
import json, sys
t = json.load(sys.stdin)["partitiontable"]
ps = [p for p in t["partitions"] if p.get("type", "").lower() in ("83", "0fc63daf-8483-4772-8e79-3d69d8477de4")]
p = max(ps, key=lambda p: p["size"])
print(p["start"], p["size"], t.get("sectorsize", 512))')
START=$1 SIZE=$2 SEC=$3
echo "Root-Partition: Sektor $START, $((SIZE * SEC / 1048576)) MiB"
dd if="$OUT" of="$WORK/root.ext4" bs=$SEC skip=$START count=$SIZE status=none

cat > "$WORK/pocketap-firstboot.service" <<'EOF'
[Unit]
Description=PocketAP installieren (erster Start)
Wants=network-online.target
After=network-online.target
ConditionPathExists=/opt/pocketap-image/PocketAP.deb

[Service]
Type=oneshot
ExecStart=/bin/sh /opt/pocketap-image/install.sh
Restart=on-failure
RestartSec=60

[Install]
WantedBy=multi-user.target
EOF
cat > "$WORK/install.sh" <<'EOF'
#!/bin/sh
# waits for internet, installs PocketAP and its dependencies, then removes itself
set -e
until getent hosts deb.debian.org >/dev/null 2>&1 || getent hosts raspbian.raspberrypi.com >/dev/null 2>&1; do sleep 10; done
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q /opt/pocketap-image/PocketAP.deb
systemctl disable pocketap-firstboot.service
rm -rf /opt/pocketap-image /etc/systemd/system/pocketap-firstboot.service
EOF

debugfs -w "$WORK/root.ext4" >/dev/null 2>"$WORK/err" <<EOF
mkdir /opt
mkdir /opt/pocketap-image
write $DEB /opt/pocketap-image/PocketAP.deb
write $WORK/install.sh /opt/pocketap-image/install.sh
write $WORK/pocketap-firstboot.service /etc/systemd/system/pocketap-firstboot.service
symlink /etc/systemd/system/multi-user.target.wants/pocketap-firstboot.service /etc/systemd/system/pocketap-firstboot.service
set_inode_field /opt/pocketap-image/install.sh mode 0100755
EOF
if grep -v -e "File exists" -e "^debugfs [0-9]" "$WORK/err" | grep -q .; then cat "$WORK/err"; exit 1; fi
debugfs -R "ls -l /opt/pocketap-image" "$WORK/root.ext4" 2>/dev/null | grep -q PocketAP.deb || { echo "Schreiben fehlgeschlagen (Partition voll?)"; exit 1; }
dd if="$WORK/root.ext4" of="$OUT" bs=$SEC seek=$START conv=notrunc status=none
echo "Fertig: $OUT – auf die SD-Karte schreiben (z. B. Raspberry Pi Imager / balenaEtcher), mit Ethernet oder USB starten."
echo "Nach etwa 5 Minuten läuft PocketAP: WLAN „PocketAP“ bzw. http://192.168.7.2:8080 über USB."
