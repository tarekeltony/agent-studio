"""Render build/icon.ico (and icon.png) from the favicon in web/index.html:
32x32 viewBox, rounded Deep Teal square (rx 7), three dots r=4 at x 10/16/22 (Copper, Cream, light blue)."""
import sys
from pathlib import Path
from PIL import Image, ImageDraw

sys.stdout.reconfigure(encoding="utf-8")
OUT = Path(__file__).resolve().parent.parent / "build"
S = 1024                      # supersampled canvas; 32 viewBox units -> 32 px per unit
u = S / 32
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle([0, 0, S - 1, S - 1], radius=round(7 * u), fill="#00313C")
for cx, col in ((10, "#B0643A"), (16, "#F0E9E0"), (22, "#7FC6E3")):
    d.ellipse([(cx - 4) * u, (16 - 4) * u, (cx + 4) * u, (16 + 4) * u], fill=col)
big = img.resize((256, 256), Image.LANCZOS)
OUT.mkdir(exist_ok=True)
big.save(OUT / "icon.png")
big.save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("wrote", OUT / "icon.ico", (OUT / "icon.ico").stat().st_size, "bytes")
