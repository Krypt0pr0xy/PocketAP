"""Settings of the Linux edition, stored as JSON (default /etc/pocketap/settings.json)."""
import ipaddress
import json
import re
import os
import secrets
import string
import threading

_ALPHA = string.ascii_lowercase + string.digits


def _pw(n=10):
    return "".join(secrets.choice(_ALPHA) for _ in range(n))


DEFAULTS = {
    # access point
    "apEnabled": True,
    "wifiIface": "auto",          # auto = first Wi-Fi interface that can do AP mode
    "ssid": "PocketAP",
    "passphrase": "",
    "band5GHz": False,
    "country": "CH",
    "apIp": "192.168.49.1",
    "apPrefix": 24,
    "ipv6": True,                 # ULA prefix + router advertisements on the AP, NAT66
    "nat": True,                  # share the uplink (Ethernet, Wi-Fi, LTE stick) with NAT
    "serveUsb": True,             # USB gadget (BeagleBone usb0/usb1) and USB tethering interfaces
    "serveEthernet": False,
    # files
    "shareDir": "/srv/pocketap",
    "smbEnabled": True,
    "smbUser": "pocket",
    "smbPassword": "",
    "smbGuest": False,
    "shareName": "share",
    "readOnly": False,
    "webPort": 8080,
    "webAuth": True,
    "adminPassword": "",
    # security
    "blocking": True,
    "useDefaultBlocklist": True,
    "customBlocklist": "",
    # radio
    "rtlEnabled": False,
    "rtlPort": 1234,
    # Reticulum
    "rnsEnabled": True,
    "rnsTransport": True,
    "rnsAutoInterface": True,
    "rnsTcpPort": 4242,
    "rnsTestnet": False,          # connect to the public Reticulum testnet when online
    "rnsConnect": "",             # other nodes to connect to over TCP: "host:port, host:port"
    "rnsDisplayName": "PocketAP",
    "rnsPropagation": True,
    "rnodeEnabled": False,
    "rnodePort": "auto",
    "rnodeFrequency": 869525000,
    "rnodeBandwidth": 125000,
    "rnodeSpreadingFactor": 8,
    "rnodeCodingRate": 5,
    "rnodeTxPower": 14,
    # daemon
    "autostart": True,
    "theme": "STANDARD",
    "themeMode": "DARK",
}

# changing one of these needs a restart of the Reticulum stack (the daemon restarts itself)
RNS_KEYS = {k for k in DEFAULTS if k.startswith("rns") or k.startswith("rnode")}


_SYSTEM_DIRS = ("/", "/bin", "/boot", "/dev", "/etc", "/lib", "/proc", "/root", "/run", "/sbin", "/sys", "/usr", "/var")


def valid(k, v):
    """Rejects values that would break (or inject lines into) hostapd, dnsmasq, Samba or Reticulum configs."""
    if isinstance(v, str) and k != "customBlocklist" and any(ord(c) < 32 for c in v):
        return False
    if isinstance(v, int) and not isinstance(v, bool) and k.endswith("Port"):
        return 0 <= v <= 65535 if k == "rnsTcpPort" else 1 <= v <= 65535
    checks = {
        "ssid": lambda: 1 <= len(v.encode()) <= 32,
        "passphrase": lambda: 8 <= len(v) <= 63,
        "adminPassword": lambda: len(v) >= 8,
        "smbPassword": lambda: len(v) >= 4,
        "smbUser": lambda: re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", v) is not None and v != "root",
        "shareName": lambda: re.fullmatch(r"[\w .-]{1,40}", v) is not None,
        "country": lambda: re.fullmatch(r"[A-Z]{2}", v) is not None,
        "wifiIface": lambda: re.fullmatch(r"[\w.-]{1,15}", v) is not None,
        "apIp": lambda: _private_v4(v),
        "apPrefix": lambda: 16 <= v <= 30,
        "shareDir": lambda: v.startswith("/") and os.path.realpath(v) not in _SYSTEM_DIRS
                            and not any(os.path.realpath(v).startswith(d + "/") for d in _SYSTEM_DIRS[1:] if d not in ("/var",))
                            and not os.path.realpath(v).startswith(("/var/lib", "/var/log", "/var/cache")),
        "rnsConnect": lambda: re.fullmatch(r"[\w.:\[\], -]*", v) is not None,
        "rnsDisplayName": lambda: len(v) <= 40,
        "rnodePort": lambda: v == "auto" or re.fullmatch(r"/dev/[\w/.-]+", v) is not None,
    }
    return checks.get(k, lambda: True)()


def _private_v4(v):
    try:
        a = ipaddress.ip_address(v)
    except ValueError:
        return False
    return a.version == 4 and a.is_private and not a.is_loopback


class Settings:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self.data = dict(DEFAULTS)
        if os.path.exists(path):
            try:
                with open(path) as f:
                    self.data.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
            except (OSError, ValueError):
                pass
        changed = False
        for k, n in (("passphrase", 12), ("smbPassword", 8), ("adminPassword", 10)):
            if not self.data.get(k):
                self.data[k] = _pw(n)
                changed = True
        if changed or not os.path.exists(path):
            self.save()

    def __getitem__(self, k):
        return self.data[k]

    def get(self):
        with self._lock:
            return dict(self.data)

    def update(self, values):
        """Applies known keys with the type of the default; returns the keys that changed."""
        changed = set()
        with self._lock:
            for k, v in values.items():
                if k not in DEFAULTS:
                    continue
                d = DEFAULTS[k]
                try:
                    if isinstance(d, bool):
                        v = bool(v)
                    elif isinstance(d, int):
                        v = int(v)
                    else:
                        v = str(v)
                except (TypeError, ValueError):
                    continue
                if not valid(k, v):
                    continue
                if self.data.get(k) != v:
                    self.data[k] = v
                    changed.add(k)
        if changed:
            self.save()
        return changed

    def save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(self.data, f, indent=2, sort_keys=True)
        os.replace(tmp, self.path)

    def public(self):
        """Settings for the GUI (admin only)."""
        return self.get()
