"""Signature inside the .deb, so one file is enough for an update without internet.

A .deb is an "ar" archive with debian-binary, control.tar.* and data.tar.*. PocketAP's packages have a fourth
member "_pocketapsig" at the end (dpkg and apt ignore it): the Ed25519 signature of all bytes before it. The
private key is only on the build machine, never in git; here are the public keys that are accepted."""
import base64
import os

PUBLIC_KEYS = (  # base64 of the raw 32 bytes; to change the key: add the new one, remove the old one some versions later
    "7rbiFixNLTlcTZ6O+15s9Zv8qoGLnf8CqwlscGnRcP4=",
)
MEMBER = "_pocketapsig"
CONTEXT = b"PocketAP deb v1\0"
MAGIC = b"!<arch>\n"


def members(b):
    """[(name, header offset, data offset, size)]; ValueError if it is not a clean ar archive."""
    if b[:8] != MAGIC:
        raise ValueError("keine .deb-Datei")
    out, i = [], 8
    while i < len(b):
        h = b[i:i + 60]
        size = h[48:58].decode("ascii", "replace").strip()
        if len(h) != 60 or h[58:] != b"`\n" or not size.isdigit() or i + 60 + int(size) > len(b):
            raise ValueError("beschädigte .deb-Datei")
        out.append((h[:16].decode("ascii", "replace").strip().rstrip("/"), i, i + 60, int(size)))
        i += 60 + int(size) + int(size) % 2
    return out


def _key(b64):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    return Ed25519PublicKey.from_public_bytes(base64.b64decode(b64))


def verify(b, keys=None):
    """Raises ValueError unless the package [b] (bytes) is signed by PocketAP and unchanged."""
    from cryptography.exceptions import InvalidSignature
    m = members(b)
    names = [x[0] for x in m]
    if len(m) < 3 or names[0] != "debian-binary" or not names[1].startswith("control.tar") or not names[2].startswith("data.tar"):
        raise ValueError("keine .deb-Datei")
    if names[3:] != [MEMBER]:
        raise ValueError("Paket ist nicht signiert – nur Pakete von PocketAP ab 0.9.0 lassen sich so installieren")
    _, head, data, size = m[3]
    try:
        sig = base64.b64decode(b[data:data + size].strip(), validate=True)
    except ValueError:
        raise ValueError("Signatur unlesbar")
    for k in keys or PUBLIC_KEYS:
        try:
            _key(k).verify(sig, CONTEXT + b[:head])
            return
        except InvalidSignature:
            pass
    raise ValueError("Signatur falsch – das Paket stammt nicht von PocketAP oder wurde verändert")


def sign(path, key_file):
    """Appends the signature to the .deb at [path] (build machine)."""
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    with open(key_file, "rb") as f:
        key = load_pem_private_key(f.read(), None)
    with open(path, "rb") as f:
        b = f.read()
    if any(x[0] == MEMBER for x in members(b)):
        raise ValueError("schon signiert")
    if len(b) % 2:
        b += b"\n"
    data = base64.b64encode(key.sign(CONTEXT + b)) + b"\n"
    data += b"\n" * (len(data) % 2)
    head = f"{MEMBER:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(data):<10}`\n".encode()
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(b + head + data)
    os.replace(tmp, path)
