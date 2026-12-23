#!/usr/bin/env python3
"""
Draws the README's one picture and the social preview from a real run.

    make hero            (or: python3 docs/readme/src/hero.py)

It runs `python3 bwtidy.py --demo audit` in a fresh private folder and draws
exactly what the command printed, as a plain terminal window: one typeface,
one text colour, a one-pixel border in GitHub's border colour, corners rounded
by 10 px, nothing outside the window. Nothing is added to the output and
nothing is taken away.

    docs/readme/hero-dark.webp     1680 px wide, shown at 840
    docs/readme/hero-light.webp
    docs/readme/social.png         1280 x 640

Needs Pillow and a monospace TrueType font. JetBrains Mono is used when
fontconfig can find it, else DejaVu Sans Mono; BWTIDY_HERO_FONT names another.
"""

import os
import shutil
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont, features

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
OUT = os.path.join(ROOT, "docs", "readme")
COMMAND = "python3 bwtidy.py --demo audit"

SCALE = 2                   # device pixels per CSS pixel
WIDTH = 840                 # CSS px, the width GitHub shows a README image at
PAD_X, PAD_Y = 24, 20
FONT_PX, LINE_PX = 15, 21
RADIUS = 10

# Coding fonts join "--" into one long dash. A terminal session has to show
# the two characters that were typed, so ligatures are switched off where
# Pillow can shape text (libraqm); without it Pillow never joins them anyway.
PLAIN = {"features": ["-liga", "-calt"]} if features.check("raqm") else {}

THEMES = {
    "dark": {"ground": "#0d1117", "border": "#30363d", "text": "#e6edf3", "dim": "#8b949e"},
    "light": {"ground": "#ffffff", "border": "#d0d7de", "text": "#1f2328", "dim": "#656d76"},
}


def session():
    """The lines of a real run: the command, then everything it printed."""
    work = tempfile.mkdtemp(prefix="bwtidy-hero-")
    try:
        run = subprocess.run([sys.executable, os.path.join(ROOT, "bwtidy.py"), "--demo", "audit"],
                             cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, check=True)
    finally:
        shutil.rmtree(work)
    return [f"$ {COMMAND}", *run.stdout.rstrip("\n").split("\n")]


def font_file():
    if os.environ.get("BWTIDY_HERO_FONT"):
        return os.environ["BWTIDY_HERO_FONT"]
    for family in ("JetBrains Mono", "JetBrainsMono Nerd Font", "DejaVu Sans Mono"):
        found = subprocess.run(["fc-match", "-f", "%{family}|%{file}", f"{family}:style=Regular"],
                               capture_output=True, text=True).stdout
        name, _, path = found.partition("|")
        if family.split()[0].lower() in name.lower() and path:
            return path
    sys.exit("No monospace font found. Set BWTIDY_HERO_FONT to a .ttf file.")


def window(width, height, theme, scale):
    """A flat rounded rectangle with a one-pixel border, transparent outside.
    Drawn four times too large and scaled down, so the corners are smooth."""
    big = 4
    w, h, r, line = width * scale * big, height * scale * big, RADIUS * scale * big, scale * big
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((0, 0, w - 1, h - 1), r, fill=theme["border"])
    draw.rounded_rectangle((line, line, w - 1 - line, h - 1 - line), r - line,
                           fill=theme["ground"])
    return img.resize((width * scale, height * scale), Image.LANCZOS)


def terminal(lines, theme, font_path, scale=SCALE, width=WIDTH, font_px=FONT_PX, line_px=LINE_PX):
    height = PAD_Y * 2 + line_px * len(lines)
    img = window(width, height, theme, scale)
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(font_path, font_px * scale)
    widest = max(draw.textlength(line, font=font, **PLAIN) for line in lines)
    if widest > (width - 2 * PAD_X) * scale:
        sys.exit(f"The output is {widest / scale:.0f} px wide and does not fit in {width} px.")
    ascent, descent = font.getmetrics()
    top = PAD_Y * scale + (line_px * scale - ascent - descent) // 2
    for n, line in enumerate(lines):
        x, y = PAD_X * scale, top + n * line_px * scale
        if line.startswith("$ "):               # the prompt is not output: dim its sign
            draw.text((x, y), "$", font=font, fill=theme["dim"], **PLAIN)
            x += draw.textlength("$ ", font=font, **PLAIN)
            line = line[2:]
        draw.text((x, y), line, font=font, fill=theme["text"], **PLAIN)
    return img


def social(lines, font_path):
    """1280 x 640: the name, the promise, and the top of the same real run."""
    theme = THEMES["dark"]
    card = Image.new("RGB", (1280, 640), theme["ground"])
    draw = ImageDraw.Draw(card)
    draw.text((72, 64), "bwtidy", font=ImageFont.truetype(font_path, 76), fill=theme["text"])
    promise = ["Audit and tidy a Bitwarden or Vaultwarden vault",
               "on your own machine."]
    small = ImageFont.truetype(font_path, 30)
    for n, line in enumerate(promise):
        draw.text((74, 172 + n * 44), line, font=small, fill=theme["dim"])
    # The command and the first section of the report, whole lines only, at
    # one device pixel per CSS pixel and a larger type size so the card still
    # reads when it is shown small.
    keep = lines[:lines.index("")]
    shot = terminal(keep, theme, font_path, scale=1, width=1136, font_px=21, line_px=28)
    card.paste(shot, (72, 290), shot)
    return card


def main():
    lines, font_path = session(), font_file()
    for name, theme in THEMES.items():
        path = os.path.join(OUT, f"hero-{name}.webp")
        terminal(lines, theme, font_path).save(path, "WEBP", lossless=True, quality=100, method=6)
        print(f"wrote {os.path.relpath(path, ROOT)}")
    path = os.path.join(OUT, "social.png")
    social(lines, font_path).save(path, "PNG", optimize=True)
    print(f"wrote {os.path.relpath(path, ROOT)}")
    print(f"{len(lines)} lines, at most {max(map(len, lines))} columns:\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
