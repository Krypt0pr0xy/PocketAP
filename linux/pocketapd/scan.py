"""Network scan of an IPv4 subnet (ping + TCP ports), like NetworkScanner.kt."""
import ipaddress
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

PORTS = [21, 22, 23, 53, 80, 139, 443, 445, 548, 554, 631, 1234, 3389, 4242, 5000, 5353, 7000, 8008, 8080, 8443, 9100, 62078]
PORT_NAMES = {21: "FTP", 22: "SSH", 23: "Telnet", 53: "DNS", 80: "HTTP", 139: "NetBIOS", 443: "HTTPS", 445: "SMB",
              548: "AFP", 554: "RTSP", 631: "IPP", 1234: "rtl_tcp", 3389: "RDP", 4242: "Reticulum", 5000: "UPnP",
              5353: "mDNS", 7000: "AirPlay", 8008: "Cast", 8080: "HTTP-Alt", 8443: "HTTPS-Alt", 9100: "Drucker",
              62078: "iPhone-Sync"}


def ping(ip):
    t = time.time()
    try:
        r = subprocess.run(["ping", "-c", "1", "-W", "1", ip], capture_output=True, timeout=3)
        return (ip, int((time.time() - t) * 1000)) if r.returncode == 0 else None
    except Exception:
        return None


def tcp_open(ip, port, timeout=0.4):
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def scan(self_ip, prefix, progress=lambda p: None, ports=PORTS):
    net = ipaddress.ip_network(f"{self_ip}/{max(prefix, 22)}", strict=False)
    hosts = [str(h) for h in net.hosts() if str(h) != self_ip]
    found = []
    with ThreadPoolExecutor(64) as ex:
        for i, r in enumerate(ex.map(ping, hosts)):
            if r:
                found.append(r)
            progress((i + 1) * 50 // max(1, len(hosts)))
        res = []
        for i, (ip, lat) in enumerate(found):
            opened = [p for p, ok in zip(ports, ex.map(lambda p: tcp_open(ip, p), ports)) if ok]
            try:
                name = socket.gethostbyaddr(ip)[0]
            except OSError:
                name = None
            res.append({"ip": ip, "hostname": name, "mac": None, "openPorts": opened, "latencyMs": lat})
            progress(50 + (i + 1) * 50 // max(1, len(found)))
    return res
