"""
scripts/data/upload_art.py

Uploads every image in the art manifest (``config/registries/art_files.yaml``) to the blob store, so the API can serve
them (``docs/game-art.md``). It reads every client file ID the manifest names from the installed game in one pass
(``client_data.export_files``: live, then the PTR for files live lacks) into a temporary folder that is removed
afterwards, converts each BLP to an RGBA PNG and stores it as ``art/files/<fdid>.png``; a PNG whose bytes match the
stored object is left alone. Last it writes ``art/index.json`` (file ID -> short hash of the stored PNG) for every
manifest file now stored, so a run cut short never indexes a file that isn't there. Stored files the manifest no longer
names are reported, never deleted.

A file that is unreadable, in no installed build or not convertible is reported and the run goes on. Images are read
fresh on every run. The store is the one ``wiring.blob_store()`` picks: the local data directory, or with
``KHADBOT_STORAGE=s3`` the bucket. The images are never committed.

Needs the installed game and the reader's setup (``client_data.py``), and Pillow, which the ``dev`` group installs, so
``uv run`` has it:

    uv run python scripts/data/upload_art.py [--dry-run]

``--dry-run`` reads and converts but writes nothing to the store. Exits 1 when any file failed; the summary then names
the manifest files the index lacks (a failed file stored by an earlier run stays indexed), which the dashboard draws as
fallbacks until a rerun uploads them. Exits 2, before anything is stored, when the manifest or Pillow can't be loaded
or the game can't be read at all.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import tempfile
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent))  # sibling module: client_data.py
from client_data import ClientDataError, FilesUnreadable, export_files  # noqa: E402

from khadbot.api.art_files import (  # noqa: E402
    ART_FILES_PREFIX,
    ART_INDEX_KEY,
    file_key,
    load_art_files,
)
from khadbot.errors import ConfigurationError, missing_group_message  # noqa: E402
from khadbot.storage import BlobStore  # noqa: E402

# ---------------------------------------------------------------------------
# Conversion
# ---------------------------------------------------------------------------


def _pillow() -> Any:
    """Pillow's ``Image`` module; the ``dev`` group installs it (the API never converts art)."""
    try:
        from PIL import Image
    except ImportError as exc:
        raise ImportError(missing_group_message("dev", "Converting client art") + f"\n({exc})") from exc
    return Image


def to_png(data: bytes) -> bytes:
    """An image file's bytes (BLP, or anything else Pillow reads) as RGBA PNG bytes."""
    with _pillow().open(io.BytesIO(data)) as image:
        out = io.BytesIO()
        image.convert("RGBA").save(out, format="PNG")
    return out.getvalue()


def short_hash(png: bytes) -> str:
    """The index's version of a PNG: the first 16 hex digits of its SHA-256."""
    return hashlib.sha256(png).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------


@dataclass
class UploadReport:
    """
    What a run did, by client file ID.

    Attributes:
        written: Files stored (or, on a dry run, that would be).
        unchanged: Files whose stored PNG already matched.
        failed: Files that could not be read or converted, with the reason.
        stale: Stored files under ``art/files/`` the manifest no longer names (left in place).
        index: The index written (empty on a dry run): file ID string -> short hash.
        index_written: Whether the index object changed.
        bytes_stored: Total size of the manifest's stored PNGs after the run.
    """

    written: list[int] = field(default_factory=list)
    unchanged: list[int] = field(default_factory=list)
    failed: dict[int, str] = field(default_factory=dict)
    stale: list[str] = field(default_factory=list)
    index: dict[str, str] = field(default_factory=dict)
    index_written: bool = False
    bytes_stored: int = 0


def read_files(fdids: Sequence[int], out: Path) -> tuple[dict[int, Path], dict[int, str]]:
    """
    Read the files from the installed game into ``out``.

    Args:
        fdids: The client file IDs.
        out: The folder to write them to.

    Returns:
        Where each file that was read is, and why each of the others wasn't, by file ID.

    Raises:
        ClientDataError: The game can't be read at all.
    """
    unreadable: dict[int, str] = {}
    try:
        files = export_files(fdids, out)
        read, absent, skipped = files.read, files.absent, files.skipped_products
    except FilesUnreadable as exc:  # a ClientDataError, but every other file was still read
        unreadable = exc.files
        read, absent, skipped = exc.read, exc.absent, exc.skipped_products
    missing = "in no installed build"
    if skipped:
        missing += f" that was looked at ({', '.join(skipped)} is not installed, so it may be there)"
    reasons = unreadable | dict.fromkeys(absent, missing)
    return read, {fdid: f"read failed: {reason}" for fdid, reason in reasons.items()}


def _convert(path: Path) -> bytes | str:
    """The file's PNG, or the reason it failed (so one bad file never stops the run)."""
    try:
        return to_png(path.read_bytes())
    except (OSError, ValueError) as exc:  # Pillow raises these for a file it can't read
        return f"convert failed: {type(exc).__name__}: {exc}"


def upload_art(file_ids: Iterable[int], blobs: BlobStore, *, dry_run: bool = False) -> UploadReport:
    """
    Read, convert and store each file, then write the index of every one now stored.

    Args:
        file_ids: The client file IDs to upload (the manifest's).
        blobs: The store to write to.
        dry_run: Read and convert, but write nothing to ``blobs``.

    Returns:
        What was written, left unchanged, failed and found stale.

    Raises:
        ClientDataError: The game can't be read at all; nothing was stored.
    """
    ids = sorted(set(file_ids))
    report = UploadReport()
    stored: dict[int, bytes] = {}
    with tempfile.TemporaryDirectory(prefix="khadbot-art-", ignore_cleanup_errors=True) as folder:
        read, unread = read_files(ids, Path(folder))
        for fdid in ids:
            result = unread[fdid] if fdid in unread else _convert(read[fdid])
            existing = blobs.get(file_key(fdid))
            if isinstance(result, str):
                report.failed[fdid] = result
                if existing is not None:
                    stored[fdid] = existing  # an earlier run's file is still served
                continue
            if existing == result:
                report.unchanged.append(fdid)
            else:
                if not dry_run:
                    blobs.put(file_key(fdid), result)
                report.written.append(fdid)
            stored[fdid] = result

    wanted = {file_key(fdid) for fdid in ids}
    report.stale = sorted(key for key in blobs.list(ART_FILES_PREFIX) if key not in wanted)
    report.bytes_stored = sum(len(png) for png in stored.values())
    if dry_run:
        return report
    report.index = {str(fdid): short_hash(stored[fdid]) for fdid in ids if fdid in stored}
    body = (json.dumps(report.index, indent=0) + "\n").encode("utf-8")
    if blobs.get(ART_INDEX_KEY) != body:
        blobs.put(ART_INDEX_KEY, body)  # last, after every file it names
        report.index_written = True
    return report


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Upload every image in the art manifest, read from the installed game, to the blob store."
    )
    parser.add_argument("--manifest", type=Path, help="art manifest file (default: the shipped one)")
    parser.add_argument("--dry-run", action="store_true", help="read and convert, write nothing to the store")
    args = parser.parse_args(argv)
    load_dotenv()
    try:
        manifest = load_art_files(args.manifest) if args.manifest else load_art_files()
        _pillow()
    except (ConfigurationError, ImportError) as exc:
        print(exc, file=sys.stderr)
        return 2
    from khadbot import wiring

    started = time.monotonic()
    try:
        report = upload_art(manifest.file_ids(), wiring.blob_store(), dry_run=args.dry_run)
    except ClientDataError as exc:
        print(exc, file=sys.stderr)
        return 2
    elapsed = time.monotonic() - started

    verb = "would write" if args.dry_run else "wrote"
    print(f"{verb} {len(report.written)}, unchanged {len(report.unchanged)}, failed {len(report.failed)}")
    for fdid, reason in report.failed.items():
        print(f"  failed {fdid}: {reason}")
    print(f"stale (stored, not in the manifest; left in place) {len(report.stale)}: {', '.join(report.stale) or '-'}")
    if not args.dry_run:
        state = "written" if report.index_written else "unchanged"
        print(f"index {ART_INDEX_KEY}: {len(report.index)} files, {state}")
        unindexed = sorted(fdid for fdid in manifest.file_ids() if str(fdid) not in report.index)
        if unindexed:
            print(
                f"PARTIAL UPLOAD: the index lacks {len(unindexed)} of {len(manifest.file_ids())} manifest files "
                f"(drawn as fallbacks until a rerun uploads them): {', '.join(map(str, unindexed))}"
            )
    print(f"{report.bytes_stored / 1024:.0f} KB of PNGs for the manifest; {elapsed:.1f} s")
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
