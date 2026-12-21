"""Device discovery like PocketNETScan: ARP scan (raw socket, needs root), names from mDNS, NetBIOS,
UPnP and reverse DNS, manufacturer from the MAC (IEEE list), open TCP ports, Wi-Fi station data.
The web GUI guesses the device type from these facts (same rules as PocketNETScan)."""
import gzip
import ipaddress
import json
import os
import re
import select
import socket
import struct
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

OUI_FILE = os.path.join(os.path.dirname(__file__), "data", "oui.txt.gz")

PORTS = [21, 22, 23, 53, 80, 139, 443, 445, 548, 554, 631, 1883, 3389, 4242, 5000, 5001, 7000, 8008, 8009, 8080,
         8123, 8443, 9100, 32400, 62078]


# ------------------------------------------------------------------ MAC / manufacturer
def norm_mac(mac):
    m = re.sub(r"[^0-9a-fA-F]", "", mac or "").lower()
    return ":".join(m[i:i + 2] for i in range(0, 12, 2)) if len(m) == 12 else ""


def is_random(mac):
    """Locally administered (private Wi-Fi MAC of phones and laptops): belongs to no manufacturer."""
    m = norm_mac(mac)
    return bool(m) and int(m[:2], 16) & 2 != 0


def vendors(macs, path=OUI_FILE):
    """{mac: manufacturer} for the given MACs. Reads the list once per call (no 5 MB dict kept in RAM)."""
    want = {}
    for mac in macs:
        m = norm_mac(mac)
        if m and not is_random(m):
            want.setdefault(m.replace(":", "")[:6].upper(), []).append(mac)
    out = {}
    if not want:
        return out
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for line in f:
                p = line[:6]
                if p in want:
                    for mac in want[p]:
                        out[mac] = line[7:].strip()
    except OSError:
        pass
    return out


# ------------------------------------------------------------------ ARP
def _arp_frame(src_mac, src_ip, dst_ip):
    sm = bytes.fromhex(src_mac.replace(":", ""))
    return (b"\xff" * 6 + sm + b"\x08\x06" + struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1) + sm +
            socket.inet_aton(src_ip) + b"\x00" * 6 + socket.inet_aton(dst_ip))


def parse_arp_reply(frame):
    """(ip, mac) of an ARP reply (or request: senders announce themselves too), else None."""
    if len(frame) < 42 or frame[12:14] != b"\x08\x06":
        return None
    op = struct.unpack("!H", frame[20:22])[0]
    if op not in (1, 2):
        return None
    mac = ":".join(f"{b:02x}" for b in frame[22:28])
    ip = socket.inet_ntoa(frame[28:32])
    return (ip, mac) if ip != "0.0.0.0" else None


def arp_scan(iface, src_ip, prefix, wait=2.0, progress=lambda p: None):
    """Asks every address of the subnet (at most /22) by ARP: answers also come from devices that
    ignore ping (phones, firewalls). {ip: mac}. Needs root (AF_PACKET)."""
    net = ipaddress.ip_network(f"{src_ip}/{max(prefix, 22)}", strict=False)
    try:
        with open(f"/sys/class/net/{iface}/address") as f:
            src_mac = f.read().strip()
        s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0806))
    except (OSError, AttributeError):
        return {}
    found = {}

    def drain():
        while True:
            r, _, _ = select.select([s], [], [], 0)
            if not r:
                return
            try:
                hit = parse_arp_reply(s.recv(128))
            except OSError:
                return
            if hit and ipaddress.ip_address(hit[0]) in net and hit[0] != src_ip:
                found[hit[0]] = hit[1]
    try:
        s.bind((iface, 0x0806))
        hosts = [str(h) for h in net.hosts() if str(h) != src_ip]
        for i, h in enumerate(hosts):
            try:
                s.send(_arp_frame(src_mac, src_ip, h))
            except OSError:
                pass
            if i % 16 == 15:
                time.sleep(0.004)
                drain()
                progress((i + 1) / len(hosts))
        end = time.time() + wait
        while time.time() < end:
            select.select([s], [], [], 0.1)
            drain()
    finally:
        s.close()
    return found


# ------------------------------------------------------------------ UDP name protocols
def udp_burst(targets, payload, wait=1.5, src=None):
    """Sends payload(ip) to every (ip, port), collects answers: [(ip, data)]."""
    out = []
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        if src:
            s.bind((src, 0))
        for ip, port in targets:
            try:
                s.sendto(payload(ip), (ip, port))
            except OSError:
                pass
        end = time.time() + wait
        while (left := end - time.time()) > 0:
            r, _, _ = select.select([s], [], [], left)
            if not r:
                break
            try:
                data, addr = s.recvfrom(4096)
                out.append((addr[0], data))
            except OSError:
                break
    finally:
        s.close()
    return out


def dns_query(name, qtype, qid=0x6D64):
    q = struct.pack("!HHHHHH", qid, 0, 1, 0, 0, 0)
    for label in name.strip(".").split("."):
        b = label.encode()
        q += bytes([len(b)]) + b
    return q + b"\x00" + struct.pack("!HH", qtype, 1)


def read_name(d, p):
    labels, end, jumps = [], -1, 0
    while True:
        n = d[p]
        if n == 0:
            p += 1
            break
        if n & 0xC0 == 0xC0:
            if end < 0:
                end = p + 2
            p = ((n & 0x3F) << 8) | d[p + 1]
            jumps += 1
            if jumps > 20:
                raise IndexError("loop")
        else:
            labels.append(d[p + 1:p + 1 + n].decode("utf-8", "replace"))
            p += n + 1
    return ".".join(labels), (end if end >= 0 else p)


def ptr_answer(d):
    """First PTR answer of a DNS message (name of a reverse lookup), else ""."""
    try:
        qd, an = struct.unpack("!HH", d[4:8])
        p = 12
        for _ in range(qd):
            p = read_name(d, p)[1] + 4
        for _ in range(an):
            _n, p = read_name(d, p)
            t, _c, _ttl, ln = struct.unpack("!HHIH", d[p:p + 10])
            p += 10
            if t == 12:
                return read_name(d, p)[0]
            p += ln
    except (IndexError, struct.error):
        pass
    return ""


def reverse_name(ip):
    return ".".join(reversed(ip.split("."))) + ".in-addr.arpa"


def mdns_names(ips, wait=1.5):
    """Bonjour/Avahi name per host: reverse PTR query sent unicast to port 5353 ("legacy unicast")."""
    res = {}
    for ip, d in udp_burst([(ip, 5353) for ip in ips], lambda ip: dns_query(reverse_name(ip), 12), wait):
        n = ptr_answer(d)
        if n:
            res[ip] = n.rstrip(".")
    return res


def netbios_request():
    name = b"\x20" + b"CK" + b"A" * 30 + b"\x00"  # "*" encoded
    return struct.pack("!HHHHHH", 0x4E53, 0, 1, 0, 0, 0) + name + b"\x00\x21\x00\x01"


def parse_netbios(d):
    """(name, workgroup, mac) of a NetBIOS node status answer, else None."""
    try:
        if len(d) < 12 or not d[2] & 0x80:
            return None
        p = 12
        if d[p] & 0xC0 == 0xC0:
            p += 2
        else:
            while d[p]:
                p += d[p] + 1
            p += 1
        if struct.unpack("!H", d[p:p + 2])[0] != 0x21:
            return None
        p += 10
        count = d[p]
        p += 1
        name = group = ""
        for _ in range(count):
            n = d[p:p + 15].decode("latin-1").rstrip(" \x00")
            suffix, flags = d[p + 15], d[p + 16]
            grp = bool(flags & 0x80)
            if suffix in (0x00, 0x20) and not grp and not name:
                name = n
            if suffix == 0x00 and grp and not group:
                group = n
            p += 18
        mac = ":".join(f"{b:02x}" for b in d[p:p + 6]) if len(d) >= p + 6 else ""
        if mac == "00:00:00:00:00:00":
            mac = ""
        return (name, group, mac) if name or mac else None
    except IndexError:
        return None


def netbios_names(ips, wait=1.5):
    res = {}
    for ip, d in udp_burst([(ip, 137) for ip in ips], lambda _ip: netbios_request(), wait):
        info = parse_netbios(d)
        if info:
            res[ip] = info
    return res


SSDP_REQ = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\n"
            "ST: upnp:rootdevice\r\n\r\n").encode()


def parse_ssdp(d):
    h = {}
    for line in d.decode("utf-8", "replace").split("\r\n")[1:]:
        k, _, v = line.partition(":")
        if v:
            h[k.strip().lower()] = v.strip()
    return h.get("location", ""), h.get("server", "")


def _tag(xml, t):
    m = re.search(rf"<{t}>\s*([^<]*?)\s*</{t}>", xml, re.I)
    return (m.group(1).replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">") if m else "")


def ssdp(src_ips, nets, wait=2.5):
    """UPnP devices (routers, TVs, NAS, cameras): {ip: {"server", "name", "model"}}."""
    answers = {}
    for src in src_ips:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.bind((src, 0))
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(src))
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
            s.sendto(SSDP_REQ, ("239.255.255.250", 1900))
            end = time.time() + wait
            while (left := end - time.time()) > 0:
                r, _, _ = select.select([s], [], [], left)
                if not r:
                    break
                d, addr = s.recvfrom(4096)
                if any(ipaddress.ip_address(addr[0]) in n for n in nets):
                    answers.setdefault(addr[0], parse_ssdp(d))
        except OSError:
            pass
        finally:
            s.close()

    def describe(item):
        ip, (loc, server) = item
        info = {"server": server, "name": "", "model": ""}
        try:
            u = urllib.parse.urlsplit(loc)
            if u.scheme == "http" and u.hostname == ip:
                with urllib.request.urlopen(loc, timeout=2) as r:
                    xml = r.read(65536).decode("utf-8", "replace")
                info["name"] = _tag(xml, "friendlyName")
                info["model"] = " ".join(x for x in (_tag(xml, "manufacturer"), _tag(xml, "modelName")) if x)
        except Exception:
            pass
        return ip, info
    with ThreadPoolExecutor(8) as ex:
        return dict(ex.map(describe, answers.items()))


# ------------------------------------------------------------------ ports, DNS
def tcp_open(ip, port, timeout=0.5):
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def open_ports(ip, ports=PORTS, ex=None):
    own = ex is None
    ex = ex or ThreadPoolExecutor(16)
    try:
        return [p for p, ok in zip(ports, ex.map(lambda p: tcp_open(ip, p), ports)) if ok]
    finally:
        if own:
            ex.shutdown()


def rdns(ip):
    try:
        n = socket.gethostbyaddr(ip)[0]
        return "" if n == ip else n
    except OSError:
        return ""


# ------------------------------------------------------------------ Wi-Fi stations, neighbours
def parse_station_dump(text):
    """`iw dev X station dump` -> {mac: {signal, connected, rx, tx, rate}}."""
    out, cur = {}, None
    for line in (text or "").splitlines():
        m = re.match(r"Station ([0-9a-fA-F:]{17})", line)
        if m:
            cur = out.setdefault(m.group(1).lower(), {})
            continue
        if cur is None:
            continue
        k, _, v = line.strip().partition(":")
        v = v.strip()
        if k == "signal":
            cur["signal"] = int(re.match(r"-?\d+", v).group()) if re.match(r"-?\d+", v) else None
        elif k == "connected time":
            cur["connected"] = int(v.split()[0]) if v.split()[0].isdigit() else None
        elif k == "rx bytes":
            cur["rx"] = int(v) if v.isdigit() else None
        elif k == "tx bytes":
            cur["tx"] = int(v) if v.isdigit() else None
        elif k == "tx bitrate":
            cur["rate"] = v.split(" MBit/s")[0] + " Mbit/s" if "MBit/s" in v else v
    return out


def parse_neigh(text):
    """`ip -j neigh` -> [(iface, ip, mac)] of IPv4 neighbours that answered."""
    out = []
    try:
        for n in json.loads(text or "[]"):
            ip, mac = n.get("dst", ""), n.get("lladdr", "")
            if ":" in ip or not mac or "FAILED" in n.get("state", []) or "INCOMPLETE" in n.get("state", []):
                continue
            out.append((n.get("dev", ""), ip, mac.lower()))
    except ValueError:
        pass
    return out


# ------------------------------------------------------------------ full scan
def scan(nets, progress=lambda p: None, ports=True):
    """nets: [{"iface", "ip", "prefix"}] -> {ip: host}. ARP first, then names, UPnP and ports."""
    hosts = {}
    ipnets = [ipaddress.ip_network(f"{n['ip']}/{max(n['prefix'], 22)}", strict=False) for n in nets]
    for i, n in enumerate(nets):
        def prog(f, i=i):
            progress(int((i + f) * 40 / max(1, len(nets))))
        for ip, mac in arp_scan(n["iface"], n["ip"], n["prefix"], progress=prog).items():
            hosts[ip] = {"ip": ip, "mac": mac, "iface": n["iface"], "foundBy": ["ARP"]}
    progress(40)
    ips = sorted(hosts, key=lambda a: tuple(int(x) for x in a.split(".")))
    with ThreadPoolExecutor(4) as ex:
        f_mdns = ex.submit(mdns_names, ips)
        f_nb = ex.submit(netbios_names, ips)
        f_ssdp = ex.submit(ssdp, [n["ip"] for n in nets], ipnets)
        f_dns = ex.submit(lambda: {ip: rdns(ip) for ip in ips})
        mdns, nb, up, dns = f_mdns.result(), f_nb.result(), f_ssdp.result(), f_dns.result()
    progress(60)
    for ip, d in up.items():
        if ip not in hosts:
            n = next((x for x, net in zip(nets, ipnets) if ipaddress.ip_address(ip) in net), None)
            hosts[ip] = {"ip": ip, "mac": "", "iface": n["iface"] if n else "", "foundBy": ["SSDP"]}
    vend = vendors([h["mac"] for h in hosts.values() if h["mac"]])
    for ip, h in hosts.items():
        h["vendor"] = vend.get(h["mac"], "")
        h["randomMac"] = is_random(h["mac"])
        h["hostname"] = dns.get(ip, "")
        if ip in mdns:
            h["mdns"] = mdns[ip]
            h["foundBy"].append("mDNS")
        if ip in nb:
            h["netbios"], h["workgroup"], m = nb[ip]
            h["foundBy"].append("NetBIOS")
            if not h["mac"] and m:
                h["mac"] = m
        if ip in up:
            h["upnp"] = up[ip]
            if "SSDP" not in h["foundBy"]:
                h["foundBy"].append("SSDP")
    if ports:
        with ThreadPoolExecutor(64) as ex:
            for i, ip in enumerate(ips):
                hosts[ip]["openPorts"] = open_ports(ip, ex=ex)
                progress(60 + (i + 1) * 40 // max(1, len(ips)))
    progress(100)
    return hosts


def wake_on_lan(mac, broadcast="255.255.255.255", iface=None):
    m = norm_mac(mac)
    if not m:
        raise ValueError("ungültige MAC")
    pkt = b"\xff" * 6 + bytes.fromhex(m.replace(":", "")) * 16
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        if iface:
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, iface.encode())
            except OSError:
                pass
        s.sendto(pkt, (broadcast, 9))
    finally:
        s.close()
