"""
tests/unit/scripts/data/test_floor_art.py

The floor stitching (``scripts/data/floor_art.py``) on generated tiles, no art and no network: the world map is the 12
tiles row-major cropped to 1002 x 668, the minimap places each tile by the terrain grid and crops to the floor's
bounds, and the blank rule (black or the client's filler grey, under 5 % of the floor).
Recorded position samples on Ula'tek's floor (UiMap 2610) and the Tidebound Grotto's (2632, where Nymrissa Wavecaller
is fought; the registry has no Vile Crypt floor and the recordings no other) are placed with the documented formula on
stitched images whose tiles are painted one colour each, and each must land on the tile that independently covers its
world point (``tile_span``), never on the black ground no tile covers.
"""

from __future__ import annotations

import polars as pl
import pytest
from helpers.encounter.real_fixtures import REAL_REPORTS
from helpers.scripts import load_script
from PIL import Image

from khadbot.api.floors import DEFAULT_FLOORS_PATH, load_floors, tile_span
from khadbot.encounter.analysis.positions import to_world
from khadbot.encounter.store import ParquetEventStore

fa = load_script("data", "floor_art")

BOUNDS = {"min_x": 0.0, "min_y": 0.0, "max_x": 1600 / 3, "max_y": 1600 / 3}  # exactly one terrain tile, (31, 31)


def _tile(colour: tuple[int, int, int], size: int = 512) -> Image.Image:
    return Image.new("RGB", (size, size), colour)


# ---------------------------------------------------------------------------
# Stitching
# ---------------------------------------------------------------------------


def test_the_world_map_is_twelve_tiles_row_major_cropped_to_the_bounds():
    tiles = [Image.new("RGBA", (256, 256), (i * 20, 0, 0, 255)) for i in range(12)]
    world = fa.stitch_world(tiles)
    assert world.size == (1002, 668)
    for i in range(12):
        x, y = (i % 4) * 256 + 10, (i // 4) * 256 + 10
        assert world.getpixel((x, y)) == (i * 20, 0, 0, 255), i
    assert world.getpixel((1001, 667)) == (11 * 20, 0, 0, 255)  # the corner kept; the rest of the grid is cropped off
    with pytest.raises(ValueError):
        fa.stitch_world(tiles[:11])


def test_the_minimap_places_a_tile_by_the_terrain_grid_and_blacks_out_uncovered_ground():
    # Floor bounds are exactly tile (31, 31); tile (31, 32) lies one tile to the right of it in world -Y, so off-image.
    mini = fa.stitch_minimap({(31, 31): _tile((200, 10, 10))}, BOUNDS)
    assert mini.size == (512, 512) and mini.getpixel((256, 256)) == (200, 10, 10)
    # Widen the bounds one tile towards -Y: the (31, 32) tile fills the right half, the left half stays black.
    wide = {**BOUNDS, "min_y": -1600 / 3}
    mini = fa.stitch_minimap({(31, 32): _tile((10, 200, 10))}, wide)
    assert mini.size == (1024, 512)
    assert mini.getpixel((256, 256)) == (0, 0, 0) and mini.getpixel((768, 256)) == (10, 200, 10)
    # Widen towards +X: a tile in the row above (30, 31) goes on top (X grows up the image).
    tall = {**BOUNDS, "max_x": 3200 / 3}
    mini = fa.stitch_minimap({(30, 31): _tile((10, 10, 200))}, tall)
    assert mini.getpixel((256, 256)) == (10, 10, 200) and mini.getpixel((256, 768)) == (0, 0, 0)


# ---------------------------------------------------------------------------
# The blank rule
# ---------------------------------------------------------------------------


def _picture(painted: tuple[int, int, int], box: tuple[int, int, int, int] | None = None) -> Image.Image:
    img = Image.new("RGB", (512, 512), (0, 0, 0))
    if box is not None:
        img.paste(Image.new("RGB", (box[2] - box[0], box[3] - box[1]), painted), box[:2])
    return img


def test_black_and_the_filler_grey_are_blank_and_real_ground_is_not():
    assert fa.is_blank(_picture((0, 0, 0)))
    assert fa.is_blank(_picture((8, 8, 8), (0, 0, 512, 512)))  # at the dark limit
    assert fa.is_blank(_picture((109, 112, 109), (0, 0, 512, 512)))
    assert fa.is_blank(_picture((110, 111, 108), (0, 0, 512, 512)))  # within the tolerance
    assert not fa.is_blank(_picture((40, 60, 80), (0, 0, 512, 512)))
    assert not fa.is_blank(_picture((112, 177, 24), (0, 0, 512, 512)))


def test_the_threshold_is_five_percent_of_the_pixels():
    just_under = _picture((90, 90, 120), (0, 0, 512, 25))  # 25 of 512 rows, 4.9 %
    just_over = _picture((90, 90, 120), (0, 0, 512, 27))  # 5.3 %
    assert fa.informative_fraction(just_under) == pytest.approx(25 / 512)
    assert fa.is_blank(just_under) and not fa.is_blank(just_over)


# ---------------------------------------------------------------------------
# Recorded samples
# ---------------------------------------------------------------------------

EDGE = 1.1  # yards: a sample within a pixel (1 / 0.96 yd) of a tile edge may fall on either tile's pixels
WORLD_COLOURS = [(10 + 20 * i, 255 - 20 * i, 128, 255) for i in range(12)]


@pytest.mark.skipif(not REAL_REPORTS, reason="recorded fixtures need `git lfs pull`")
@pytest.mark.parametrize("ui_map_id", [2610, 2632])
def test_recorded_samples_land_on_floor_pixels_of_both_stitched_images(real_events, ui_map_id):
    floor = load_floors(DEFAULT_FLOORS_PATH).get(ui_map_id)
    assert floor is not None
    bounds = floor.bounds.model_dump()
    store = ParquetEventStore(real_events / "events")
    samples = [
        to_world(x, y)
        for code in store.reports()
        for pull in store.pulls(code)
        for x, y in store.positions(pull.pull_key).filter(pl.col("map_id") == ui_map_id).select("x", "y").iter_rows()
    ]
    assert samples, f"no recorded samples on {ui_map_id}"

    # Minimap: each listed tile painted its own colour; a sample must land on the tile whose terrain span holds it.
    colours = {(t.row, t.col): (30 + 11 * i, 60 + 7 * i, 250 - 9 * i) for i, t in enumerate(floor.minimap_tiles)}
    mini = fa.stitch_minimap({rc: _tile(colour) for rc, colour in colours.items()}, bounds)
    width, height = mini.size
    # World map: each of the 12 tiles its own colour.
    world = fa.stitch_world([Image.new("RGBA", (256, 256), c) for c in WORLD_COLOURS])
    w_width, w_height = world.size
    spans = {rc: tile_span(*rc) for rc in colours}

    for sx, sy in samples[:: max(1, len(samples) // 2000)]:
        u = (bounds["max_y"] - sy) / (bounds["max_y"] - bounds["min_y"])
        v = (bounds["max_x"] - sx) / (bounds["max_x"] - bounds["min_x"])
        assert 0 <= u <= 1 and 0 <= v <= 1
        owner = [
            rc
            for rc, (x0, y0, x1, y1) in spans.items()
            if x0 - EDGE <= sx <= x1 + EDGE and y0 - EDGE <= sy <= y1 + EDGE
        ]
        assert owner, (sx, sy)  # a listed tile covers it
        px, py = min(int(u * width), width - 1), min(int(v * height), height - 1)
        assert mini.getpixel((px, py)) in {colours[rc] for rc in owner}, (sx, sy)  # not the black no-tile ground
        wx, wy = min(int(u * w_width), w_width - 1), min(int(v * w_height), w_height - 1)
        tile_index = (wy // 256) * 4 + wx // 256
        assert world.getpixel((wx, wy)) == WORLD_COLOURS[tile_index]  # inside the kept 1002 x 668 area
