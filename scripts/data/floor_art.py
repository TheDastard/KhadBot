"""
scripts/data/floor_art.py

Stitches a floor's client tiles into the two images the positions replay draws (``docs/game-art.md``, "Floor art";
geometry in ``docs/wcl/positions.md``, "Map coordinates and floor art"). Both are cropped to the floor's world bounds,
so one placement serves either: ``u = (max_y - Y) / (max_y - min_y)`` from the left and
``v = (max_x - X) / (max_x - min_x)`` from the top.

- ``stitch_world``: the 12 painted-map tiles (3 rows of 4, 256 px, row-major) joined into 1024 x 768, then the
  top-left 1002 x 668 px kept, the area the bounds cover.
- ``stitch_minimap``: the minimap tiles (512 px, each ``TILE_YARDS`` square, 0.96 px per yard) laid on the terrain
  grid, cropped to the bounds. Ground no listed tile covers is black.
- ``is_blank``: the rule for a minimap not worth serving, below.

Blank rule: a minimap pixel is *empty* when it is black (red, green and blue all at most ``DARK_CHANNEL``, 8 of 255)
or the flat grey the client paints for ground it has no render of (``FILLER`` = 109, 112, 109, within
``FILLER_TOLERANCE`` per channel; it fills most of Ula'tek's floor around her room). A minimap is blank when fewer than
``INFORMATIVE_MIN`` (5 %) of the pixels of the whole cropped floor are not empty. Of the 14 registry floors, only
the two Worldcore floors 2711 and 2713 are blank (every pixel black); the recorded samples on 2610 and 2632 land on
rendered ground. A blank minimap is not uploaded, so the replay draws the world map.

Pillow comes from the ``dev`` group. Nothing here reads the network or the blob store.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

WORLD_COLS = 4
WORLD_ROWS = 3
WORLD_TILE_PX = 256
WORLD_CROP = (1002, 668)  # (width, height) of the area of the 1024 x 768 grid the floor's bounds cover

MINIMAP_TILE_PX = 512
TILE_YARDS = 1600 / 3  # one terrain tile, 533 1/3 yards
GRID_CENTRE = 32  # tile (row, col) spans world X from (32 - row) * TILE_YARDS down, and Y from (32 - col) * TILE_YARDS

DARK_CHANNEL = 8
FILLER = (109, 112, 109)
FILLER_TOLERANCE = 2
INFORMATIVE_MIN = 0.05


class MissingTile(Exception):
    """A tile the floor needs was not supplied (fetch or conversion failed), so no honest image can be made."""


def _image() -> Any:
    from PIL import Image

    return Image


def stitch_world(tiles: list[Any]) -> Any:
    """
    The floor's painted map.

    Args:
        tiles: The 12 tile images (``PIL.Image``), row-major, 3 rows of 4.

    Returns:
        An RGBA image of ``WORLD_CROP`` size.
    """
    image = _image()
    if len(tiles) != WORLD_COLS * WORLD_ROWS:
        raise ValueError(f"a world map has {WORLD_COLS * WORLD_ROWS} tiles, got {len(tiles)}")
    canvas = image.new("RGBA", (WORLD_COLS * WORLD_TILE_PX, WORLD_ROWS * WORLD_TILE_PX), (0, 0, 0, 0))
    for i, tile in enumerate(tiles):
        canvas.paste(tile.convert("RGBA"), ((i % WORLD_COLS) * WORLD_TILE_PX, (i // WORLD_COLS) * WORLD_TILE_PX))
    return canvas.crop((0, 0, *WORLD_CROP))


def minimap_size(bounds: Mapping[str, float]) -> tuple[int, int]:
    """The ``(width, height)`` in pixels of a floor's cropped minimap: 0.96 px per yard over the bounds."""
    scale = MINIMAP_TILE_PX / TILE_YARDS
    return (
        round((bounds["max_y"] - bounds["min_y"]) * scale),
        round((bounds["max_x"] - bounds["min_x"]) * scale),
    )


def stitch_minimap(tiles: Mapping[tuple[int, int], Any], bounds: Mapping[str, float]) -> Any:
    """
    The floor's minimap, cropped to its bounds.

    Args:
        tiles: Each tile image by its terrain ``(row, col)``.
        bounds: The floor's world bounds in yards (``min_x``, ``min_y``, ``max_x``, ``max_y``).

    Returns:
        An opaque RGB image of ``minimap_size(bounds)``; ground without a tile is black.
    """
    image = _image()
    scale = MINIMAP_TILE_PX / TILE_YARDS
    width, height = minimap_size(bounds)
    canvas = image.new("RGB", (width, height), (0, 0, 0))
    for (row, col), tile in tiles.items():
        # The tile's top-left corner is world (X, Y) = ((32 - row) * T, (32 - col) * T); X grows up the image and Y to
        # the left, so its pixel offset is the distance down from max_x and right from max_y.
        left = round((bounds["max_y"] - (GRID_CENTRE - col) * TILE_YARDS) * scale)
        top = round((bounds["max_x"] - (GRID_CENTRE - row) * TILE_YARDS) * scale)
        canvas.paste(tile.convert("RGB").resize((MINIMAP_TILE_PX, MINIMAP_TILE_PX)), (left, top))
    return canvas


def informative_fraction(img: Any) -> float:
    """The share of an image's pixels that are neither black nor the client's filler grey."""
    rgb = img.convert("RGB")
    total = rgb.width * rgb.height
    colours = rgb.getcolors(maxcolors=total) or []
    empty = sum(n for n, (r, g, b) in colours if _empty(r, g, b))
    return (total - empty) / total if total else 0.0


def _empty(r: int, g: int, b: int) -> bool:
    if max(r, g, b) <= DARK_CHANNEL:
        return True
    return all(abs(c - f) <= FILLER_TOLERANCE for c, f in zip((r, g, b), FILLER, strict=True))


def is_blank(img: Any) -> bool:
    """Whether a minimap has too little real ground to serve (the replay then uses the world map)."""
    return informative_fraction(img) < INFORMATIVE_MIN


def _need(tile_for: Callable[[int], Any | None], fdid: int) -> Any:
    tile = tile_for(fdid)
    if tile is None:
        raise MissingTile(str(fdid))
    return tile


def world_for(floor_tiles: list[int], tile_for: Callable[[int], Any | None]) -> Any:
    """The stitched world map of a floor whose tile file IDs are ``floor_tiles``; ``tile_for`` gives each image or None."""
    return stitch_world([_need(tile_for, fdid) for fdid in floor_tiles])


def minimap_for(
    minimap_tiles: list[tuple[int, int, int]], bounds: Mapping[str, float], tile_for: Callable[[int], Any | None]
) -> Any:
    """The stitched minimap of a floor from its ``(row, col, fdid)`` tiles."""
    return stitch_minimap({(r, c): _need(tile_for, fdid) for r, c, fdid in minimap_tiles}, bounds)
