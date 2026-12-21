"""Network interfaces of the machine (ip -j addr) and their role, like Interfaces.kt in the app."""
import ipaddress
import re
import json
import os

KIND_LABEL = {
    "AP": "WLAN-Access-Point",
    "USB": "USB (Gadget/Tethering)",
    "ETHERNET": "Ethernet",
    "WIFI": "WLAN (Uplink)",
    "MOBILE": "Mobilfunk",
    "VPN": "VPN",
    "OTHER": "Sonstige",
}


def classify(name, ap_iface=None):
    if ap_iface and name == ap_iface:
        return "AP"
    if name.startswith(("usb", "rndis", "ncm")):
        return "USB"
    if name.startswith(("eth", "enx", "end", "enp", "eno", "ens")):
        return "ETHERNET"
    if name.startswith(("wlan", "wlp", "wlx", "uap")):
        return "WIFI"
    if name.startswith(("wwan", "ppp", "rmnet", "wwp")):
        return "MOBILE"
    if name.startswith(("tun", "wg", "tap", "ipsec")):
        return "VPN"
    return "OTHER"


def parse_ip_addr(text, ap_iface=None):
    """Parses `ip -j addr` into [{name, ip, prefix, kind, up, v6}] (loopback left out)."""
    out = []
    for i in json.loads(text or "[]"):
        name = i.get("ifname", "")
        if name == "lo" or "LOOPBACK" in i.get("flags", []):
            continue
        up = "UP" in i.get("flags", []) and i.get("operstate") != "DOWN"
        for a in i.get("addr_info", []):
            fam = a.get("family")
            if fam not in ("inet", "inet6"):
                continue
            ip = a.get("local", "")
            v6 = fam == "inet6"
            if v6 and ip.startswith("fe80"):
                ip = f"{ip}%{name}"
            out.append({"name": name, "ip": ip, "prefix": a.get("prefixlen", 0),
                        "kind": classify(name, ap_iface), "up": up, "v6": v6,
                        "linkLocal": v6 and ip.startswith("fe80")})
    kinds = list(KIND_LABEL)
    out.sort(key=lambda n: (kinds.index(n["kind"]), n["name"], n["v6"], n["linkLocal"]))
    return out


VIRTUAL = ("lo", "docker", "br-", "veth", "virbr", "vnet", "tailscale", "zt")


def parse_ports(text):
    """Network ports that can get a role (all with or without address): [{name, kind, up, mac}]."""
    out = []
    for i in json.loads(text or "[]"):
        name = i.get("ifname", "")
        if not name or name.startswith(VIRTUAL) or "LOOPBACK" in i.get("flags", []) or name == "uap0":
            continue
        out.append({"name": name, "kind": classify(name), "up": "UP" in i.get("flags", []) and i.get("operstate") != "DOWN",
                    "mac": i.get("address", ""), "ips": [a.get("local") for a in i.get("addr_info", [])
                                                        if a.get("family") == "inet"]})
    return sorted(out, key=lambda p: p["name"])


def list_ports(runner):
    code, text = runner.run(["ip", "-j", "addr"])
    try:
        return parse_ports(text) if code == 0 else []
    except ValueError:
        return []


def list_interfaces(runner, ap_iface=None):
    code, text = runner.run(["ip", "-j", "addr"])
    if code != 0:
        return []
    try:
        return parse_ip_addr(text, ap_iface)
    except ValueError:
        return []


def default_uplink(runner):
    """Interface of the default route (IPv4), or None."""
    code, text = runner.run(["ip", "-j", "route", "show", "default"])
    try:
        routes = json.loads(text) if code == 0 and text.strip() else []
    except ValueError:
        routes = []
    return routes[0].get("dev") if routes else None


def in_subnet(ip, net, prefix):
    try:
        a = ipaddress.ip_address(ip.split("%")[0].strip("[]"))
        n = ipaddress.ip_network(f"{net.split('%')[0]}/{prefix}", strict=False)
        return a.version == n.version and a in n
    except ValueError:
        return False


def url_host(ip):
    return "[" + ip.replace("%", "%25") + "]" if ":" in ip else ip


def wifi_ifaces(sysfs="/sys/class/net"):
    try:
        return sorted(n for n in os.listdir(sysfs) if os.path.isdir(os.path.join(sysfs, n, "wireless")))
    except OSError:
        return []


def usb_devices(sysfs="/sys/bus/usb/devices"):
    """[(vendor, product, name)] of attached USB devices (hex ids)."""
    out = []
    try:
        for d in sorted(os.listdir(sysfs)):
            p = os.path.join(sysfs, d)
            try:
                with open(os.path.join(p, "idVendor")) as f:
                    v = f.read().strip()
                with open(os.path.join(p, "idProduct")) as f:
                    pr = f.read().strip()
            except OSError:
                continue
            name = ""
            for fn in ("manufacturer", "product"):
                try:
                    with open(os.path.join(p, fn)) as f:
                        name += f.read().strip() + " "
                except OSError:
                    pass
            if v.lower() == "1d6b":
                continue  # Linux root hubs
            out.append((v.lower(), pr.lower(), name.strip()))
    except OSError:
        pass
    return out


def _read(path, default=""):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def port_details(name, runner=None, sysfs="/sys/class/net"):
    """Hardware facts of a port for the GUI: wireless, AP-capable, driver, USB, speed, cable."""
    base = os.path.join(sysfs, name)
    dev = os.path.realpath(os.path.join(base, "device")) if os.path.exists(os.path.join(base, "device")) else ""
    wireless = os.path.isdir(os.path.join(base, "wireless")) or os.path.exists(os.path.join(base, "phy80211"))
    if not os.path.isdir(base):  # demo / simulated system
        wireless = classify(name) == "WIFI"
    speed = _read(os.path.join(base, "speed"), "")
    d = {
        "wireless": wireless,
        "driver": os.path.basename(os.path.realpath(os.path.join(base, "device", "driver"))) if dev else "",
        "bus": "usb" if "/usb" in dev else "pci" if "/pci" in dev else "sdio" if "mmc" in dev else ("platform" if dev else "virtual"),
        "speed": int(speed) if speed.lstrip("-").isdigit() and int(speed) > 0 else None,
        "carrier": _read(os.path.join(base, "carrier"), "") == "1",
        "apCapable": wireless,
    }
    if wireless and runner is not None:
        phy = os.path.basename(os.path.realpath(os.path.join(base, "phy80211"))) if os.path.exists(os.path.join(base, "phy80211")) else ""
        if phy:
            code, out = runner.run(["iw", "phy", phy, "info"])
            if code == 0:
                modes = out.split("Supported interface modes:")[-1].split("Band")[0] if "Supported interface modes:" in out else ""
                d["apCapable"] = "* AP" in modes
                d["band5"] = "Band 2:" in out
        code, out = runner.run(["iw", "dev", name, "link"])
        if code == 0 and "Connected to" in out:
            m = re.search(r"SSID: (.*)", out)
            sig = re.search(r"signal: (-?\d+)", out)
            d["link"] = {"ssid": m.group(1).strip() if m else "", "signal": int(sig.group(1)) if sig else None}
    return d


def parse_wifi_scan(text):
    """`iw dev X scan` -> [{ssid, signal, secure, freq}], strongest first, one per SSID."""
    nets, cur = {}, None
    for line in (text or "").splitlines():
        if line.startswith("BSS "):
            cur = {"ssid": "", "signal": -100, "secure": False, "freq": 0}
            continue
        if cur is None:
            continue
        s = line.strip()
        if s.startswith("SSID:"):
            cur["ssid"] = s[5:].strip()
            if cur["ssid"] and (cur["ssid"] not in nets or nets[cur["ssid"]]["signal"] < cur["signal"]):
                nets[cur["ssid"]] = cur
        elif s.startswith("signal:"):
            m = re.search(r"-?\d+(\.\d+)?", s)
            cur["signal"] = int(float(m.group())) if m else -100
        elif s.startswith("freq:"):
            m = re.search(r"\d+", s)
            cur["freq"] = int(m.group()) if m else 0
        elif s.startswith(("RSN:", "WPA:")) or "Privacy" in s and s.startswith("capability"):
            cur["secure"] = True
    return sorted(nets.values(), key=lambda n: -n["signal"])


# kernel messages of a USB port that switched off or of a device that does not get enough power
_USB_OFF = re.compile(r"VBUS_ERROR|over-?current|overcurrent", re.I)
_USB_WEAK = re.compile(r"mac power on failed|failed to power on|status: -71|error -71|device descriptor read.*error|unable to enumerate", re.I)
_USB_NEW = re.compile(r"New USB device found|new (?:high|full|low|super)-speed USB device", re.I)


def usb_power_warning(text):
    """Plain-language warning from the kernel log (dmesg) when USB devices lack power, or "".
    Only problems after the last successfully connected USB device count."""
    lines = text.splitlines()[-400:]
    last_new = max((i for i, l in enumerate(lines) if _USB_NEW.search(l)), default=-1)
    recent = lines[last_new + 1:]
    if any(_USB_OFF.search(l) for l in recent):
        return ("Der USB-Anschluss hat sich wegen zu hohem Stromverbrauch abgeschaltet – angeschlossene Netzwerkkarten "
                "und WLAN-Sticks sind dadurch unsichtbar. Einen USB-Hub mit eigenem Netzteil verwenden und den Hub neu einstecken "
                "(oder das Gerät neu starten).")
    if any(_USB_WEAK.search(l) for l in recent):
        return ("Ein USB-Gerät bekommt zu wenig Strom (USB-Fehler im Kernel-Log). Einen USB-Hub mit eigenem Netzteil "
                "verwenden oder weniger Geräte gleichzeitig anschließen.")
    return ""
