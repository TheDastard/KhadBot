"""
scripts/data/arena_capture/portraits.py

Renders the portraits of bosses and minions from the game client, each creature seen through its model's own portrait
camera, with the wow.export copy ``capture.py`` sets up. ``docs/npc-portraits.md`` says how to add and tune one.

    uv run python scripts/data/arena_capture/portraits.py <season> [--only <name> ...]    render
    uv run python scripts/data/arena_capture/portraits.py <season> --publish              write to the art repository

``<season>`` is a file in ``config/portraits/`` without ``.yaml``. Every creature uses the shared camera and light
(``DEFAULTS``) unless its recipe overrides them. A run writes ``<data>/portraits/<season>/``: ``<name>.png`` (256 px,
transparent) for each creature rendered, and ``sheet.png``, all of them on the replay's disc, large and at marker size.

``--publish`` renders nothing: it writes the season's finished images to the private art repository (``KhadBot-Art``) as
WebP and their SHA-256 into the season's file. ``upload_portraits.py`` stores them for the API.

Needs what ``capture.py`` needs. Nothing it renders is committed here.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))  # sibling modules
import capture  # noqa: E402

from khadbot.api.portraits import (  # noqa: E402
    DEFAULT_PORTRAITS_DIR,
    PortraitFile,
    Recipe,
    load_portrait_file,
)
from khadbot.errors import ConfigurationError  # noqa: E402

SIZE = 256  # pixels of a finished portrait
RENDER_SIZE = 1024  # drawn larger, then scaled down for smooth edges
DISC = (10, 12, 20)  # what the sheet draws behind a portrait; the images themselves are transparent
MARKER_PX = 28
WEBP_QUALITY = 90

# The camera and light every portrait shares. A recipe overrides any key; `light` is merged key by key.
DEFAULTS: dict[str, Any] = {
    "zoom": 1.0,
    "shift": [0.0, 0.0],
    "animation": 0,
    "time": 0.0,
    "light": {
        "ambient": [0.40, 0.42, 0.50],
        "diffuse": [0.88, 0.83, 0.74],
        "dir": [0.75, -0.75, -0.6],
        "rim": [0.4, 0.6, 1.0, 0.8],
        "spec": 0.5,
    },
}


# ---------------------------------------------------------------------------
# Recipes
# ---------------------------------------------------------------------------


def load(season: str) -> PortraitFile:
    """A season's recipes; raises ``ConfigurationError`` when there is no such file or it is not valid."""
    return load_portrait_file(DEFAULT_PORTRAITS_DIR / f"{season}.yaml")


def job_item(recipe: Recipe, defaults: Mapping[str, Any] = DEFAULTS) -> dict[str, Any]:
    """What ``capture.js`` draws for a recipe: the shared settings with the recipe's own on top."""
    own = recipe.model_dump(exclude_none=True, exclude={"npc_ids", "display_id", "radius"})
    light = {**defaults["light"], **own.pop("light", {})}
    return {**defaults, **own, "display": recipe.display_id, "light": light}


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def cutout(black: np.ndarray, white: np.ndarray, size: int = SIZE) -> Image.Image:
    """
    The creature with its true transparency, from its renders on black and on white (rows top first, 0 to 1).

    What is opaque looks the same on both. A glow adds light without covering anything, so it is as opaque as it is
    bright.
    """
    alpha = np.clip(1 - (white - black).min(axis=2), 0, 1)
    alpha = np.maximum(alpha, black.max(axis=2))
    premultiplied = (np.dstack([black, alpha]) * 255).round().astype(np.uint8)
    return Image.fromarray(premultiplied, "RGBa").resize((size, size), Image.Resampling.LANCZOS).convert("RGBA")


def icon(path: Path, size: int = SIZE) -> Image.Image:
    """A client icon without its bevelled border, scaled up to a portrait's size."""
    image = Image.open(path).convert("RGBA")
    edge = round(image.width * 0.08)
    inner = image.crop((edge, edge, image.width - edge, image.height - edge))
    return inner.resize((size, size), Image.Resampling.LANCZOS)


def _finish(raw: Path, name: str) -> Image.Image | None:
    """The finished portrait from what the viewer wrote, or None when it wrote nothing for this creature."""
    if (raw / f"{name}.blp").exists():
        return icon(raw / f"{name}.blp")
    files = [raw / f"{name}.{tag}.rgba" for tag in "bw"]
    if not all(f.exists() and f.stat().st_size == RENDER_SIZE**2 * 4 for f in files):
        return None
    black, white = (
        np.frombuffer(f.read_bytes(), np.uint8).reshape(RENDER_SIZE, RENDER_SIZE, 4)[::-1, :, :3] / 255.0 for f in files
    )
    return cutout(black, white)


def render(viewer: capture.Viewer, items: Sequence[Mapping[str, Any]], out: Path, product: str = "wow") -> list[str]:
    """
    Render every item into ``out``; returns what failed, one line each.

    The viewer keeps memory for creatures it has shown, so a long list can close it: as long as a try finished
    something, the next one restarts it for the rest.

    Raises:
        CaptureError: The viewer closed without finishing a single creature.
    """
    raw = out / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    for f in raw.iterdir():
        f.unlink()
    left, failed = {str(i["name"]): dict(i) for i in items}, []
    while left:
        job = {
            "open": {"product": product, "portraits": True},
            "size": RENDER_SIZE,
            "portraits": list(left.values()),
        }
        before, problem = len(left), None
        try:
            for fact in viewer.run(job, "portraits", raw).get("portraits", []):
                if note := fact.get("error") or fact.get("skipped"):
                    failed.append(f"{fact['name']}: {note.splitlines()[0]}")
                    left.pop(fact["name"], None)
        except capture.CaptureError as e:
            problem = e
        for name in list(left):
            image = _finish(raw, name)
            if image is not None:
                image.save(out / f"{name}.png")
                del left[name]
        if left and len(left) == before:
            raise problem or capture.CaptureError(f"nothing rendered for {', '.join(left)}")
        if left:
            print(f"{problem or 'incomplete'}; {len(left)} left", flush=True)
    for f in raw.iterdir():
        f.unlink()
    raw.rmdir()
    return failed


def on_disc(image: Image.Image, px: int, disc: tuple[int, int, int] = DISC) -> Image.Image:
    """The portrait on a filled circle, ``px`` across."""
    big = Image.new("RGBA", image.size, (*disc, 255))
    big.alpha_composite(image)
    mask = Image.new("L", (image.width * 4, image.height * 4))
    ImageDraw.Draw(mask).ellipse((0, 0, mask.width - 1, mask.height - 1), fill=255)
    big.putalpha(mask.resize(image.size, Image.Resampling.LANCZOS))
    return big.resize((px, px), Image.Resampling.LANCZOS)


def sheet(images: Mapping[str, Image.Image], columns: int = 6) -> Image.Image:
    """Every portrait on its disc with its name, and once more at marker size."""
    cell = 200
    rows = -(-len(images) // columns)
    page = Image.new("RGB", (columns * cell, rows * (cell + 20)), (58, 66, 74))
    draw = ImageDraw.Draw(page)
    for i, (name, image) in enumerate(images.items()):
        x, y = i % columns * cell, i // columns * (cell + 20)
        big, small = on_disc(image, 160), on_disc(image, MARKER_PX)
        page.paste(big, (x + 4, y + 8), big)
        page.paste(small, (x + 166, y + 8), small)
        draw.text((x + 6, y + 174), name, fill="white")
    return page


# ---------------------------------------------------------------------------
# Publishing
# ---------------------------------------------------------------------------


def art_folder(art: Path) -> Path:
    """The art repository's portraits folder, of season folders. Raises ``CaptureError`` when it isn't cloned there."""
    if not art.is_dir():
        raise capture.CaptureError(f"no art repository at {art}: clone KhadBot-Art there or pass --art-dir")
    return art / "portraits"


def with_images(text: str, images: Mapping[str, str]) -> str:
    """A season's file with its ``images`` section, always the last one, replaced."""
    text = re.sub(r"\n+(# [^\n]*\n)?images:.*\Z", "\n", text, flags=re.S)
    lines = "".join(f"  {name}: {digest}\n" for name, digest in images.items())
    return f"{text.rstrip()}\n\n# The finished images' SHA-256, written by portraits.py --publish\nimages:\n{lines}"


def publish(season: str, file: PortraitFile, renders: Path, art: Path, folder: Path = DEFAULT_PORTRAITS_DIR) -> int:
    """
    Write the season's portraits to the art repository and their hashes into its file. One that hasn't changed keeps
    its file; one no recipe makes any more is removed. Returns how many changed.

    Raises:
        CaptureError: A portrait isn't rendered, or the art repository isn't at ``art``.
    """
    missing = [c.name for c in file.creatures if not (renders / f"{c.name}.png").exists()]
    if missing:
        raise capture.CaptureError(f"not rendered: {', '.join(missing)}")
    out = art_folder(art) / season
    out.mkdir(parents=True, exist_ok=True)
    images, changed = {}, 0
    for c in file.creatures:
        path = out / f"{c.name}.webp"
        before = path.read_bytes() if path.exists() else None
        with Image.open(renders / f"{c.name}.png") as image:
            image.save(path, format="WEBP", quality=WEBP_QUALITY, method=6)
        data = path.read_bytes()
        changed += data != before
        images[c.name] = hashlib.sha256(data).hexdigest()
    for path in out.glob("*.webp"):
        if path.stem not in images:
            path.unlink()
            changed += 1
    recipe = folder / f"{season}.yaml"
    recipe.write_text(with_images(recipe.read_text(encoding="utf-8"), images), encoding="utf-8", newline="\n")
    return changed


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render boss and minion portraits from the game client.")
    parser.add_argument("season", help="a file in config/portraits/ without .yaml")
    parser.add_argument("--only", nargs="+", metavar="NAME", help="render only these creatures")
    parser.add_argument("--publish", action="store_true", help="write the finished images to the art repository")
    parser.add_argument("--art-dir", type=Path, help="the KhadBot-Art checkout (default: beside the main checkout)")
    args = parser.parse_args(argv)
    try:
        file = load(args.season)
        recipes = file.creatures
        unknown = set(args.only or ()) - {r.name for r in recipes}
        if unknown:
            raise ConfigurationError(f"{args.season} has no {', '.join(sorted(unknown))}")
        data = capture.data_root()
        out = data / "portraits" / args.season
        if args.publish:
            changed = publish(args.season, file, out, args.art_dir or capture.art_root())
            print(f"{changed} changed of {len(recipes)} in {args.season}")
            return 0
        viewer = capture.Viewer(data / "tools" / "wowexport-capture")
        with viewer.lock():
            viewer.setup()
            items = [job_item(r) for r in recipes if not args.only or r.name in args.only]
            failed = render(viewer, items, out, file.product)
    except (ConfigurationError, capture.CaptureError, capture.wowexport_patch.PatchError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    done = {r.name: Image.open(out / f"{r.name}.png") for r in recipes if (out / f"{r.name}.png").exists()}
    if done:
        sheet(done).save(out / "sheet.png")
    print(f"{out / 'sheet.png'}: {len(done)} of {len(recipes)} portraits")
    for line in failed:
        print(f"failed: {line}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
