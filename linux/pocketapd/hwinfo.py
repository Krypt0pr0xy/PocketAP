"""Hardware status of the device PocketAP runs on (BeagleBone, Raspberry Pi, any Linux) and the speed tests.

Everything is read from /proc and /sys; [root] lets the tests use a fake tree."""
import glob
import os
import re
import shutil
import time
import urllib.request


def _read(path, default=""):
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return default


def _cpu_times(root):
    p = _read(f"{root}/proc/stat").split("\n", 1)[0].split()
    if len(p) < 5 or p[0] != "cpu":
        return None
    v = [int(x) for x in p[1:]]
    idle = v[3] + (v[4] if len(v) > 4 else 0)
    return sum(v), idle


_last_cpu = {}   # root -> (monotonic time, total, idle) of the previous call


def cpu_usage(root="", wait=0.5):
    """CPU busy in percent since the previous call (the hardware page asks every few seconds); the first call
    measures [wait] seconds. Not a short sample during the request: on one core the request itself and the
    other requests of the page would show as 100 %."""
    now, b = time.monotonic(), _cpu_times(root)
    prev = _last_cpu.get(root)
    if not prev or now - prev[0] > 60 or not b:
        a = b
        time.sleep(wait)
        now, b = time.monotonic(), _cpu_times(root)
    else:
        a = prev[1:]
    if b:
        _last_cpu[root] = (now, *b)
    if not a or not b or b[0] == a[0]:
        return None
    return round(max(0.0, 100 * (1 - (b[1] - a[1]) / (b[0] - a[0]))), 1)


def temperatures(root=""):
    out = []
    for z in sorted(glob.glob(f"{root}/sys/class/thermal/thermal_zone*")):
        t = _read(f"{z}/temp").strip()
        if t.lstrip("-").isdigit():
            out.append({"name": _read(f"{z}/type").strip() or os.path.basename(z), "c": round(int(t) / 1000, 1)})
    for h in sorted(glob.glob(f"{root}/sys/class/hwmon/hwmon*")):
        name = _read(f"{h}/name").strip()
        for f in sorted(glob.glob(f"{h}/temp*_input")):
            t = _read(f).strip()
            if t.lstrip("-").isdigit() and not any(x["name"] == name for x in out):
                out.append({"name": name or os.path.basename(h), "c": round(int(t) / 1000, 1)})
    return out


def meminfo(root=""):
    m = {}
    for line in _read(f"{root}/proc/meminfo").splitlines():
        k, _, v = line.partition(":")
        if v.strip().split()[:1] and v.split()[0].isdigit():
            m[k] = int(v.split()[0]) * 1024
    return {"total": m.get("MemTotal", 0), "available": m.get("MemAvailable", m.get("MemFree", 0)),
            "swapTotal": m.get("SwapTotal", 0), "swapFree": m.get("SwapFree", 0)}


def cpu_info(root=""):
    text = _read(f"{root}/proc/cpuinfo")
    model = ""
    for key in ("model name", "Model", "Hardware", "Processor"):
        m = re.search(rf"^{key}\s*:\s*(.+)$", text, re.M)
        if m:
            model = m.group(1).strip()
            break
    cores = len(re.findall(r"^processor\s*:", text, re.M)) or os.cpu_count() or 1
    f = f"{root}/sys/devices/system/cpu/cpu0/cpufreq"
    khz = lambda n: int(_read(f"{f}/{n}").strip() or 0) // 1000 if _read(f"{f}/{n}").strip().isdigit() else None
    return {"model": model, "cores": cores, "mhz": khz("scaling_cur_freq"), "maxMhz": khz("cpuinfo_max_freq"),
            "governor": _read(f"{f}/scaling_governor").strip()}


def board(root=""):
    model = _read(f"{root}/proc/device-tree/model").strip("\x00\n ") or _read(f"{root}/sys/class/dmi/id/product_name").strip()
    os_name = ""
    m = re.search(r'^PRETTY_NAME="?([^"\n]+)', _read(f"{root}/etc/os-release"), re.M)
    if m:
        os_name = m.group(1)
    up = _read(f"{root}/proc/uptime").split()
    return {"model": model, "os": os_name, "kernel": _read(f"{root}/proc/sys/kernel/osrelease").strip(),
            "uptime": int(float(up[0])) if up else None, "load": [float(x) for x in _read(f"{root}/proc/loadavg").split()[:3]]}


def power(root=""):
    """Power supplies the kernel knows (BeagleBone PMIC: tps65217-ac/-usb, Raspberry Pi: under-voltage flag)."""
    out = []
    for p in sorted(glob.glob(f"{root}/sys/class/power_supply/*")):
        online = _read(f"{p}/online").strip()
        item = {"name": os.path.basename(p), "online": online == "1" if online else None}
        uv = _read(f"{p}/voltage_now").strip()
        if uv.isdigit():
            item["volt"] = round(int(uv) / 1e6, 2)
        if _read(f"{p}/type").strip() == "Battery":
            # battery (UPS HAT, power bank with fuel gauge): charge, state and remaining time if the driver knows it
            cap = _read(f"{p}/capacity").strip()
            item["battery"] = {"percent": int(cap) if cap.isdigit() else None, "status": _read(f"{p}/status").strip()}
            for k, f in (("minutesEmpty", "time_to_empty_now"), ("minutesFull", "time_to_full_now")):
                v = _read(f"{p}/{f}").strip()
                if v.isdigit():
                    item["battery"][k] = int(v) // 60
        out.append(item)
    return out


def rpi_throttled(runner):
    """Raspberry Pi: under-voltage / throttling from the firmware (vcgencmd), else None."""
    if not shutil.which("vcgencmd"):
        return None
    code, out = runner.run(["vcgencmd", "get_throttled"])
    m = re.search(r"0x([0-9a-fA-F]+)", out or "")
    if code != 0 or not m:
        return None
    v = int(m.group(1), 16)
    return {"underVoltage": bool(v & 0x1), "throttled": bool(v & 0x4), "underVoltageSinceBoot": bool(v & 0x10000)}


def net_counters(root=""):
    out = []
    for d in sorted(glob.glob(f"{root}/sys/class/net/*")):
        n = os.path.basename(d)
        if n == "lo" or not os.path.isdir(d):
            continue
        num = lambda f: int(_read(f"{d}/{f}").strip()) if _read(f"{d}/{f}").strip().lstrip("-").isdigit() else None
        sp = num("speed")
        out.append({"name": n, "up": _read(f"{d}/operstate").strip() == "up", "speed": sp if sp and sp > 0 else None,
                    "rx": num("statistics/rx_bytes"), "tx": num("statistics/tx_bytes"),
                    "rxErrors": num("statistics/rx_errors"), "txErrors": num("statistics/tx_errors"),
                    "wireless": os.path.isdir(f"{d}/wireless") or os.path.isdir(f"{d}/phy80211")})
    return out


def parse_iw_info(text):
    """`iw dev X info` -> {channel, mhz, width, txpower, type, ssid}"""
    t = text or ""
    g = lambda rx, conv=str: (lambda m: conv(m.group(1)) if m else None)(re.search(rx, t))
    return {"type": g(r"\ttype (\S+)"), "ssid": g(r"\tssid (.+)"), "channel": g(r"channel (\d+)", int),
            "mhz": g(r"channel \d+ \((\d+) MHz\)", int), "width": g(r"width: (\d+) MHz", int),
            "txpower": g(r"txpower ([\d.]+) dBm", float)}


def parse_stations(text):
    """`iw dev X station dump` -> [{mac, signal, txMbit, rxMbit, inactiveMs}]"""
    out = []
    for block in re.split(r"(?=^Station )", text or "", flags=re.M):
        m = re.match(r"Station ([0-9a-fA-F:]{17})", block)
        if not m:
            continue
        g = lambda rx, conv=float: (lambda x: conv(x.group(1)) if x else None)(re.search(rx, block))
        out.append({"mac": m.group(1).lower(), "signal": g(r"signal:\s*(-?\d+)", int),
                    "txMbit": g(r"tx bitrate:\s*([\d.]+)"), "rxMbit": g(r"rx bitrate:\s*([\d.]+)"),
                    "inactiveMs": g(r"inactive time:\s*(\d+)", int)})
    return out


def wifi(runner, ifaces):
    out = []
    for n in ifaces:
        code, info = runner.run(["iw", "dev", n, "info"])
        if code != 0:
            continue
        item = {"name": n, **parse_iw_info(info), "driver": os.path.basename(os.path.realpath(f"/sys/class/net/{n}/device/driver"))
                if os.path.exists(f"/sys/class/net/{n}/device/driver") else ""}
        code, st = runner.run(["iw", "dev", n, "station", "dump"])
        item["stations"] = parse_stations(st) if code == 0 else []
        out.append(item)
    return out


def disk(paths):
    out, seen = [], set()
    for label, p in paths:
        try:
            u = shutil.disk_usage(p)
        except OSError:
            continue
        if (u.total, u.used) in seen:
            continue
        seen.add((u.total, u.used))
        out.append({"label": label, "path": p, "total": u.total, "used": u.used, "free": u.free})
    return out


_dmesg = (-1e9, "")


def snapshot(runner, share_dir="", root=""):
    """Everything for the hardware page."""
    from . import netinfo
    global _dmesg
    if not root and time.monotonic() - _dmesg[0] > 30:   # the kernel log is large, read it at most every 30 s
        _dmesg = (time.monotonic(), netinfo.usb_power_warning(runner.run(["dmesg"])[1]))
    usb = _dmesg[1] if not root else ""
    nets = net_counters(root)
    return {"board": board(root), "cpu": {**cpu_info(root), "usage": cpu_usage(root)}, "temps": temperatures(root),
            "mem": meminfo(root), "disk": [dict(x, path="/") if x["label"] == "System" else x
                     for x in disk([("System", root or "/")] + ([("Freigabe", share_dir)] if share_dir else []))],
            "power": power(root), "rpi": rpi_throttled(runner), "net": nets,
            "wifi": wifi(runner, [x["name"] for x in nets if x["wireless"]]),
            "usbWarning": usb, "time": time.time()}


# ------------------------------------------------------------ internet speed test (from PocketAP itself)
SPEED_HOST = "https://speed.cloudflare.com"


def internet_speed(seconds=6, opener=urllib.request.urlopen):
    """Download and upload from PocketAP to the internet, each for about [seconds]. Mbit/s and ping in ms."""
    res = {"down": None, "up": None, "ping": None}
    ua = {"User-Agent": "PocketAP-speedtest"}
    pings = []
    for _ in range(3):
        t = time.monotonic()
        with opener(urllib.request.Request(f"{SPEED_HOST}/__down?bytes=0", headers=ua), timeout=5) as r:
            r.read()
        pings.append((time.monotonic() - t) * 1000)
    res["ping"] = round(min(pings), 1)
    t0, n = time.monotonic(), 0
    while time.monotonic() - t0 < seconds:    # the server sends at most ~25 MB per request
        with opener(urllib.request.Request(f"{SPEED_HOST}/__down?bytes=25000000", headers=ua), timeout=10) as r:
            while time.monotonic() - t0 < seconds:
                b = r.read(256 * 1024)
                if not b:
                    break
                n += len(b)
    res["down"] = round(n * 8 / (time.monotonic() - t0) / 1e6, 1)
    chunk, t0, n = os.urandom(512 * 1024), time.monotonic(), 0
    while time.monotonic() - t0 < seconds:
        try:
            with opener(urllib.request.Request(f"{SPEED_HOST}/__up", data=chunk, method="POST",
                                               headers={**ua, "Content-Type": "application/octet-stream"}), timeout=20) as r:
                r.read()
        except OSError:
            if not n:
                raise
            break   # slow uplink: what got through so far counts
        n += len(chunk)
    res["up"] = round(n * 8 / (time.monotonic() - t0) / 1e6, 1)
    return res
