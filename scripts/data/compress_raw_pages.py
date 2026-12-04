"""
scripts/data/compress_raw_pages.py

Compress the uncompressed raw WCL page cache of a local data directory in place, once, to reclaim disk space.

    uv run python scripts/data/compress_raw_pages.py --data-dir .khadbot_data --dry-run
    uv run python scripts/data/compress_raw_pages.py --data-dir .khadbot_data

Local mode writes everything under ``<data-dir>/raw`` zstd-compressed as ``<name>.zst`` and still reads the plain
objects an older data directory holds (``storage.local_blob_store``), so running this is optional. Each plain object
is compressed to ``<name>.zst`` with the store's level, the compressed bytes are checked to decompress to the
original, and only then is the plain file removed. A plain file that already has a ``.zst`` twin (a rewrite stopped
half way) is removed, since the ``.zst`` object is what the store reads. Running it again finds nothing to do.

Stop any ingest on the data directory first. Compressing changes the cached pages' stored sizes, which are part of a
pull's ingest input fingerprint, so the next ingest of each report re-reads and re-normalizes its pulls once (no WCL
request; a pull whose events come out the same only has its fingerprint recorded again).
"""

from __future__ import annotations

import argparse
from pathlib import Path

import zstandard

from khadbot.storage import TMP_SUFFIX, ZST_SUFFIX, atomic_write
from khadbot.storage.compressed import DEFAULT_LEVEL

# ---------------------------------------------------------------------------
# Compression
# ---------------------------------------------------------------------------


def plain_files(raw: Path) -> list[Path]:
    """The uncompressed objects under ``raw``: every file that is neither ``.zst`` nor a temporary write."""
    return sorted(p for p in raw.rglob("*") if p.is_file() and not p.name.endswith((ZST_SUFFIX, TMP_SUFFIX)))


def compress_raw(data_dir: Path, *, dry_run: bool = False, level: int = DEFAULT_LEVEL) -> tuple[int, int, int]:
    """
    Compress every plain object under ``<data_dir>/raw`` in place.

    Returns:
        ``(files, bytes_before, bytes_after)``: how many plain files were (or with ``dry_run`` would be) replaced,
        their total size, and the total size of their ``.zst`` replacements (with ``dry_run``, the size they would
        have).
    """
    raw = data_dir / "raw"
    if not raw.is_dir():
        return 0, 0, 0
    compressor = zstandard.ZstdCompressor(level=level)
    decompressor = zstandard.ZstdDecompressor()
    files = before = after = 0
    for path in plain_files(raw):
        data = path.read_bytes()
        target = path.with_name(path.name + ZST_SUFFIX)
        if target.exists():
            packed = target.read_bytes()  # the store reads this one; the plain file is a leftover
        else:
            packed = compressor.compress(data)
            if decompressor.decompress(packed) != data:
                raise RuntimeError(f"{path}: compressed copy does not round-trip; left as it is")
            if not dry_run:
                atomic_write(target, packed)
        if not dry_run:
            path.unlink()
        files += 1
        before += len(data)
        after += len(packed)
    return files, before, after


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[1], formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--data-dir", type=Path, required=True, help="Local data directory (KHADBOT_DATA_DIR)")
    parser.add_argument("--dry-run", action="store_true", help="Report what would be compressed; change nothing")
    args = parser.parse_args()
    files, before, after = compress_raw(args.data_dir, dry_run=args.dry_run)
    verb = "would compress" if args.dry_run else "compressed"
    ratio = f" ({before / after:.1f}x)" if after else ""
    print(f"{verb} {files} raw objects: {before / 1e6:.1f} MB -> {after / 1e6:.1f} MB{ratio}")


if __name__ == "__main__":
    main()
