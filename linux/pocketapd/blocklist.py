"""Domain blocklist (same rules as DomainBlocklist.kt): suffix match, hosts/adblock formats."""
import re

DEFAULTS = [
    "doubleclick.net", "googlesyndication.com", "googleadservices.com", "google-analytics.com",
    "googletagmanager.com", "googletagservices.com", "adservice.google.com", "app-measurement.com",
    "facebook.net", "connect.facebook.net", "graph.facebook.com", "an.facebook.com",
    "ads.yahoo.com", "advertising.com", "adnxs.com", "adsrvr.org", "amazon-adsystem.com",
    "criteo.com", "criteo.net", "taboola.com", "outbrain.com", "scorecardresearch.com",
    "quantserve.com", "hotjar.com", "mixpanel.com", "segment.io", "branch.io", "appsflyer.com",
    "adjust.com", "crashlytics.com", "moatads.com", "pubmatic.com", "rubiconproject.com",
    "openx.net", "casalemedia.com", "smartadserver.com", "yieldmo.com", "unityads.unity3d.com",
    "ads.tiktok.com", "analytics.tiktok.com", "mopub.com", "inmobi.com", "applovin.com",
    "chartboost.com", "vungle.com", "flurry.com", "bat.bing.com", "clarity.ms",
]

_VALID = re.compile(r"^(?=.{1,253}$)([a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?\.)+[a-z0-9-]{2,63}$")


def normalize(d):
    d = d.strip().strip(".").lower()
    return d if _VALID.match(d) else None


def parse(text):
    """Domains from hosts-file lines, plain lists and adblock ||domain^ rules."""
    out = []
    for raw in (text or "").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("!"):
            continue
        if line.startswith("||"):
            line = line[2:].split("^", 1)[0]
        parts = line.split()
        d = parts[1] if len(parts) >= 2 and parts[0] in ("0.0.0.0", "127.0.0.1", "::") else parts[0]
        if d == "localhost" or d.endswith(".local"):
            continue
        n = normalize(d)
        if n:
            out.append(n)
    return out


def domains(settings):
    s = set(parse(settings.get("customBlocklist", "")))
    if settings.get("useDefaultBlocklist", True):
        s.update(DEFAULTS)
    return sorted(s)


def is_blocked(host, blocked):
    h = normalize(host or "")
    while h:
        if h in blocked:
            return True
        if "." not in h:
            return False
        h = h.split(".", 1)[1]
    return False


def dnsmasq_conf(blocked):
    """address=/domain/ lines: the domain and every subdomain answer 0.0.0.0 / ::."""
    return "".join(f"address=/{d}/0.0.0.0\naddress=/{d}/::\n" for d in blocked)
