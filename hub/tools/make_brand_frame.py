"""Make the brand frame: the white border and the Brockley Live logo for the YouTube video.

(user decision 2026-11-17)

Two 1920x1080 PNGs, transparent except for their part: brand-border.png (on all the time)
and brand-logo.png (fades in a little into the song, user 2026-11-18; the timing is in
hub/ingest/title_render.py and the editor's title-layout.js). The editor lays them over the
video window and the render overlays them last (after the look, its effects, grain and the
title), so the preview and the master can't differ. And the logo by itself, for the screens in
the room while they are black (user 2026-12-28). Run on the Mac (needs Pillow) after
changing the logo or the numbers below, and commit the result:

    python3 hub/tools/make_brand_frame.py
"""
import json
import os

from PIL import Image

WIDTH, HEIGHT = 1920, 1080
BORDER_PX = 20          # white border on every side; covers the picture's edges (24 was a touch thick, user 2026-11-19)
LOGO_WIDTH_PX = 345     # the logo's width (its empty margin trimmed off), 18 % of the frame
LOGO_GAP_PX = 32        # from the border's inner edge to the logo, right and below

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LOGO = os.path.join(REPO, "hub", "brand", "brockley-live-logo.png")
OUT_DIR = os.path.join(REPO, "hub", "hubd", "static", "editor", "brand")
SCREEN_LOGO = os.path.join(REPO, "hub", "hubd", "static", "show", "brockley-live-logo.png")
SCREEN_LOGO_WIDTH_PX = 800      # sharp on a 4K screen, where it is about 650 wide


def make_border():
    """The white border, transparent in the middle."""
    frame = Image.new("RGBA", (WIDTH, HEIGHT), (255, 255, 255, 0))
    white = Image.new("RGBA", (WIDTH, HEIGHT), (255, 255, 255, 255))
    inner = Image.new("L", (WIDTH - 2 * BORDER_PX, HEIGHT - 2 * BORDER_PX), 0)
    mask = Image.new("L", (WIDTH, HEIGHT), 255)
    mask.paste(inner, (BORDER_PX, BORDER_PX))
    frame.paste(white, (0, 0), mask)
    return frame


def trimmed_logo(width, logo_path=LOGO):
    """The logo without its empty margin, this wide."""
    logo = Image.open(logo_path).convert("RGBA")
    logo = logo.crop(logo.getbbox())
    return logo.resize((width, round(logo.height * width / logo.width)), Image.LANCZOS)


def make_logo(logo_path=LOGO):
    """The logo in the bottom right corner, inside the border."""
    frame = Image.new("RGBA", (WIDTH, HEIGHT), (255, 255, 255, 0))
    logo = trimmed_logo(LOGO_WIDTH_PX, logo_path)
    at = (WIDTH - BORDER_PX - LOGO_GAP_PX - LOGO_WIDTH_PX, HEIGHT - BORDER_PX - LOGO_GAP_PX - logo.height)
    frame.alpha_composite(logo, at)
    return frame


if __name__ == "__main__":
    for name, image in (("brand-border.png", make_border()), ("brand-logo.png", make_logo())):
        path = os.path.join(OUT_DIR, name)
        image.save(path, optimize=True)
        print("wrote", path)
    trimmed_logo(SCREEN_LOGO_WIDTH_PX).save(SCREEN_LOGO, optimize=True)
    print("wrote", SCREEN_LOGO)
    # Where the logo is, for the render: it fades only that box in (a full frame cost ~40 MB).
    left, top, right, bottom = make_logo().getbbox()
    box = {"x": left, "y": top, "w": right - left, "h": bottom - top}
    with open(os.path.join(OUT_DIR, "brand-logo.json"), "w") as f:
        json.dump(box, f)
        f.write("\n")
    print("logo box", box)
