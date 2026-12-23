"""
tests/unit/scripts/data/arena_capture/test_image_steps.py

The steps after a capture, on small generated images: tiles are joined the right way up and cropped to the bounds,
venom glow stays by the venom, everything outside a room's outline goes black, and positions land where the floor
formula puts them.
"""

from __future__ import annotations

import json

import numpy as np
from helpers.scripts import load_script
from PIL import Image

steps = load_script("data/arena_capture", "image_steps")

BOUNDS = {"min_x": 0, "min_y": 0, "max_x": 10, "max_y": 20}


def test_tiles_are_flipped_joined_and_cropped(tmp_path):
    side = 16
    tiles = []
    for c, colour in enumerate([(200, 0, 0, 255), (0, 200, 0, 255)]):
        pixels = np.zeros((side, side, 4), np.uint8)
        pixels[-1] = colour  # the viewer's rows run bottom to top: its last row is the image's first
        name = f"tile_0_{c}.rgba"
        (tmp_path / name).write_bytes(pixels.tobytes())
        tiles.append({"r": 0, "c": c, "name": name})
    meta = {"tile_px": side, "cols": 2, "rows": 1, "tiles": tiles, "job": {**BOUNDS, "ppy": 1}}
    (tmp_path / "tiles.json").write_text(json.dumps(meta))
    img = steps.stitch(tmp_path, 1.0)
    assert img.size == (20, 10)  # world Y across, world X down
    assert img.getpixel((0, 0)) == (200, 0, 0) and img.getpixel((19, 0)) == (0, 200, 0)
    assert img.getpixel((0, 5)) == (0, 0, 0)
    assert steps.stitch(tmp_path, 0.7).getpixel((0, 0))[0] > 200  # below 1 brightens


def test_venom_glow_stays_near_the_venom():
    base = Image.new("RGB", (100, 20), (60, 60, 60))
    flat = base.copy()
    flat.paste((255, 0, 255), (0, 0, 40, 20))
    mask = steps.liquid_mask(flat)
    assert mask.getpixel((10, 10)) == 255 and mask.getpixel((60, 10)) == 0
    post = {
        "shore": {"yards": 5, "strength": 0.5, "color": [160, 220, 60]},
        "spill": {"yards": 10, "strength": 0.8, "color": [90, 140, 40]},
    }
    lit = steps.venom_glow(base, mask, post, ppy=1)
    assert lit.getpixel((38, 10))[1] > lit.getpixel((5, 10))[1]  # the edge glows, the middle doesn't
    assert lit.getpixel((42, 10))[1] > 60 and lit.getpixel((95, 10)) == (60, 60, 60)


def test_outside_the_room_is_black():
    img = Image.new("RGB", (200, 100), (100, 100, 100))
    room = {"outline": [[0, 0], [10, 0], [10, 10], [0, 10]], "feather": 0.5}  # world Y 0 to 10: the right half
    out = steps.room_only(img, BOUNDS, 10, room)
    assert out.getpixel((30, 50)) == (0, 0, 0) and out.getpixel((150, 50)) == (100, 100, 100)
    dimmed = steps.room_only(img, BOUNDS, 10, {**room, "outside": 0.4})
    assert dimmed.getpixel((30, 50)) == (40, 40, 40) and dimmed.getpixel((150, 50)) == (100, 100, 100)


def test_positions_land_where_the_floor_formula_puts_them():
    assert steps.to_pixel(BOUNDS, 10, x=10, y=20) == (0, 0)
    out = steps.draw_positions(Image.new("RGB", (200, 100)), BOUNDS, 10, [(5, 15)])
    assert out.getpixel((50, 50)) == (255, 60, 60)
