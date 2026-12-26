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
    "apSecurity": "wpa2",         # wpa2 | mixed (WPA2 + WPA3) | wpa3
    "apHidden": False,            # do not show the WLAN name
    "apIsolate": False,           # devices in the own WLAN do not see each other
    "txPower": 0,                 # dBm, 0 = driver decides
    # guest WLAN: second network on the same radio, internet only
    "guestEnabled": False,
    "guestSsid": "PocketAP-Gast",
    "guestPassphrase": "",
    "guestIp": "192.168.50.1/24",
    # VPN for all devices: wireguard | openvpn (config file in the state directory), kill switch
    "vpnEnabled": False,
    "vpnType": "wireguard",
    "vpnKill": True,
    "vpnUser": "",
    "vpnPass": "",
    # remote access
    "tailscaleEnabled": False,
    "tailscaleKey": "",
    "zerotierNetwork": "",
    # DNS: auto (from the uplink) | custom (dnsServers) | dot (DNS over TLS, dnsProvider)
    "dnsMode": "auto",
    "dnsServers": "",
    "dnsProvider": "quad9",
    "dnsForce": False,            # devices with their own DNS server are sent to PocketAP (filter cannot be bypassed)
    # devices: [{"mac", "name", "block", "from", "to", "limitMb"}] – blocked, times without internet, daily limit
    "deviceRules": [],
    "usagePerDevice": False,      # data per device (counters; switches the fast path off)
    "dataLimitMb": 0,             # warning when the uplink used more this month (0 = off)
    "qosEnabled": False,          # SQM (cake): keeps calls smooth while others download
    "qosDown": 0,                 # Mbit/s of the uplink (0 = no shaping in this direction)
    "qosUp": 0,
    "portForwards": [],           # [{"name", "proto" (tcp|udp|both), "port", "ip", "toPort"}]
    "upnpEnabled": False,
    "torEnabled": False,          # all devices through Tor
    "uplinkOrder": ["cable", "phone", "wifi"],   # with a phone or in mode "tether": which internet source comes first
    "uplinkPriority": True,       # Ethernet before WLAN before mobile (USB phone, LTE stick)
    "httpsPort": 8443,            # web GUI also over HTTPS (own certificate, 0 = off)
    "ledStatus": True,            # status on the board LEDs (BeagleBone USR0–3)
    "buttonGpio": "",             # "chip:line" of a push button (short: rescue WLAN, 10 s: network back to automatic)
    "ntfyUrl": "",                # notifications, e.g. https://ntfy.sh/my-topic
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
    "rescueAp": True,
    "timezone": "",               # e.g. "Europe/Zurich"; "" = leave the system setting
    # known WLANs for the client role, in order: [{"ssid", "psk"}]; PocketAP switches to the next one in range
    "uplinkShield": "auto",       # web GUI, HTTPS, SMB from the uplink: "on" blocked, "off" open, "auto" blocked in foreign networks
    "mode": "normal",             # "tether": Wi-Fi stick as client -> internet for the PC on the USB port (tether.py)
    "lowPower": True,             # in this mode: save power (board without its own power supply)
    "stickAwake": True,           # rtw88 sticks as client: never let the chip go idle, waking up is what crashes it (sta.py)
    "knownWifis": [],             # own WLAN opens by itself when the client WLAN is not reachable (no lock-out)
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
        "timezone": lambda: v == "" or re.fullmatch(r"[A-Za-z]+(?:[/_+-][A-Za-z0-9_+-]+)*", v) is not None and len(v) <= 40,
        "uplinkOrder": lambda: isinstance(v, list) and sorted(map(str, v)) == ["cable", "phone", "wifi"],
        "mode": lambda: v in ("normal", "tether"),
        "knownWifis": lambda: valid_wifis(v),
        "uplinkShield": lambda: v in ("auto", "on", "off"),
        "apSecurity": lambda: v in ("wpa2", "mixed", "wpa3"),
        "txPower": lambda: 0 <= v <= 30,
        "guestSsid": lambda: 1 <= len(v.encode()) <= 32,
        "guestPassphrase": lambda: 8 <= len(v) <= 63,
        "guestIp": lambda: _private_iface(v),
        "vpnType": lambda: v in ("wireguard", "openvpn"),
        "vpnUser": lambda: len(v) <= 100,
        "vpnPass": lambda: len(v) <= 200,
        "tailscaleKey": lambda: re.fullmatch(r"[\w-]{0,120}", v) is not None,
        "zerotierNetwork": lambda: re.fullmatch(r"([0-9a-f]{16})?", v) is not None,
        "dnsMode": lambda: v in ("auto", "custom", "dot"),
        "dnsServers": lambda: all(_ip(x) for x in re.split(r"[ ,]+", v.strip()) if x),
        "dnsProvider": lambda: v in DOT_PROVIDERS,
        "deviceRules": lambda: valid_rules(v),
        "dataLimitMb": lambda: 0 <= v <= 10_000_000,
        "qosDown": lambda: 0 <= v <= 10000,
        "qosUp": lambda: 0 <= v <= 10000,
        "portForwards": lambda: valid_forwards(v),
        "httpsPort": lambda: 0 <= v <= 65535,
        "buttonGpio": lambda: re.fullmatch(r"(\d{1,2}:\d{1,3})?", v) is not None,
        "ntfyUrl": lambda: v == "" or re.fullmatch(r"https?://[\w.:-]+(/[\w./-]*)?", v) is not None and len(v) <= 200,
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
        if role not in ROLES or set(r) - {"role", "ip", "ssid", "psk", "mac"}:
            return False
        if "mac" in r:
            m = r["mac"]
            if role not in ("wan", "sta") or not isinstance(m, str) or m not in ("", "random") and \
                    (not re.fullmatch(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}", m) or int(m[:2], 16) & 1):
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


# DNS over TLS: (address, TLS name)
DOT_PROVIDERS = {
    "quad9": [("9.9.9.9", "dns.quad9.net"), ("149.112.112.112", "dns.quad9.net")],
    "cloudflare": [("1.1.1.1", "cloudflare-dns.com"), ("1.0.0.1", "cloudflare-dns.com")],
    "mullvad": [("194.242.2.2", "dns.mullvad.net")],
    "google": [("8.8.8.8", "dns.google"), ("8.8.4.4", "dns.google")],
}
_HM = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
_MAC = re.compile(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}")


def _ip(v):
    try:
        ipaddress.ip_address(v)
        return True
    except ValueError:
        return False


def _private_iface(v):
    try:
        ifa = ipaddress.ip_interface(v)
    except ValueError:
        return False
    return ifa.version == 4 and ifa.ip.is_private and 16 <= ifa.network.prefixlen <= 30 \
        and ifa.ip not in (ifa.network.network_address, ifa.network.broadcast_address)


def valid_rules(v):
    if not isinstance(v, list) or len(v) > 200:
        return False
    for r in v:
        if not isinstance(r, dict) or set(r) - {"mac", "name", "block", "from", "to", "limitMb"}:
            return False
        if not isinstance(r.get("mac"), str) or not _MAC.fullmatch(r["mac"]):
            return False
        if not isinstance(r.get("name", ""), str) or len(r.get("name", "")) > 40 or any(ord(c) < 32 for c in r.get("name", "")):
            return False
        if not isinstance(r.get("block", False), bool):
            return False
        f, t = r.get("from", ""), r.get("to", "")
        if not isinstance(f, str) or not isinstance(t, str) or bool(f) != bool(t) or f and not (_HM.fullmatch(f) and _HM.fullmatch(t)):
            return False
        lim = r.get("limitMb", 0)
        if not isinstance(lim, int) or isinstance(lim, bool) or not 0 <= lim <= 10_000_000:
            return False
    return len({r["mac"] for r in v}) == len(v)


def valid_forwards(v):
    if not isinstance(v, list) or len(v) > 50:
        return False
    for f in v:
        if not isinstance(f, dict) or set(f) - {"name", "proto", "port", "ip", "toPort"}:
            return False
        if f.get("proto") not in ("tcp", "udp", "both") or not isinstance(f.get("name", ""), str) or len(f.get("name", "")) > 40 \
                or any(ord(c) < 32 for c in f.get("name", "")):
            return False
        for k in ("port", "toPort"):
            p = f.get(k, 0 if k == "toPort" else None)
            if not isinstance(p, int) or isinstance(p, bool) or not (0 if k == "toPort" else 1) <= p <= 65535:
                return False
        try:
            ip = ipaddress.ip_address(f.get("ip", ""))
        except ValueError:
            return False
        if ip.version != 4 or not ip.is_private:
            return False
    return True


def valid_wifis(v):
    if not isinstance(v, list) or len(v) > 20:
        return False
    for w in v:
        if not isinstance(w, dict) or set(w) - {"ssid", "psk"}:
            return False
        ssid, psk = w.get("ssid"), w.get("psk", "")
        if not isinstance(ssid, str) or not isinstance(psk, str) or not 1 <= len(ssid.encode()) <= 32 \
                or psk and not 8 <= len(psk) <= 63 or any(ord(c) < 32 for c in ssid + psk):
            return False
    return True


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
        self._lock = threading.RLock()   # web GUI, loop and command line may save at the same moment
        self.path = path
        self.data = copy.deepcopy(DEFAULTS)
        if os.path.exists(path):
            try:
                with open(path) as f:
                    self.data.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
            except (OSError, ValueError):
                pass
        changed = False
        for k, n in (("passphrase", 12), ("smbPassword", 8), ("adminPassword", 10), ("guestPassphrase", 10)):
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
                    if k == "users":
                        continue  # users: only through set_user / delete_user
                    if k != "sites":
                        if not valid(k, v):
                            continue
                        v = json.loads(json.dumps(v))
                        if self.data.get(k) != v:
                            self.data[k] = v
                            changed.add(k)
                        continue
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
        with self._lock:
            self._save()

    def _save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(self.data, f, indent=2, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())   # really on the card before it replaces the old file: the plug may be pulled any time
        os.replace(tmp, self.path)
        d = os.open(os.path.dirname(self.path) or ".", os.O_RDONLY)
        try:
            os.fsync(d)
        finally:
            os.close(d)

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

    def replace_users(self, users):
        """All users from a backup (password hashes as they are)."""
        with self._lock:
            self.data["users"] = [dict(u) for u in users]
            self.save()

    def reset(self, keep):
        """Factory settings: defaults with new passwords, [keep] stays (admin password, web port)."""
        with self._lock:
            self.data = copy.deepcopy(DEFAULTS)
            self.data.update(keep)
            for k, n in (("passphrase", 12), ("smbPassword", 8), ("adminPassword", 10), ("guestPassphrase", 10)):
                if not self.data.get(k):
                    self.data[k] = _pw(n)
            self.save()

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
