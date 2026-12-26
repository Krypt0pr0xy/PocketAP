"""A phone on the USB socket of the board as internet source, and the choice between several sources.

Android: "USB tethering" makes the phone a network card (drivers rndis_host, cdc_ncm, cdc_ether). It gets the role
"Internet" by itself, whatever its name is; the port to the PC (USB gadget) is never taken for a phone.

iPhone: the personal hotspot over USB (driver ipheth) works only after the user has tapped "Trust" once. usbmuxd and
libimobiledevice do the pairing and keep it in /var/lib/lockdown, so the question comes only the first time."""
import json
import os
import threading
import time

from . import ap, dhcp, netcheck, netinfo

ANDROID_VENDORS = {  # USB vendor ids of phone makers
    "18d1", "04e8", "2717", "12d1", "2a70", "22d9", "2d95", "0fce", "22b8", "1004", "0bb4", "2e04", "2ae5", "0b05", "17ef", "19d2", "0e8d", "05c6",
    "2b0e", "1949", "2916", "1782", "29a9", "33f8"}
NET_DRIVERS = ("rndis_host", "cdc_ncm", "cdc_ether")
ADB = ("ff", "42", "01")
PREFERRED = 5            # metric of the one default route PocketAP puts in front of the others


def _read(p):
    try:
        with open(p) as f:
            return f.read().strip()
    except OSError:
        return ""


def _android(d, nets):
    """Is the USB device [d] an Android phone? Network adapters use the same drivers, so more than the driver counts."""
    parts = {tuple(p[:3]) for p in d["parts"]}
    signs = ADB in parts or any(p[3] in ("MTP", "ADB Interface") for p in d["parts"])
    if any(n["driver"] == "rndis_host" for n in nets) or signs:
        return True
    # cdc_ncm / cdc_ether: phone maker, or a made-up MAC address (phones make one up, adapters have their own)
    return d["vendor"] in ANDROID_VENDORS and bool(nets or ("06", "01", "01") in parts) or \
        any(n["driver"] in NET_DRIVERS and n["mac"][:2] and int(n["mac"][:2], 16) & 2 for n in nets)


def _iphone(d):
    """iPhone or iPad with mobile data (the products usbmuxd takes care of)."""
    return d["vendor"] == "05ac" and d["product"][:3] in ("129", "12a")


def pairing(code, out):
    """Output of idevicepair -> paired | locked | trust | denied | absent."""
    if "SUCCESS" in out:
        return "paired"
    if "passcode is set" in out:
        return "locked"
    if "denied the trust dialog" in out:
        return "denied"
    if "No device found" in out or "Could not connect to lockdownd" in out:
        return "absent"
    return "trust"     # "is not paired with this host", "Please accept the trust dialog"


def find_phones(sysfs="/sys/bus/usb/devices"):
    """[{"kind": "android", "name", "iface" ("" = tethering is off), "id"}] of the phones plugged into the board."""
    out = []
    try:
        names = sorted(os.listdir(sysfs))
    except OSError:
        return out
    for n in names:
        p = os.path.join(sysfs, n)
        d = {"vendor": _read(f"{p}/idVendor").lower(), "product": _read(f"{p}/idProduct").lower(), "parts": []}
        if not d["vendor"] or d["vendor"] == "1d6b" or _read(f"{p}/bDeviceClass") == "09":
            continue
        nets = []
        for i in [x for x in names if x.startswith(n + ":")]:
            q = os.path.join(sysfs, i)
            d["parts"].append((_read(f"{q}/bInterfaceClass"), _read(f"{q}/bInterfaceSubClass"), _read(f"{q}/bInterfaceProtocol"), _read(f"{q}/interface")))
            try:
                for net in sorted(os.listdir(f"{q}/net")):
                    drv = os.path.join(q, "driver")
                    nets.append({"iface": net, "driver": os.path.basename(os.path.realpath(drv)) if os.path.exists(drv) else "",
                                 "mac": _read(f"{q}/net/{net}/address")})
            except OSError:
                pass
        if _iphone(d):
            out.append({"kind": "iphone", "name": _read(f"{p}/product") or "iPhone", "iface": next((x["iface"] for x in nets), ""),
                        "id": f"{n}/{_read(f'{p}/devnum')}"})
        elif _android(d, nets):
            out.append({"kind": "android", "name": _read(f"{p}/product") or "Android-Handy", "iface": next((x["iface"] for x in nets), ""),
                        "id": f"{n}/{_read(f'{p}/devnum')}"})
    return out


class PhoneMixin:
    KINDS = ("cable", "phone", "wifi")
    find_phones = staticmethod(find_phones)

    def phone_init(self):
        self.phones = []
        self.dhcp = dhcp.Dhcp(self.r, self.rundir)
        self.phone_dhcp = {}      # iface -> entry of the DHCP client
        self.auto_wan = None      # cable that was the uplink before the phone came, without an own role
        self.pair = ""            # iPhone: result of the last look at the pairing (pairing())
        self._pair_next = 0.0
        self._pair_busy = False
        self.source = None        # port the internet comes from now
        self.sources = {}         # port -> state of the last check
        self._pref = None         # (port, gateway) of the preferred route

    # ------------------------------------------------------------ detection
    def phone_ports(self):
        return [p["iface"] for p in self.phones if p["iface"]]

    def watch_phone(self):
        """Every 2 s: phone plugged in or out, tethering switched on or off."""
        if self.state != "RUNNING":
            return False
        found = [] if self.r.simulate and self.find_phones is find_phones else self.find_phones()
        usb = self.usb_port()
        for p in found:
            if p["iface"] == usb or p["iface"] and self.ap.is_gadget(p["iface"]):
                p["iface"] = ""   # never the port to the PC
        if found == self.phones:
            return False
        before = self.phone_ports()
        for p in found:
            if p["id"] not in [x["id"] for x in self.phones]:
                self.log(f"Handy am USB-Anschluss: {p['name']}")
        self.phones = found
        if self.phone_ports() == before:
            return False
        if self.phone_ports() and not before and not self.tethering():
            d = netinfo.default_uplink(self.r)
            self.auto_wan = d if d and d not in self.phone_ports() and self.s["ifaceRoles"].get(d, {}).get("role", "auto") == "auto" \
                and not self.s["serveEthernet"] and netinfo.classify(d) == "ETHERNET" else None
        self._net_check = 0.0
        self._restart_async()
        return True

    # ------------------------------------------------------------ iPhone
    def iphone_tools(self):
        return self.has_tool("usbmuxd") and self.has_tool("idevicepair")

    def watch_iphone(self, now=None):
        """An iPhone is plugged in and not yet online: look at the pairing in its own thread (it can take seconds) and
        bring up the question "Trust this computer?" on its screen. Once paired it stays so."""
        now = time.monotonic() if now is None else now
        phone_ = next((p for p in self.phones if p["kind"] == "iphone"), None)
        if self.state != "RUNNING" or phone_ is None:
            self.pair, self._pair_next = "", 0.0
            return False
        online = phone_["iface"] and self.source == phone_["iface"]
        if self._pair_busy or online or now < self._pair_next or not self.iphone_tools():
            return False
        self._pair_next = now + (30 if self.pair == "paired" else 5)
        self._pair_busy = True
        threading.Thread(target=self._pair_iphone, daemon=True).start()
        return True

    def _pair_iphone(self):
        try:
            st = pairing(*self.r.run(["idevicepair", "validate"], timeout=20))
            if st in ("trust", "locked"):
                st = pairing(*self.r.run(["idevicepair", "pair"], timeout=20))
            if st == "absent":
                # plugged in before the programs were installed: udev has not started the service for it
                self.r.run(["systemctl", "start", "usbmuxd"])
            if st == "paired" and self.pair != "paired":
                self.log("iPhone gekoppelt")
                if not self.r.simulate:
                    os.sync()   # the pairing is on the card before somebody pulls the plug
            self.pair = st
        finally:
            self._pair_busy = False

    def _iphone_text(self, p):
        if not self.iphone_tools():
            return {"state": "tools", "text": "Für das iPhone fehlen Programme: mit Internet „pocketap packages --install iphone“, ohne Internet das iPhone-Paket hochladen"}
        if p["iface"] and self.source == p["iface"] and self.net["state"] == "online":
            return {"state": "online", "text": "iPhone verbunden, online"}
        if self.pair == "denied":
            return {"state": "denied", "text": "Am iPhone wurde „Nicht vertrauen“ gewählt: ab- und wieder anstecken"}
        if self.pair in ("trust", "locked"):
            return {"state": "trust", "text": "iPhone entsperren und ‚Vertrauen‘ antippen"}
        if self.pair != "paired":
            return {"state": "connecting", "text": "iPhone erkannt, wird verbunden"}
        if not p["iface"] or (self.r.read(f"/sys/class/net/{p['iface']}/carrier") or "").strip() != "1" and not self.gateway_of(p["iface"]):
            return {"state": "hotspot", "text": "Persönlichen Hotspot einschalten"}
        return self._link_text(p["iface"], "iPhone")

    def with_phones(self, s):
        """The phones get the role "Internet" (unless the user gave the port another one)."""
        ports = self.phone_ports()
        if not ports:
            return s
        roles = dict(s["ifaceRoles"])
        if self.auto_wan and not ap.roles_of(s)[2]:
            roles[self.auto_wan] = {"role": "wan"}
        for i in ports:
            # a role left over from a network card with this name does not count: our DHCP server has no business there
            if roles.get(i, {}).get("role", "auto") != "off":
                roles[i] = {"role": "wan"}
        return dict(s, ifaceRoles=roles)

    def serve_phones(self, s):
        """DHCP client on every phone that is an internet source; ends it for the others."""
        want = [i for i in self.phone_ports() if s["ifaceRoles"].get(i, {}).get("role") == "wan"]
        for i in [i for i in self.phone_dhcp if i not in want]:
            self.dhcp.stop(i, self.phone_dhcp.pop(i))
        for i in want:
            if i not in self.phone_dhcp:
                e = self.phone_dhcp[i] = self.dhcp.start(i)
                self.r.run(["ip", "link", "set", i, "up"])
                self.dhcp.ask(i, e)
                self.log(f"Internet vom Handy über {i}")

    def stop_phones(self):
        for i in list(self.phone_dhcp):
            self.dhcp.stop(i, self.phone_dhcp.pop(i))
        self.prefer(None)

    # ------------------------------------------------------------ several sources: order and change-over
    def several(self):
        """PocketAP itself chooses the source: with a phone, and in the mode "WLAN -> USB"."""
        return bool(self.phone_ports()) or self.tethering()

    def source_kind(self, iface):
        return "phone" if iface in self.phone_ports() or self.uplink_kind(iface) == "MOBILE" else "wifi" if iface in self.sta.active or \
            netinfo.classify(iface) == "WIFI" else "cable"

    def ordered_sources(self):
        order = self.s["uplinkOrder"]
        return sorted(ap.roles_of(self.effective())[2], key=lambda i: (order.index(self.source_kind(i)), i))

    def gateway_of(self, iface):
        """Router on this port, or None: no cable, no address, not connected."""
        code, out = self.r.run(["ip", "-j", "route", "show", "default", "dev", iface])
        try:
            return next((r["gateway"] for r in json.loads(out or "[]") if r.get("gateway")), None) if code == 0 else None
        except (ValueError, TypeError):
            return None

    def dns_of(self, iface):
        if iface in self.phone_dhcp:
            ips = self.dhcp.dns(iface, self.phone_dhcp[iface])
        else:
            ips = self.sta.dns(iface)
        return (ips or netcheck.uplink_dns(self.r, iface) or [x for x in [self.gateway_of(iface)] if x])[:3]

    def choose_source(self, check):
        """The first source in the wanted order that has internet; if none has, one with a login page. [check](iface,
        dns) -> (state, portal, date). Returns the result for the chosen source."""
        best, states = None, {}
        for i in self.ordered_sources():
            e = self.sta.active.get(i) or {}
            gw = None if e.get("how") == "wpa" and not e.get("up") else self.gateway_of(i)
            if not gw:
                states[i] = "offline"
                continue
            res = check(i, self.dns_of(i))
            states[i] = res[0]
            if res[0] == "online":
                best = (i, gw, res)
                break
            if res[0] == "captive" and best is None:
                best = (i, gw, res)
        self.sources = states
        if best is None:
            return "offline", "", None
        i, gw, res = best
        if i != self.source:
            self.log(f"Internet jetzt über {i}" + {"phone": " (Handy)", "wifi": " (WLAN)"}.get(self.source_kind(i), " (Kabel)"))
            self._rules_t = 0.0   # its DNS servers
        self.source = i
        self.prefer((i, gw))
        return res

    def prefer(self, to):
        """One default route in front of all others; the ones of the DHCP clients stay as they are."""
        if to == self._pref:
            return
        if self._pref:
            self.r.run(["ip", "route", "del", "default", "via", self._pref[1], "dev", self._pref[0], "metric", str(PREFERRED)])
        if to:
            self.r.run(["ip", "route", "replace", "default", "via", to[1], "dev", to[0], "metric", str(PREFERRED)])
        else:
            self.source = None
        self._pref = to

    def watch_source(self):
        """The cable is out, the phone gone or the WLAN lost: choose again now, not at the next regular check."""
        if self.state != "RUNNING" or not self.source or self.r.simulate:
            return False
        base = f"/sys/class/net/{self.source}"
        if os.path.isdir(base) and (self.r.read(f"{base}/carrier") or "").strip() != "0":
            return False
        self.log(f"Internet über {self.source} ist weg")
        self.prefer(None)
        self._net_check = 0.0
        return True

    # ------------------------------------------------------------ what the user should do
    def phone_state(self):
        """[{"kind", "name", "state", "text", "iface"}] for the web GUI and "pocketap status"."""
        return [dict(self._phone_text(p), kind=p["kind"], name=p["name"], iface=p["iface"]) for p in self.phones]

    def _phone_text(self, p):
        if p["kind"] == "iphone":
            return self._iphone_text(p)
        if not p["iface"]:
            return {"state": "tethering_off", "text": "USB-Tethering am Handy einschalten"}
        return self._link_text(p["iface"], "Android-Handy")

    def _link_text(self, iface, name):
        role = self.effective()["ifaceRoles"].get(iface, {}).get("role")
        if role != "wan":
            return {"state": "unused", "text": f"{name} verbunden, der Anschluss hat eine andere Aufgabe"}
        st = self.sources.get(iface)
        if self.source == iface and self.net["state"] == "online":
            return {"state": "online", "text": f"{name} verbunden, online"}
        if st in ("online", None) and self.source and self.source != iface:
            return {"state": "standby", "text": f"{name} verbunden, in Reserve (Internet kommt über {self.source})"}
        if self.gateway_of(iface):
            return {"state": "connected", "text": f"{name} verbunden, " + ("kein Internet" if st == "offline" else "Internet wird geprüft")}
        return {"state": "connecting", "text": f"{name} erkannt, wartet auf eine Adresse"}
