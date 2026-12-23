"""
scripts/data/arena_capture/image_steps.py

What happens to a capture after the viewer has drawn it: tiles joined, gamma applied, venom glow added, everything
outside the room faded to black, and recorded positions drawn over a copy as a check. Images are Pillow RGB images
laid out like a floor image: world Y runs right to left and world X bottom to top, ``ppy`` pixels per yard
(``docs/arena-backgrounds/README.md``).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

Image.MAX_IMAGE_PIXELS = None  # our own renders, up to about 5000 pixels a side

# ---------------------------------------------------------------------------
# Tiles
# ---------------------------------------------------------------------------


def image_size(bounds: Mapping[str, float], ppy: float) -> tuple[int, int]:
    """The width and height in pixels of an image covering ``bounds``."""
    return round((bounds["max_y"] - bounds["min_y"]) * ppy), round((bounds["max_x"] - bounds["min_x"]) * ppy)


def stitch(folder: Path, gamma: float) -> Image.Image:
    """The tiles ``capture.js`` wrote to ``folder`` as one image cropped to the job's bounds, with ``gamma`` applied."""
    meta = json.loads((folder / "tiles.json").read_text(encoding="utf-8"))
    side = meta["tile_px"]
    img = Image.new("RGB", (meta["cols"] * side, meta["rows"] * side))
    for tile in meta["tiles"]:
        raw = Image.frombytes("RGBA", (side, side), (folder / tile["name"]).read_bytes())
        img.paste(raw.transpose(Image.Transpose.FLIP_TOP_BOTTOM).convert("RGB"), (tile["c"] * side, tile["r"] * side))
    img = img.crop((0, 0, *image_size(meta["job"], meta["job"]["ppy"])))
    if gamma != 1.0:
        img = img.point([round(255 * (i / 255) ** gamma) for i in range(256)] * 3)
    return img


# ---------------------------------------------------------------------------
# Venom glow
# ---------------------------------------------------------------------------


def liquid_mask(img: Image.Image) -> Image.Image:
    """Where a pass drawn with ``venom.debug`` painted the liquid (flat magenta), as a 0 or 255 mask."""
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    m = (a[..., 0] > 180) & (a[..., 2] > 180) & (a[..., 1] < 90)
    return Image.fromarray((m * 255).astype(np.uint8))


def _blur(mask: Image.Image, yards: float, ppy: float) -> np.ndarray:
    blurred = mask.filter(ImageFilter.GaussianBlur(max(0.5, yards * ppy / 2)))
    return np.asarray(blurred).astype(np.float32) / 255


def venom_glow(img: Image.Image, mask: Image.Image, post: Mapping[str, Any], ppy: float) -> Image.Image:
    """
    Light the venom's edge and the stone beside it.

    Args:
        img: The capture.
        mask: Where the venom is (``liquid_mask``).
        post: ``shore`` {yards, strength, color} brightens the venom toward ``color`` within ``yards`` of its edge;
            ``spill`` {yards, strength, color, falloff} lights the stone outside it, fading over ``yards`` and scaled by
            the stone's own brightness, so carved detail stays readable. Colours are 0 to 255.
        ppy: Pixels per yard.

    Returns:
        The lit image.
    """
    px = np.asarray(img.convert("RGB")).astype(np.float32) / 255
    m = np.asarray(mask).astype(np.float32) / 255
    if shore := post.get("shore"):
        near = np.clip((1 - _blur(mask, shore["yards"], ppy)) * 2, 0, 1) * m
        color = np.array(shore["color"], np.float32) / 255
        k = (near * shore["strength"])[..., None]
        px = px * (1 - k) + np.maximum(px, color) * k
    if spill := post.get("spill"):
        reach = _blur(mask, spill["yards"], ppy) * (1 - m)
        reach = np.clip(reach * 2, 0, 1) ** spill.get("falloff", 1.5)
        color = np.array(spill["color"], np.float32) / 255
        lum = px.mean(axis=2, keepdims=True)
        headroom = 1 - px.max(axis=2, keepdims=True) ** 2  # surfaces that already glow take little more
        px = px + color * (reach * spill["strength"])[..., None] * (0.35 + lum) * headroom
    return Image.fromarray((np.clip(px, 0, 1) * 255 + 0.5).astype(np.uint8))


# ---------------------------------------------------------------------------
# The room's outline
# ---------------------------------------------------------------------------


def to_pixel(bounds: Mapping[str, float], ppy: float, x: float, y: float) -> tuple[float, float]:
    """Where the world point (X, Y) falls on an image covering ``bounds``."""
    return (bounds["max_y"] - y) * ppy, (bounds["max_x"] - x) * ppy


def room_only(img: Image.Image, bounds: Mapping[str, float], ppy: float, room: Mapping[str, Any]) -> Image.Image:
    """
    Fade everything outside the room to black, or to a share of its brightness.

    ``room`` is {outline: [[world X, world Y], ...], feather: yards, outside: 0 to 1 (0)}. The outline lies on the image, so a wall that
    leans outward in perspective is outlined where it is drawn.
    """
    small = 4  # the mask is drawn at a quarter size: it is blurred anyway
    size = (img.width // small + 1, img.height // small + 1)
    mask = Image.new("L", size, round(255 * room.get("outside", 0)))
    ImageDraw.Draw(mask).polygon([to_pixel(bounds, ppy / small, x, y) for x, y in room["outline"]], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(room.get("feather", 2) * ppy / small / 2))
    mask = mask.resize((size[0] * small, size[1] * small), Image.Resampling.BILINEAR).crop((0, 0, *img.size))
    return ImageChops.multiply(img, Image.merge("RGB", (mask, mask, mask)))


# ---------------------------------------------------------------------------
# Check
# ---------------------------------------------------------------------------


def draw_positions(
    img: Image.Image, bounds: Mapping[str, float], ppy: float, points: Iterable[tuple[float, float]]
) -> Image.Image:
    """A copy of ``img`` with a red dot at each world point (X, Y): players should stand on the floor, never in walls."""
    out = img.copy()
    draw = ImageDraw.Draw(out)
    for x, y in points:
        draw.point(to_pixel(bounds, ppy, x, y), fill=(255, 60, 60))
    return out
