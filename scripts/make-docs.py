#!/usr/bin/env python3
"""Builds the images of the GitHub page (docs/) from the DocsTest screenshots.

    ./gradlew testDebugUnitTest --tests '*DocsTest*' --tests '*IconTest*'
    python3 scripts/make-docs.py
"""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "app/build/outputs/roborazzi"
OUT = ROOT / "docs"
OUT.mkdir(exist_ok=True)


def phone(path, w, h, radius):
    """Screenshot scaled to width w, cut to height h, rounded corners, transparent outside."""
    im = Image.open(path).convert("RGBA")
    im = im.resize((w, round(im.height * w / im.width)), Image.LANCZOS).crop((0, 0, w, h))
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius, fill=255)
    im.putalpha(mask)
    return im


def row_sheet(files, w, h, gap, cols, radius=28):
    rows = (len(files) + cols - 1) // cols
    sheet = Image.new("RGBA", (cols * w + (cols + 1) * gap, rows * h + (rows + 1) * gap), (0, 0, 0, 0))
    for i, f in enumerate(files):
        x = gap + (i % cols) * (w + gap); y = gap + (i // cols) * (h + gap)
        sheet.alpha_composite(phone(f, w, h, radius), (x, y))
    return sheet


screens = sorted((SRC / "docs").glob("s*_*.png"))
row_sheet(screens, 300, 612, 24, len(screens)).save(OUT / "screens.png", optimize=True)

themes = sorted((SRC / "docs").glob("t_light_*.png")) + sorted((SRC / "docs").glob("t_dark_*.png"))
row_sheet(themes, 220, 448, 24, len(themes) // 2).save(OUT / "themes.png", optimize=True)

icon = Image.open(SRC / "icon_launcher.png").convert("RGBA").resize((192, 192), Image.LANCZOS)
mask = Image.new("L", icon.size, 0)
ImageDraw.Draw(mask).ellipse((0, 0, 191, 191), fill=255)
icon.putalpha(mask)
icon.save(OUT / "icon.png", optimize=True)
print("docs/: screens.png, themes.png, icon.png")
