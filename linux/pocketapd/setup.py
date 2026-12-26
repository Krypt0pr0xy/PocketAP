"""Setup assistant: suggests a role for every network port, the way most people want it.

Wi-Fi -> access point, the port that got an address by DHCP (or has the default route) -> internet
uplink, the BeagleBone's USB connection (usb0) -> direct network for the PC with address and internet,
every further network card -> an own subnet with DHCP and NAT."""
import ipaddress

GADGET_IP = "192.168.7.2/24"  # address of the BeagleBone on its USB connection (unchanged for the users)


def is_gadget(p):
    """USB connection of the board to a PC (USB gadget), not a USB network adapter plugged into it."""
    return p["name"].startswith(("usb", "rndis")) and p.get("bus") != "pci" and not p.get("phone")


def next_subnet(used, start=10):
    """First free 10.x.0.1/24 that overlaps none of [used]."""
    for x in range(start, 250):
        n = ipaddress.ip_network(f"10.{x}.0.0/24")
        if not any(n.overlaps(u) for u in used):
            used.append(n)
            return f"10.{x}.0.1/24"
    raise ValueError("kein freies Netz")


def suggest(ports, default_dev=None, ap_net=None):
    """ports: [{name, kind, wireless, apCapable, ips, bus, up}] -> (roles, reasons {iface: text})."""
    roles, why = {}, {}
    used = [ap_net] if ap_net else []
    for p in ports:
        if is_gadget(p):
            continue  # its own address is the one it keeps
        for ip in p.get("ips") or []:
            try:
                used.append(ipaddress.ip_interface(f"{ip}/24").network)
            except ValueError:
                pass
    wifi = [p for p in ports if p.get("wireless") or p["kind"] == "WIFI"]
    ap = next((p for p in wifi if p.get("apCapable", True)), None)
    if ap:
        roles[ap["name"]] = {"role": "ap"}
        why[ap["name"]] = "WLAN → eigenes WLAN (Access Point)"
    for p in ports:
        if p.get("phone"):
            roles[p["name"]], why[p["name"]] = {"role": "wan"}, "Handy mit USB-Tethering → Internet"
    names = {p["name"] for p in ports}
    wired = [p for p in ports if p not in wifi and not is_gadget(p) and p["kind"] in ("ETHERNET", "USB", "MOBILE")]
    wan = default_dev if default_dev in names and default_dev != (ap or {}).get("name") else None
    if not wan and not any(p.get("phone") for p in ports):
        wan = next((p["name"] for p in wired if p.get("ips")), None)
    if wan:
        roles[wan] = {"role": "wan"}
        why[wan] = "bekommt eine Adresse (DHCP) → Internet, wird an alle Netze weitergegeben"
    for p in ports:
        n = p["name"]
        if n in roles:
            continue
        if is_gadget(p):
            ip = GADGET_IP if not any(ipaddress.ip_interface(GADGET_IP).network.overlaps(u) for u in used if u) else next_subnet(used)
            roles[n] = {"role": "lan", "ip": ip}
            why[n] = "USB-Direktverbindung → PC bekommt Adresse und Internet"
        elif p in wired:
            roles[n] = {"role": "lan", "ip": next_subnet(used)}
            why[n] = f"weitere Netzwerkkarte → eigenes Subnetz {ipaddress.ip_interface(roles[n]['ip']).network}"
    return roles, why
