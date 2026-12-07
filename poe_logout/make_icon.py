"""Draws PoE Logout's icon (matches PoE Flip's style): a dark tile with a gold edge, a red
life globe with "PoE" inside a light power-symbol ring, "LOGOUT" underneath.
Writes poe_logout/logout.ico and assets/app_poe-logout.png (the Workshop tile picture).
Run from the repo root: python poe_logout/make_icon.py"""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
GOLD, GOLD_DK, DARK = "#d4a84b", "#7a5a1f", "#1b1d21"
RED, RED_LT, RED_DK, RED_RIM = "#c8343a", "#e0575a", "#6e1418", "#4a0d10"
ARC = "#f0ece4"


def font(names, size):
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    return ImageFont.load_default()


SERIF = ["DejaVuSerif-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf", "georgiab.ttf"]
SANS = ["DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "arialbd.ttf"]


def draw(S: int = 1024, words: bool = True) -> Image.Image:
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    u = S / 512
    # tile
    d.rounded_rectangle((8 * u, 8 * u, S - 8 * u, S - 8 * u), radius=88 * u, fill=GOLD)
    d.rounded_rectangle((24 * u, 24 * u, S - 24 * u, S - 24 * u), radius=72 * u, fill=DARK)
    cx, cy = S / 2, (232 if words else 256) * u
    # power-symbol arc (open at the top) + bar
    R, w = 170 * u, 26 * u
    d.arc((cx - R, cy - R, cx + R, cy + R), start=-55, end=235, fill=ARC, width=int(w))
    for a in (-55, 235):                      # round the arc ends
        x = cx + (R - w / 2) * math.cos(math.radians(a))
        y = cy + (R - w / 2) * math.sin(math.radians(a))
        d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=ARC)
    # red life globe
    g = 118 * u
    d.ellipse((cx - g - 12 * u, cy - g - 12 * u, cx + g + 12 * u, cy + g + 12 * u), fill=RED_RIM)
    d.ellipse((cx - g, cy - g, cx + g, cy + g), fill=RED_DK)
    d.ellipse((cx - g + 10 * u, cy - g + 10 * u, cx + g - 10 * u, cy + g - 10 * u), fill=RED)
    d.ellipse((cx - g + 34 * u, cy - g + 40 * u, cx + g - 20 * u, cy + g - 14 * u), fill=RED_LT)
    d.ellipse((cx - 62 * u, cy - 92 * u, cx - 10 * u, cy - 62 * u), fill="#f6c9c4")
    # the bar of the power symbol, over the globe's top
    bw = 30 * u
    d.rounded_rectangle((cx - bw / 2, cy - R - 26 * u, cx + bw / 2, cy - 20 * u), radius=bw / 2,
                        fill=ARC, outline=DARK, width=int(8 * u))
    if words:
        f = font(SERIF, int(70 * u))
        d.text((cx, cy + 34 * u), "PoE", font=f, fill="#fbeee9", anchor="mm",
               stroke_width=int(4 * u), stroke_fill=RED_RIM)
        f2 = font(SANS, int(50 * u))
        d.text((cx, 450 * u), "LOGOUT", font=f2, fill=GOLD, anchor="mm")
    return im


def main():
    big = draw(1024).resize((512, 512), Image.LANCZOS)
    big.save(ROOT / "assets" / "app_poe-logout.png")
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    imgs = []
    for n in sizes:
        im = draw(1024, words=n >= 48).resize((n, n), Image.LANCZOS)
        if n <= 32:
            im = im.filter(ImageFilter.UnsharpMask(radius=0.6, percent=80, threshold=0))
        imgs.append(im)
    imgs[-1].save(ROOT / "poe_logout" / "logout.ico", sizes=[(n, n) for n in sizes], append_images=imgs[:-1])
    print("icon written")


if __name__ == "__main__":
    main()
