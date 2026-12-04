# SPDX-License-Identifier: Apache-2.0
"""Texture images for drawn products, price tags, signs and the floor. Needs Pillow.

All designs are generic and invented. Each function writes one PNG through a
temporary file and a rename, so a renderer never reads a half-written image.
Image layouts match the UVs in shapes.py: products that are boxes use the
3 x 2 atlas of shapes.ATLAS_CELLS; round products wrap the image once around,
with the middle of the image at the front.
"""

from __future__ import annotations

import hashlib
import os

from PIL import Image, ImageDraw, ImageFont

from . import shapes

_FONT_FILES = ("DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf")
_FONT_DIRS = ("/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/truetype/liberation", "")


def font(size: int) -> ImageFont.FreeTypeFont:
    """A bold sans font if the system has one, else Pillow's bundled font."""
    for name in _FONT_FILES:
        for d in _FONT_DIRS:
            try:
                return ImageFont.truetype(os.path.join(d, name) if d else name, size)
            except OSError:
                continue
    return ImageFont.load_default(size=size)


def _save(img: Image.Image, path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp.png"
    img.save(tmp, optimize=False, compress_level=3)
    os.replace(tmp, path)


def _text(draw: ImageDraw.ImageDraw, box, text: str, fill, max_size: int = 400, stroke=None) -> None:
    """Draw text centred in box (x0, y0, x1, y1), as large as fits."""
    x0, y0, x1, y1 = box
    size = max_size
    while size > 8:
        f = font(size)
        l, t, r, b = draw.textbbox((0, 0), text, font=f, stroke_width=max(1, size // 25))
        if r - l <= (x1 - x0) and b - t <= (y1 - y0):
            break
        size = int(size * 0.9)
    f = font(size)
    sw = max(1, size // 25)
    l, t, r, b = draw.textbbox((0, 0), text, font=f, stroke_width=sw)
    pos = (x0 + (x1 - x0 - (r - l)) / 2 - l, y0 + (y1 - y0 - (b - t)) / 2 - t)
    draw.text(pos, text, font=f, fill=fill, stroke_width=sw, stroke_fill=stroke or fill)


def _barcode(draw: ImageDraw.ImageDraw, box, code: str) -> None:
    """Bars derived from a hash of code: distinct per SKU, not a real symbology."""
    x0, y0, x1, y1 = box
    draw.rectangle(box, fill=(255, 255, 255))
    bits = "".join(f"{b:08b}" for b in hashlib.sha1(code.encode()).digest())
    step = (x1 - x0 - 8) / len(bits[:60])
    for i, bit in enumerate(bits[:60]):
        if bit == "1":
            x = x0 + 4 + i * step
            draw.rectangle((x, y0 + 4, x + step * 0.8, y1 - 4), fill=(0, 0, 0))


def _front_panel(w: int, h: int, sku: dict) -> Image.Image:
    """Main face of a package: band, brand, product line and an emblem."""
    primary, secondary, ink = (tuple(c) for c in sku["colors"])
    img = Image.new("RGB", (w, h), primary)
    d = ImageDraw.Draw(img)
    d.rectangle((0, int(h * 0.62), w, int(h * 0.80)), fill=secondary)
    r = int(min(w, h) * 0.17)
    cx, cy = w // 2, int(h * 0.45)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=secondary, outline=ink, width=max(2, r // 10))
    _text(d, (w * 0.06, h * 0.05, w * 0.94, h * 0.27), sku["brand"], ink)
    _text(d, (w * 0.08, h * 0.635, w * 0.92, h * 0.785), sku["line"], primary)
    _text(d, (w * 0.25, h * 0.84, w * 0.75, h * 0.95), sku["sku"], ink)
    return img


def _back_panel(w: int, h: int, sku: dict) -> Image.Image:
    primary, secondary, ink = (tuple(c) for c in sku["colors"])
    img = Image.new("RGB", (w, h), primary)
    d = ImageDraw.Draw(img)
    d.rectangle((w * 0.08, h * 0.08, w * 0.92, h * 0.6), fill=(245, 245, 240))
    for i in range(9):
        y = h * 0.12 + i * h * 0.052
        d.rectangle((w * 0.12, y, w * (0.88 - 0.05 * (i % 3)), y + h * 0.018), fill=(140, 140, 140))
    _barcode(d, (w * 0.2, h * 0.7, w * 0.8, h * 0.9), sku["sku"])
    return img


def _side_panel(w: int, h: int, sku: dict) -> Image.Image:
    primary, secondary, ink = (tuple(c) for c in sku["colors"])
    img = Image.new("RGB", (h, w), primary)        # drawn sideways, rotated upright below
    d = ImageDraw.Draw(img)
    d.rectangle((0, w * 0.7, h, w), fill=secondary)
    _text(d, (h * 0.05, w * 0.1, h * 0.95, w * 0.65), sku["brand"], ink)
    return img.rotate(90, expand=True)


def box_texture(sku: dict, size, path: str, cell: int = 512) -> None:
    """3 x 2 atlas for a box-shaped product of size (depth, width, height)."""
    atlas = Image.new("RGB", (3 * cell, 2 * cell), tuple(sku["colors"][1]))
    for face in shapes.ATLAS_CELLS:
        fw, fh = shapes.box_face_extent(face, size)
        scale = cell / max(fw, fh)
        w, h = max(8, int(fw * scale)), max(8, int(fh * scale))
        if face == "front":
            art = _front_panel(w, h, sku)
        elif face == "back":
            art = _back_panel(w, h, sku)
        elif face in ("left", "right"):
            art = _side_panel(w, h, sku)
        else:
            art = Image.new("RGB", (w, h), tuple(sku["colors"][0]))
        col, row = shapes.ATLAS_CELLS[face]
        atlas.paste(art.resize((cell, cell), Image.LANCZOS), (col * cell, row * cell))
    _save(atlas, path)


def round_texture(sku: dict, shape: str, path: str, width: int = 1536, height: int = 768) -> None:
    """Wrap-around image for a can, bottle or roll; v = 0 is the bottom of the item."""
    primary, secondary, ink = (tuple(c) for c in sku["colors"])
    v0, v1 = shapes.LABEL_BANDS[shape]
    top, bottom = int(height * (1 - v1)), int(height * (1 - v0))
    if shape == "can":
        img = Image.new("RGB", (width, height), (185, 188, 192))
    elif shape == "bottle":
        tint = tuple(int(0.55 * c + 0.45 * 235) for c in primary)
        img = Image.new("RGB", (width, height), tint)
        cap = int(height * (1 - shapes.BOTTLE_CAP_FROM))
        ImageDraw.Draw(img).rectangle((0, 0, width, cap), fill=secondary)
    else:
        img = Image.new("RGB", (width, height), primary)
    band_h = bottom - top
    # The front panel spans about a third of the circumference, centred on u = 0.5.
    front_w = int(width * 0.36)
    label = Image.new("RGB", (width, band_h), primary)
    d = ImageDraw.Draw(label)
    if shape == "roll":
        for i in range(0, width, 48):
            d.ellipse((i + 10, band_h * 0.04, i + 30, band_h * 0.04 + 20), fill=secondary)
    label.paste(_front_panel(front_w, band_h, sku), ((width - front_w) // 2, 0))
    back = _back_panel(int(width * 0.22), band_h, sku)
    label.paste(back, (int(width * 0.02), 0))
    label.paste(back, (width - back.width - int(width * 0.02), 0))
    img.paste(label, (0, top))
    _save(img, path)


def tag_texture(sku: dict, path: str, w: int = 600, h: int = 272) -> None:
    """Shelf-edge label: product name, SKU code, price and a barcode."""
    img = Image.new("RGB", (w, h), (252, 252, 248))
    d = ImageDraw.Draw(img)
    d.rectangle((int(w * 0.58), 0, w, h), fill=(250, 210, 40))
    _text(d, (w * 0.04, h * 0.06, w * 0.55, h * 0.36), sku["name"].split(" (")[0], (20, 20, 20))
    _text(d, (w * 0.04, h * 0.40, w * 0.55, h * 0.58), sku["sku"], (60, 60, 60))
    _barcode(d, (w * 0.04, h * 0.64, w * 0.55, h * 0.95), sku["sku"])
    _text(d, (w * 0.61, h * 0.12, w * 0.97, h * 0.88), f"{sku.get('price', 0):.2f}", (20, 20, 20))
    _save(img, path)


def sign_texture(lines: list[str], color, path: str, w: int = 2048, h: int = 1024, aspect: float = 4.0) -> None:
    """Two-sided hanging sign: the top half of the image is the front, the bottom half the back."""
    face = Image.new("RGB", (w, h // 2), tuple(color))
    d = ImageDraw.Draw(face)
    fh = h // 2
    d.rectangle((8, 8, w - 8, fh - 8), outline=(255, 255, 255), width=10)
    if len(lines) == 2:
        r = int(fh * 0.36)
        d.ellipse((fh * 0.5 - r, fh / 2 - r, fh * 0.5 + r, fh / 2 + r), fill=(255, 255, 255))
        _text(d, (fh * 0.5 - r * 0.8, fh / 2 - r * 0.7, fh * 0.5 + r * 0.8, fh / 2 + r * 0.7), lines[0], tuple(color))
        _text(d, (fh * 1.05, fh * 0.2, w - fh * 0.15, fh * 0.8), lines[1], (255, 255, 255))
    else:
        _text(d, (w * 0.05, fh * 0.15, w * 0.95, fh * 0.85), lines[0], (255, 255, 255))
    img = Image.new("RGB", (w, h), tuple(color))
    img.paste(face, (0, 0))
    img.paste(face, (0, h // 2))
    _save(img, path)


def floor_texture(path: str, px: int = 1024) -> None:
    """2 x 2 vinyl tiles with grout lines and a faint speckle."""
    import random

    rng = random.Random(3)
    img = Image.new("RGB", (px, px), (214, 210, 202))
    d = ImageDraw.Draw(img)
    half = px // 2
    shades = [(218, 214, 206), (208, 204, 196), (212, 209, 200), (220, 217, 209)]
    for i, (x, y) in enumerate(((0, 0), (half, 0), (0, half), (half, half))):
        d.rectangle((x, y, x + half, y + half), fill=shades[i])
    for _ in range(9000):
        x, y = rng.randrange(px), rng.randrange(px)
        g = rng.randint(150, 235)
        d.point((x, y), fill=(g, g - 3, g - 8))
    for c in (0, half):
        d.rectangle((c, 0, c + 3, px), fill=(170, 166, 160))
        d.rectangle((0, c, px, c + 3), fill=(170, 166, 160))
    _save(img, path)
