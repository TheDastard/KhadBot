"""
scripts/data/copy_blobs.py

Copy a local data directory into the hosted bucket, key by key, through the blob store interface.

    uv run python scripts/data/copy_blobs.py --from .khadbot_data --dry-run
    uv run python scripts/data/copy_blobs.py --from .khadbot_data [--prefix events/] [--overwrite]

The source is read through ``storage.local_blob_store``, so its listing gives the plain keys (``raw/<report>/...``
without ``.zst``) and its reads give the plain bytes, whether a raw page is stored compressed or, in an older data
directory, uncompressed. The target is ``storage.default_blob_store()``, which must be the bucket
(``KHADBOT_STORAGE=s3`` with the ``KHADBOT_S3_*`` and ``AWS_*`` variables), so it compresses ``raw/`` to ``.zst``
exactly as the pipeline does. A plain upload of the directory would not.

Files at the top of the data directory (the local findings database ``khadbot.sqlite`` and its journal files) are
not blobs, so they are left out. A key the bucket already holds with the same content is skipped unless
``--overwrite`` is given, so a stopped copy is resumed by running it again. Nothing is ever deleted, in the source or
the bucket. The exit code is 1 if any key failed, 2 for bad arguments or settings.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from khadbot.config import StorageBackend, StorageConfig
from khadbot.errors import ConfigurationError
from khadbot.storage import BlobStore, InvalidKeyError, default_blob_store, local_blob_store, validate_prefix

# ---------------------------------------------------------------------------
# Copy
# ---------------------------------------------------------------------------

# A progress line every this many keys.
PROGRESS_EVERY = 100


@dataclass
class CopyReport:
    """What a copy did (or, on a dry run, would do). Byte counts are of the plain, uncompressed objects."""

    copied: int = 0
    copied_bytes: int = 0
    skipped: int = 0
    skipped_bytes: int = 0
    ignored: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)

    def summary(self, *, dry_run: bool) -> str:
        verb = "would copy" if dry_run else "copied"
        line = (
            f"{verb} {self.copied} keys ({_mb(self.copied_bytes)}), skipped {self.skipped} already in the bucket "
            f"({_mb(self.skipped_bytes)}), failed {len(self.failed)}"
        )
        if self.ignored:
            line += f"; left out {len(self.ignored)} top-level files ({', '.join(self.ignored)})"
        return line


def _mb(size: int) -> str:
    return f"{size / 1e6:.1f} MB"


def copy_blobs(
    source: BlobStore,
    target: BlobStore,
    *,
    prefix: str = "",
    overwrite: bool = False,
    dry_run: bool = False,
    log: Callable[[str], None] = print,
) -> CopyReport:
    """
    Copy every key under ``prefix`` in ``source`` to ``target``.

    A key without a ``/`` is a file at the top of the data directory, not a blob, and is left out. A key ``target``
    already holds with the same bytes is skipped unless ``overwrite``. A key that fails to read or write is recorded
    and the copy goes on. A dry run reads both stores and writes nothing.

    Raises:
        InvalidKeyError: ``prefix`` is not a valid key prefix.
    """
    validate_prefix(prefix)
    report = CopyReport()
    keys = source.list(prefix)
    report.ignored = [key for key in keys if "/" not in key]
    keys = [key for key in keys if "/" in key]
    in_target = set() if overwrite else set(target.list(prefix))
    for done, key in enumerate(keys, start=1):
        try:
            data = source.get(key)
            if data is None:  # removed since the listing
                continue
            if key in in_target and target.get(key) == data:
                report.skipped += 1
                report.skipped_bytes += len(data)
            else:
                if dry_run:
                    log(f"would copy {key} ({len(data)} bytes)")
                else:
                    target.put(key, data)
                report.copied += 1
                report.copied_bytes += len(data)
        except Exception as exc:  # noqa: BLE001 - one bad key must not stop the rest
            report.failed.append((key, f"{type(exc).__name__}: {exc}"))
            log(f"FAILED {key}: {type(exc).__name__}: {exc}")
        if done % PROGRESS_EVERY == 0 and done < len(keys):
            log(
                f"{done}/{len(keys)} keys: {report.copied} copied, {report.skipped} skipped, {len(report.failed)} failed"
            )
    return report


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Copy a local data directory into the hosted bucket.")
    parser.add_argument("--from", dest="source", type=Path, required=True, help="Local data directory to copy")
    parser.add_argument("--prefix", default="", help="Copy only keys starting with this, e.g. events/ or raw/ABC")
    parser.add_argument("--overwrite", action="store_true", help="Write every key, even one the bucket already holds")
    parser.add_argument("--dry-run", action="store_true", help="List what would be copied; write nothing")
    args = parser.parse_args(argv)

    if not args.source.is_dir():
        print(f"{args.source} is not a directory.", file=sys.stderr)
        return 2
    try:
        validate_prefix(args.prefix)
    except InvalidKeyError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    storage = StorageConfig()
    if storage.backend is not StorageBackend.S3 or not storage.s3_bucket:
        print("Set KHADBOT_STORAGE=s3 and KHADBOT_S3_BUCKET: there is no bucket to copy into.", file=sys.stderr)
        return 2
    try:
        target = default_blob_store()
    except ConfigurationError as exc:  # the hosted group (boto3) is not installed
        print(str(exc), file=sys.stderr)
        return 2

    print(f"Copying {args.source} into {target!r}" + (" (dry run)" if args.dry_run else ""))
    report = copy_blobs(
        local_blob_store(args.source), target, prefix=args.prefix, overwrite=args.overwrite, dry_run=args.dry_run
    )
    print(report.summary(dry_run=args.dry_run))
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
