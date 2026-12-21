#!/usr/bin/env python3
"""Builds docs/screens.png (phone) and docs/webui.png (desktop) from the web GUI test screenshots.
The Android app and the Linux edition show the same web GUI.

    cd linux && PA_SHOTS=../docs/menus python3 -m unittest tests.test_webui
    python3 scripts/make-web-docs.py
"""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
MENUS = ROOT / "docs/menus"


def frame(path, w, h, radius):
    im = Image.open(path).convert("RGBA")
    im = im.resize((w, round(im.height * w / im.width)), Image.LANCZOS).crop((0, 0, w, h))
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius, fill=255)
    im.putalpha(mask)
    return im


def sheet(names, w, h, gap, cols, radius):
    files = [MENUS / n for n in names]
    rows = (len(files) + cols - 1) // cols
    out = Image.new("RGBA", (cols * w + (cols + 1) * gap, rows * h + (rows + 1) * gap), (0, 0, 0, 0))
    for i, f in enumerate(files):
        out.alpha_composite(frame(f, w, h, radius), (gap + (i % cols) * (w + gap), gap + (i // cols) * (h + gap)))
    return out


phone = ["web_overview_phone.png", "web_ports_phone.png", "web_map_phone.png", "web_setup_phone.png", "web_security_phone.png"]
sheet(phone, 300, 650, 24, len(phone), 28).save(ROOT / "docs/screens.png", optimize=True)
desk = ["web_ports_sheet_desktop.png", "web_map_desktop.png", "web_setup_desktop.png", "web_files_desktop.png"]
sheet(desk, 720, 450, 24, 2, 14).save(ROOT / "docs/webui.png", optimize=True)
