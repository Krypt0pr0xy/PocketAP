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


VIRTUAL = ("lo", "pa-", "docker", "br-", "veth", "virbr", "vnet", "tailscale", "zt")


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
        # pa-…: helpers PocketAP puts on a stick itself
        return sorted(n for n in os.listdir(sysfs) if os.path.isdir(os.path.join(sysfs, n, "wireless")) and not n.startswith("pa-"))
    except OSError:
        return []


def driver(name, sysfs="/sys/class/net"):
    """Kernel driver of a port, or ""."""
    p = os.path.join(sysfs, name, "device", "driver")
    return os.path.basename(os.path.realpath(p)) if os.path.exists(p) else ""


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


# Kernel messages about USB trouble. Three different things, told apart:
#  power:  the port itself reports a voltage drop or too much current (certain)
#  stick:  the Wi-Fi driver gets no answer from the stick (driver, crash of the stick, cable – or power, not certain)
#  device: something does not even log in at the port (cable, defect, power)
_USB_DIP = re.compile(r"VBUS_ERROR in a_host|over-?current (?:condition|change)|overcurrent (?:condition|change)", re.I)
_USB_OFF = re.compile(r"VBUS_ERROR|over-?current|overcurrent", re.I)
_USB_STICK = re.compile(r"mac power on failed|failed to power on mac|failed to download firmware|invalid fw checksum|failed to leave (?:ips|idle) state|leave idle state failed"
                        r"|(?:status|failed with|error|ret)[:=]? ?-71\b", re.I)
_USB_DEVICE = re.compile(r"device descriptor read.*error|unable to enumerate|device not accepting address", re.I)
_USB_NEW = re.compile(r"New USB device found|new (?:high|full|low|super)-speed USB device", re.I)
_STAMP = re.compile(r"^\[\s*(\d+\.\d+)\]")
DIP_REPORT = 2 * 3600   # s: how long a voltage drop is shown after it happened


_USB_HUNG = re.compile(r"mac power on failed|failed to download firmware|failed to leave ips state|invalid fw checksum", re.I)


def stick_hangs(text):
    """The Wi-Fi stick has crashed for good: the driver cannot start it again (three messages since the last device logged in;
    one failed start writes up to two, and a single one happens on sticks that go on working).
    More attempts do not help and can block the kernel, only unplugging does. No reset over "authorized": that hung in
    the kernel on the BeagleBone until a reboot."""
    lines = (text or "").splitlines()
    last_new = max((i for i, l in enumerate(lines) if _USB_NEW.search(l)), default=-1)
    return sum(1 for l in lines[last_new + 1:] if _USB_HUNG.search(l)) >= 3


def _uptime():
    try:
        return float(_read("/proc/uptime").split()[0])
    except (ValueError, IndexError):
        return None


def usb_problems(text, now=None):
    """[{"kind", "title", "text"}] from the kernel log (dmesg), most important first.

    A voltage drop makes the device log in again right after it, so it counts for two hours, also when everything
    works again. The other messages only count if no device has logged in since. [now]: seconds since boot."""
    now = _uptime() if now is None else now
    lines = (text or "").splitlines()
    last_new = max((i for i, l in enumerate(lines) if _USB_NEW.search(l)), default=-1)
    recent = lines[last_new + 1:]
    out = []
    dips = []
    for l in lines:
        if _USB_DIP.search(l):
            m = _STAMP.match(l)
            age = now - float(m.group(1)) if m and now is not None else 0
            if 0 <= age <= DIP_REPORT:
                dips.append(age)
    hub = "Einen USB-Hub mit eigenem Netzteil oder ein stärkeres Netzteil für das Gerät verwenden."
    if dips:
        ago = min(dips)
        when = "gerade eben" if ago < 90 else f"vor {round(ago / 60)} min" if ago < 5400 else f"vor {round(ago / 3600)} h"
        out.append({"kind": "power", "title": "USB: Stromeinbruch",
                    "text": f"Die Spannung am USB-Anschluss ist eingebrochen (zuletzt {when}"
                            + (f", {len(dips)}×" if len(dips) > 1 else "") + "). Angeschlossene Sticks starten dabei neu. " + hub})
    elif any(_USB_OFF.search(l) for l in recent):
        out.append({"kind": "power", "title": "USB: zu wenig Strom",
                    "text": "Der USB-Anschluss hat sich wegen zu hohem Stromverbrauch abgeschaltet – angeschlossene Netzwerkkarten "
                            "und WLAN-Sticks sind dadurch unsichtbar. " + hub + " Danach den Hub neu einstecken."})
    if any(_USB_STICK.search(l) for l in recent if not _USB_DEVICE.search(l)):
        out.append({"kind": "stick", "title": "WLAN-Stick antwortet nicht",
                    "text": "Der Treiber bekommt keine Antwort vom Stick (USB-Fehler im Kernel-Log). Das ist meist der Treiber oder ein "
                            "abgestürzter Stick: aus- und wieder einstecken."
                            + ("" if out else " Ein Stromeinbruch wurde nicht gemeldet.")})
    if any(_USB_DEVICE.search(l) for l in recent):
        out.append({"kind": "device", "title": "USB-Gerät meldet sich nicht an",
                    "text": "Ein USB-Gerät wird nicht erkannt: anderes Kabel oder anderen Anschluss probieren"
                            + (", oder es bekommt zu wenig Strom." if not out else ".")})
    return out


def usb_warning(text, now=None):
    """The most important USB problem as one text, or ""."""
    return next((f"{p['title']} – {p['text']}" for p in usb_problems(text, now)), "")
