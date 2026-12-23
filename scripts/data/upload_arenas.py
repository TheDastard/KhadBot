"""
scripts/data/upload_arenas.py

Uploads the arena backgrounds' finished images to the blob store, so the API can serve them
(``docs/arena-backgrounds/README.md``). For each file in ``config/arenas/`` it takes the image of the same name from the
private art repository (``KhadBot-Art``, cloned beside the main checkout) and stores it as ``art/arenas/<name>.webp``;
one already stored is left alone. Last it writes ``art/arenas/index.json`` (name -> short hash) for every background now
stored, an earlier upload's included.

An image is refused when its SHA-256 isn't the one the background's file names (``image``): the art checkout is behind
or ahead of this one, and the image may cover other bounds. The store is the one ``wiring.blob_store()`` picks: the
local data directory, or with ``KHADBOT_STORAGE=s3`` the bucket.

    uv run python scripts/data/upload_arenas.py [<name> ...] [--dry-run] [--art-dir <checkout>]

``--dry-run`` checks but writes nothing. Exits 1 when a background was refused; the replay draws a plain grid for it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent / "arena_capture"))
from capture import CaptureError, art_folder, art_root  # noqa: E402

from khadbot.api.arenas import Arena, load_arenas  # noqa: E402
from khadbot.api.art_files import ARENAS_INDEX_KEY, arena_key  # noqa: E402
from khadbot.errors import ConfigurationError  # noqa: E402
from khadbot.storage import BlobStore  # noqa: E402


@dataclass
class UploadReport:
    """What a run did, by image name: stored (with its size in bytes), already stored, and refused with the reason."""

    written: dict[str, int] = field(default_factory=dict)
    unchanged: list[str] = field(default_factory=list)
    refused: dict[str, str] = field(default_factory=dict)
    index: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ArtImage:
    """An image to store: the SHA-256 its settings file names, and where the art repository has it, if it does."""

    digest: str | None
    path: Path | None


def _stored_index(blobs: BlobStore, key: str) -> dict[str, str]:
    try:
        data = json.loads(blobs.get(key) or b"{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def upload_images(
    images: Mapping[str, ArtImage],
    blobs: BlobStore,
    *,
    key: Callable[[str], str],
    index_key: str,
    dry_run: bool = False,
) -> UploadReport:
    """
    Check, store and index each image.

    Args:
        images: The images to upload, by name.
        blobs: The store to write to.
        key: The blob key of a name.
        index_key: The blob key of the index (name -> short hash).
        dry_run: Check, but write nothing to ``blobs``.

    Returns:
        What was written, left unchanged and refused. A refused image keeps what an earlier run stored.
    """
    report = UploadReport(index=_stored_index(blobs, index_key))
    for name, image in images.items():
        if image.digest is None or image.path is None or not image.path.exists():
            report.refused[name] = (
                "no finished image: publish it" if image.digest is None else "not in the art repository: pull it"
            )
            continue
        data = image.path.read_bytes()
        if hashlib.sha256(data).hexdigest() != image.digest:
            report.refused[name] = "the art repository holds another image than its settings file names"
            continue
        if blobs.get(key(name)) == data:
            report.unchanged.append(name)
        else:
            if not dry_run:
                blobs.put(key(name), data)
            report.written[name] = len(data)
        report.index[name] = image.digest[:16]
    body = (json.dumps(report.index, indent=0, sort_keys=True) + "\n").encode("utf-8")
    if not dry_run and blobs.get(index_key) != body:
        blobs.put(index_key, body)  # last, after every image it names
    return report


def upload_arenas(arenas: Mapping[str, Arena], art: Path, blobs: BlobStore, *, dry_run: bool = False) -> UploadReport:
    """``upload_images`` for backgrounds, from ``art``, the art repository's folder of season folders."""
    images = {name: ArtImage(arena.image, next(art.glob(f"*/{name}.webp"), None)) for name, arena in arenas.items()}
    return upload_images(images, blobs, key=arena_key, index_key=ARENAS_INDEX_KEY, dry_run=dry_run)


def print_report(report: UploadReport, *, dry_run: bool) -> int:
    """Print what a run did; returns the exit code."""
    print(f"{'would write' if dry_run else 'wrote'} {len(report.written)}, unchanged {len(report.unchanged)}")
    for name, size in report.written.items():
        print(f"  {name}: {size / 1e6:.2f} MB")
    for name, reason in report.refused.items():
        print(f"  refused {name}: {reason}")
    return 1 if report.refused else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Upload the arena backgrounds' finished images.")
    parser.add_argument("names", nargs="*", help="background names (default: every one)")
    parser.add_argument("--art-dir", type=Path, help="the KhadBot-Art checkout (default: beside the main checkout)")
    parser.add_argument("--dry-run", action="store_true", help="check, write nothing to the store")
    args = parser.parse_args(argv)
    load_dotenv()
    from khadbot import wiring

    try:
        known = load_arenas().by_name
        if unknown := sorted(set(args.names) - known.keys()):
            raise ConfigurationError(f"not arena backgrounds: {', '.join(unknown)}")
        picked = {name: known[name] for name in args.names or known}
        art = art_folder(args.art_dir or art_root())
        report = upload_arenas(picked, art, wiring.blob_store(), dry_run=args.dry_run)
    except (CaptureError, ConfigurationError) as exc:
        print(exc, file=sys.stderr)
        return 2
    return print_report(report, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
