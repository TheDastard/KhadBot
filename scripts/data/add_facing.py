"""
scripts/data/add_facing.py

Give the pulls already in the event store their facing table (which way each enemy unit faced), from their cached raw
WCL pages. No WCL request is made.

    uv run python scripts/data/add_facing.py --dry-run
    uv run python scripts/data/add_facing.py [--report CODE ...]

It works on the configured stores (the data directory, or the bucket in hosted mode), and writes only each pull's
facing table and the two facing fields of its ``pulls.json`` record (``ingest.add_facing``). The events, positions and
builds stay as they are, and so do their hashes, so no records are rebuilt and no cached review goes stale. A process
job adds the table too, but it also normalizes a pull again when the way events are normalized has changed since.

A dry run does the same work against copies of the writes held in memory, so its counts and its check that no hash
changed are of the real result. A pull whose raw pages are gone (hosted mode keeps them for 14 days) has no facing.
Running it again finds nothing to do. The exit code is 1 if any pull failed or any hash changed.
"""

from __future__ import annotations

import argparse
import builtins
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from khadbot import wiring
from khadbot.encounter.ingest import FacingOutcome, add_facing
from khadbot.encounter.ingest.fetch import RawPageCache
from khadbot.encounter.store import EventStore, ParquetEventStore, StoredPull
from khadbot.storage import BlobInfo, BlobStore

# ---------------------------------------------------------------------------
# Dry run
# ---------------------------------------------------------------------------


class DryRunBlobStore:
    """A ``BlobStore`` that reads ``inner`` and keeps every write in memory, so ``inner`` never changes."""

    def __init__(self, inner: BlobStore) -> None:
        self.inner = inner
        self.written: dict[str, bytes] = {}

    def get(self, key: str) -> bytes | None:
        return self.written[key] if key in self.written else self.inner.get(key)

    def put(self, key: str, data: bytes) -> None:
        self.written[key] = data

    def exists(self, key: str) -> bool:
        return key in self.written or self.inner.exists(key)

    def list(self, prefix: str = "") -> builtins.list[str]:
        return self.inner.list(prefix)

    def list_info(self, prefix: str = "") -> builtins.list[BlobInfo]:
        return self.inner.list_info(prefix)

    def delete(self, key: str) -> None:
        raise NotImplementedError("adding facings deletes nothing")


# ---------------------------------------------------------------------------
# Adding facings
# ---------------------------------------------------------------------------


@dataclass
class FacingReport:
    """What a run did (or, on a dry run, would do), by pull."""

    outcomes: Counter[FacingOutcome] = field(default_factory=Counter)
    failed: list[tuple[str, str]] = field(default_factory=list)
    hashes_changed: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failed and not self.hashes_changed

    def summary(self, *, dry_run: bool) -> str:
        verb = "would add" if dry_run else "added"
        return (
            f"{verb} facings to {self.outcomes[FacingOutcome.WRITTEN]} pulls; "
            f"{self.outcomes[FacingOutcome.CURRENT]} already had them, "
            f"{self.outcomes[FacingOutcome.NO_PAGES]} have no raw pages left, {len(self.failed)} failed; "
            f"events, positions or builds hashes changed on {len(self.hashes_changed)} pulls"
        )


def _review_inputs(record: StoredPull | None) -> tuple[object, ...] | None:
    """What a review's cache key takes from the pull's stored record."""
    return None if record is None else (record.pull, record.events_hash, record.positions_hash, record.builds_hash)


def add_facings(
    store: EventStore, cache: RawPageCache, reports: Sequence[str] | None = None, *, log: Callable[[str], None] = print
) -> FacingReport:
    """Run ``add_facing`` on every stored pull of ``reports`` (None: of every report); a pull that fails is recorded."""
    report = FacingReport()
    codes = list(reports) if reports else store.reports()
    for n, code in enumerate(codes, start=1):
        pulls = store.pulls(code)
        if not pulls:
            report.failed.append((code, "no stored pulls"))
        for pull in pulls:
            key = pull.pull_key
            before = _review_inputs(store.stored_pull(key))
            try:
                report.outcomes[add_facing(store, cache, key)] += 1
            except Exception as exc:  # noqa: BLE001 - one bad pull must not stop the rest
                report.failed.append((key, f"{type(exc).__name__}: {exc}"))
            if _review_inputs(store.stored_pull(key)) != before:
                report.hashes_changed.append(key)
        log(f"[{n}/{len(codes)}] {code}: {len(pulls)} pulls")
    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[1], formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--report", action="append", metavar="CODE", help="Only this report (repeatable; default: all)")
    parser.add_argument("--dry-run", action="store_true", help="Report what would change; write nothing")
    args = parser.parse_args(argv)
    blobs = wiring.blob_store()
    if args.dry_run:
        blobs = DryRunBlobStore(blobs)
        store: EventStore = ParquetEventStore(blobs)  # nothing real is written, so no lock across processes
    else:
        store = wiring.event_store(blobs)
    report = add_facings(store, wiring.raw_cache(blobs), args.report)
    for key, reason in report.failed:
        print(f"failed: {key}: {reason}", file=sys.stderr)
    for key in report.hashes_changed:
        print(f"hash changed while running (another job writing this pull?): {key}", file=sys.stderr)
    print(report.summary(dry_run=args.dry_run))
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
