"""Settings of the Linux edition, stored as JSON (default /etc/pocketap/settings.json)."""
import copy
import hashlib
import hmac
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
    "autoUpdate": True,           # install new versions by itself, at night (autoUpdateHour, local time)
    "autoUpdateHour": 3,
    "rescueAp": True,             # own WLAN opens by itself when the client WLAN is not reachable (no lock-out)
    "chatPort": 8081,             # own web GUI just for the Reticulum chat (0 = off)
    "chatSignup": True,           # people in the PocketAP network may create a chat account there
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
    # network roles per interface: {"eth1": {"role": "lan", "ip": "192.168.50.1/24"}, "wlan1": {"role": "wan"}}
    # roles: ap, wan (internet uplink), lan (own network with DHCP, DNS filter, NAT), services (only the
    # PocketAP services on the existing address), off. Not listed = automatic (as before).
    "ifaceRoles": {},
    # saved locations: [{"name", "roles" (like ifaceRoles), "gatewayMac"}]; recognised by the MAC of the
    # router on the uplink and loaded automatically. setupDone: the setup assistant was finished once.
    "sites": [],
    "site": "",
    "setupDone": False,
    # web GUI users besides admin: [{"name", "pw" (pbkdf2), "display"}] – files + own LXMF address
    "users": [],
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
        return 0 <= v <= 65535 if k in ("rnsTcpPort", "chatPort") else 1 <= v <= 65535
    checks = {
        "ssid": lambda: 1 <= len(v.encode()) <= 32,
        "passphrase": lambda: 8 <= len(v) <= 63,
        "adminPassword": lambda: len(v) >= 8,
        "smbPassword": lambda: len(v) >= 4,
        "smbUser": lambda: re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", v) is not None and v != "root",
        "shareName": lambda: re.fullmatch(r"[\w .-]{1,40}", v) is not None,
        "country": lambda: re.fullmatch(r"[A-Z]{2}", v) is not None,
        "site": lambda: len(v) <= 32,
        "wifiIface": lambda: re.fullmatch(r"[\w.-]{1,15}", v) is not None,
        "apIp": lambda: _private_v4(v),
        "apPrefix": lambda: 16 <= v <= 30,
        "shareDir": lambda: v.startswith("/") and os.path.realpath(v) not in _SYSTEM_DIRS
                            and not any(os.path.realpath(v).startswith(d + "/") for d in _SYSTEM_DIRS[1:] if d not in ("/var",))
                            and not os.path.realpath(v).startswith(("/var/lib", "/var/log", "/var/cache")),
        "rnsConnect": lambda: re.fullmatch(r"[\w.:\[\], -]*", v) is not None,
        "rnsDisplayName": lambda: len(v) <= 40,
        "autoUpdateHour": lambda: 0 <= v <= 23,
        "rnodePort": lambda: v == "auto" or re.fullmatch(r"/dev/[\w/.-]+", v) is not None,
    }
    return checks.get(k, lambda: True)()


ROLES = ("ap", "wan", "sta", "lan", "services", "off")
USER_RE = re.compile(r"[a-z_][a-z0-9_-]{0,23}")


def valid_roles(v, ap_net=None):
    """{iface: {"role", "ip"?}}: known roles, one AP, LAN networks private, distinct and not the AP network."""
    if not isinstance(v, dict) or len(v) > 32:
        return False
    nets = [ap_net] if ap_net else []
    aps = 0
    for name, r in v.items():
        if not isinstance(name, str) or not re.fullmatch(r"[\w.-]{1,15}", name) or not isinstance(r, dict):
            return False
        role = r.get("role")
        if role not in ROLES or set(r) - {"role", "ip", "ssid", "psk"}:
            return False
        if role == "sta":
            ssid, psk = r.get("ssid", ""), r.get("psk", "")
            if not isinstance(ssid, str) or not isinstance(psk, str) or not 1 <= len(ssid.encode()) <= 32 \
                    or psk and not 8 <= len(psk) <= 63 or "ip" in r:
                return False
            continue
        if "ssid" in r or "psk" in r:
            return False
        aps += role == "ap"
        if role == "lan":
            try:
                ifa = ipaddress.ip_interface(str(r.get("ip", "")))
            except ValueError:
                return False
            if ifa.version != 4 or not ifa.ip.is_private or not 16 <= ifa.network.prefixlen <= 30 \
                    or ifa.ip in (ifa.network.network_address, ifa.network.broadcast_address):
                return False
            if any(ifa.network.overlaps(n) for n in nets):
                return False
            nets.append(ifa.network)
        elif "ip" in r:
            return False
    return aps <= 1


def valid_sites(v, ap_net=None):
    if not isinstance(v, list) or len(v) > 20:
        return False
    names = set()
    for x in v:
        if not isinstance(x, dict) or set(x) - {"name", "roles", "gatewayMac"}:
            return False
        n, mac = x.get("name"), x.get("gatewayMac", "")
        if not isinstance(n, str) or not 1 <= len(n) <= 32 or any(ord(c) < 32 for c in n) or n in names:
            return False
        if not isinstance(mac, str) or mac and not re.fullmatch(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}", mac):
            return False
        if not valid_roles(x.get("roles"), ap_net):
            return False
        names.add(n)
    return True


def hash_pw(pw, salt=None, rounds=200_000):
    salt = salt or secrets.token_hex(8)
    return f"pbkdf2${rounds}${salt}${hashlib.pbkdf2_hmac('sha256', pw.encode(), salt.encode(), rounds).hex()}"


def check_pw(pw, stored):
    try:
        _, rounds, salt, _h = stored.split("$")
        return hmac.compare_digest(hash_pw(pw, salt, int(rounds)), stored)
    except (ValueError, AttributeError):
        return False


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
        self.data = copy.deepcopy(DEFAULTS)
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
                if isinstance(d, list):
                    if k != "sites":
                        continue  # users: only through set_user / delete_user
                    net = ipaddress.ip_network(f"{self.data['apIp']}/{self.data['apPrefix']}", strict=False)
                    if not valid_sites(v, net):
                        continue
                    v = [{"name": x["name"], "roles": {n: dict(r) for n, r in x["roles"].items()},
                          "gatewayMac": x.get("gatewayMac", "")} for x in v]
                    if self.data.get(k) != v:
                        self.data[k] = v
                        changed.add(k)
                    continue
                if isinstance(d, dict):
                    net = ipaddress.ip_network(f"{self.data['apIp']}/{self.data['apPrefix']}", strict=False)
                    if not valid_roles(v, net):
                        continue
                    v = {n: dict(r) for n, r in v.items()}
                    if self.data.get(k) != v:
                        self.data[k] = v
                        changed.add(k)
                    continue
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
        """Settings for the GUI (admin only): users without password hashes."""
        d = self.get()
        d["users"] = [{"name": u["name"], "display": u.get("display", ""), "chatOnly": bool(u.get("chatOnly"))} for u in d.get("users", [])]
        return d

    # ------------------------------------------------------------ users
    def users(self):
        with self._lock:
            return [dict(u) for u in self.data.get("users", [])]

    def set_user(self, name, password=None, display=None, chat_only=None):
        """Creates or changes a user; returns True if it is new. [chat_only]: account from the chat page,
        only for the chat (no files, no Samba, no login in the main web GUI)."""
        name = str(name).strip().lower()
        if not USER_RE.fullmatch(name) or name in ("admin", "root", self.data["smbUser"]):
            raise ValueError("Ungültiger Benutzername (a–z, 0–9, _ und -, nicht admin oder der Freigabe-Benutzer)")
        if display is not None and (len(display) > 40 or any(ord(c) < 32 for c in display)):
            raise ValueError("Anzeigename zu lang")
        with self._lock:
            users = self.data.setdefault("users", [])
            u = next((x for x in users if x["name"] == name), None)
            if u is None:
                if not password or len(password) < 8:
                    raise ValueError("Passwort: mindestens 8 Zeichen")
                if len(users) >= 50:
                    raise ValueError("Höchstens 50 Benutzer")
                u = {"name": name, "pw": "", "display": ""}
                users.append(u)
                new = True
            else:
                new = False
            if password is not None:
                if len(password) < 8:
                    raise ValueError("Passwort: mindestens 8 Zeichen")
                u["pw"] = hash_pw(password)
            if display is not None:
                u["display"] = display.strip()
            if chat_only is not None:
                u["chatOnly"] = bool(chat_only)
            self.save()
            return new

    def delete_user(self, name):
        with self._lock:
            users = self.data.get("users", [])
            n = len(users)
            self.data["users"] = [u for u in users if u["name"] != name]
            if len(self.data["users"]) == n:
                raise LookupError("Benutzer nicht gefunden")
            self.save()

    def file_users(self):
        """Users with file access (Samba, main web GUI): not the chat-only accounts."""
        return [u for u in self.users() if not u.get("chatOnly")]

    def check_user(self, name, password):
        u = next((x for x in self.users() if x["name"] == name), None)
        return bool(u) and check_pw(password, u["pw"])
