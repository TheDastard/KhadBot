"""
scripts/data/upload_portraits.py

Uploads the NPC portraits' finished images to the blob store, so the API can serve them (``docs/npc-portraits.md``). For
each creature in ``config/portraits/`` it takes ``portraits/<season>/<name>.webp`` from the private art repository
(``KhadBot-Art``, cloned beside the main checkout) and stores it as ``art/npcs/<display_id>.webp``, then writes the
index ``art/npcs/index.json``. The checks, the report and the store are ``upload_arenas.py``'s.

    uv run python scripts/data/upload_portraits.py [--dry-run] [--art-dir <checkout>]

``--dry-run`` checks but writes nothing. Exits 1 when a portrait was refused; the replay draws a plain marker for it.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent))
from upload_arenas import ArtImage, UploadReport, art_root, print_report, upload_images  # noqa: E402

from khadbot.api.art_files import NPCS_INDEX_KEY, npc_key  # noqa: E402
from khadbot.api.portraits import Portraits, load_portraits  # noqa: E402
from khadbot.errors import ConfigurationError  # noqa: E402
from khadbot.storage import BlobStore  # noqa: E402


def upload_portraits(portraits: Portraits, art: Path, blobs: BlobStore, *, dry_run: bool = False) -> UploadReport:
    """``upload_images`` for portraits, from ``art``, the art repository."""
    images = {
        str(display): ArtImage(p.image, art / "portraits" / p.season / f"{p.name}.webp")
        for display, p in portraits.by_display.items()
    }
    return upload_images(images, blobs, key=npc_key, index_key=NPCS_INDEX_KEY, dry_run=dry_run)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Upload the NPC portraits' finished images.")
    parser.add_argument("--art-dir", type=Path, help="the KhadBot-Art checkout (default: beside the main checkout)")
    parser.add_argument("--dry-run", action="store_true", help="check, write nothing to the store")
    args = parser.parse_args(argv)
    load_dotenv()
    from khadbot import wiring

    try:
        art = args.art_dir or art_root()
        report = upload_portraits(load_portraits(), art, wiring.blob_store(), dry_run=args.dry_run)
    except ConfigurationError as exc:
        print(exc, file=sys.stderr)
        return 2
    return print_report(report, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
