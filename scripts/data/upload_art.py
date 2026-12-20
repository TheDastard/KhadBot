"""
scripts/data/upload_art.py

Uploads every image in the art manifest (``config/registries/art_files.yaml``) to the blob store, so the API can serve
them (``docs/game-art.md``). For each client file ID the manifest names it fetches the file from wago.tools
(``GET /api/casc/<fdid>``, a BLP), converts it to an RGBA PNG and stores it as ``art/files/<fdid>.png``; a PNG whose
bytes match the stored object is left alone. Last it writes ``art/index.json`` (file ID -> short hash of the stored PNG)
for every manifest file now stored, so a run cut short never indexes a file that isn't there. Stored files the
manifest no longer names are reported, never deleted.

It then stitches each floor of the floor registry (``config/registries/floors.yaml``) into two PNGs, the painted world
map and the minimap, cropped to the floor's bounds (``scripts/data/floor_art.py``), and stores them as
``art/floors/<uimap>-world.png`` and ``-minimap.png`` with their own index ``art/floors/index.json``. A minimap that
is blank (the rule is in ``floor_art.py``) is not stored, and an earlier one is dropped from the index, so the replay
falls back to the world map. A floor with a tile that failed to fetch keeps what an earlier run stored.

Downloads are cached under ``KHADBOT_DATA_DIR/wago/files/<fdid>.blp`` and reused. wago.tools is asked four files at a
time, with a retry and backoff on 429, 5xx and network errors; a file that still fails is reported and the run goes
on. The store is the one ``wiring.blob_store()`` picks: the local data directory, or with ``KHADBOT_STORAGE=s3`` the
bucket. The images are never committed.

Needs Pillow, which the ``dev`` group installs, so ``uv run`` has it:

    uv run python scripts/data/upload_art.py [--dry-run]

``--dry-run`` fetches and converts but writes nothing to the store. Exits 1 when any file failed; the summary then
names the manifest files the index lacks (a failed file stored by an earlier run stays indexed), which the dashboard
draws as fallbacks until a rerun uploads them. Exits 2 when the manifest or Pillow can't be loaded.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent))  # sibling module: wago.py
import floor_art  # noqa: E402
from wago import WAGO, client  # noqa: E402

from khadbot.api.art_files import (  # noqa: E402
    ART_FILES_PREFIX,
    ART_INDEX_KEY,
    FLOOR_KINDS,
    FLOORS_INDEX_KEY,
    file_key,
    floor_key,
    floor_name,
    load_art_files,
)
from khadbot.api.floors import Floors, load_floors  # noqa: E402
from khadbot.errors import ConfigurationError, missing_group_message  # noqa: E402
from khadbot.storage import BlobStore  # noqa: E402

WORKERS = 4
ATTEMPTS = 4  # one try and three retries
BACKOFF_S = 2.0  # doubled after each retry
MAX_WAIT_S = 60.0  # cap on a Retry-After the server asks for
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


class FetchError(Exception):
    """A file wago.tools did not serve, after any retries."""


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------


def _wait(resp: httpx.Response | None, attempt: int) -> float:
    """Seconds before the next try: the server's numeric ``Retry-After`` (capped), else exponential backoff."""
    retry_after = resp.headers.get("Retry-After") if resp is not None else None
    if retry_after is not None and retry_after.strip().isdigit():
        return min(float(retry_after), MAX_WAIT_S)
    return BACKOFF_S * 2**attempt


def download(http: httpx.Client, fdid: int, *, sleep: Callable[[float], None] = time.sleep) -> bytes:
    """
    One client file's bytes from wago.tools, retrying 429, 5xx and network errors.

    Args:
        http: The wago.tools client.
        fdid: The client file ID.
        sleep: Waits between tries (tests pass a no-op).

    Returns:
        The raw file.

    Raises:
        FetchError: Another status, or every try failed.
    """
    problem = ""
    for attempt in range(ATTEMPTS):
        resp: httpx.Response | None = None
        try:
            resp = http.get(f"{WAGO}/api/casc/{fdid}")
        except httpx.TransportError as exc:  # timeouts and connection errors
            problem = f"{type(exc).__name__}: {exc}"
        else:
            if resp.status_code == 200:
                return resp.content
            problem = f"HTTP {resp.status_code}"
            if resp.status_code not in RETRY_STATUSES:
                break
        if attempt < ATTEMPTS - 1:
            sleep(_wait(resp, attempt))
    raise FetchError(problem)


def cached_file(http: httpx.Client, fdid: int, cache: Path, *, sleep: Callable[[float], None] = time.sleep) -> bytes:
    """
    The client file from ``cache/<fdid>.blp``, downloading it there first when absent.

    The download goes to a temporary file that is renamed into place, so a cut-off download is never cached.
    """
    path = cache / f"{fdid}.blp"
    if path.is_file():
        return path.read_bytes()
    data = download(http, fdid, sleep=sleep)
    cache.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".blp.tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return data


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
        failed: Files that could not be fetched or converted, with the reason.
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


def _convert(http: httpx.Client, fdid: int, cache: Path, sleep: Callable[[float], None]) -> bytes | str:
    """The file's PNG, or the reason it failed (so one bad file never stops the pool)."""
    try:
        return to_png(cached_file(http, fdid, cache, sleep=sleep))
    except FetchError as exc:
        return f"fetch failed: {exc}"
    except (OSError, ValueError) as exc:  # Pillow raises these for a file it can't read
        return f"convert failed: {type(exc).__name__}: {exc}"


def upload_art(
    file_ids: Iterable[int],
    http: httpx.Client,
    cache: Path,
    blobs: BlobStore,
    *,
    dry_run: bool = False,
    workers: int = WORKERS,
    sleep: Callable[[float], None] = time.sleep,
) -> UploadReport:
    """
    Fetch, convert and store each file, then write the index of every one now stored.

    Args:
        file_ids: The client file IDs to upload (the manifest's).
        http: The wago.tools client.
        cache: The download cache folder.
        blobs: The store to write to.
        dry_run: Fetch and convert, but write nothing to ``blobs``.
        workers: Files fetched and converted at once.
        sleep: Waits between retries.

    Returns:
        What was written, left unchanged, failed and found stale.
    """
    ids = sorted(set(file_ids))
    report = UploadReport()
    stored: dict[int, bytes] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = pool.map(lambda fdid: _convert(http, fdid, cache, sleep), ids)
        for fdid, result in zip(ids, results, strict=True):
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
                    blobs.put(file_key(fdid), result)  # store writes stay on this thread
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
# Floors
# ---------------------------------------------------------------------------


@dataclass
class FloorReport:
    """
    What the floor pass did, by ``UiMap`` ID.

    Attributes:
        written: ``<uimap>-<kind>`` names stored (or, on a dry run, that would be).
        unchanged: Names whose stored PNG already matched.
        blank: Floors whose minimap was blank (not stored, not indexed).
        failed: Floors with a tile that could not be fetched or read, with the reason.
        index: The floors index written (empty on a dry run): name -> short hash.
        index_written: Whether the index object changed.
    """

    written: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    blank: list[int] = field(default_factory=list)
    failed: dict[int, str] = field(default_factory=dict)
    index: dict[str, str] = field(default_factory=dict)
    index_written: bool = False


def _png(img: Any) -> bytes:
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def _floor_images(floor: Any, tile_for: Callable[[int], Any | None]) -> tuple[bytes, bytes | None]:
    """A floor's world map PNG and its minimap PNG (None when blank). Raises ``floor_art.MissingTile``."""
    world = floor_art.world_for(list(floor.world_map_tiles), tile_for)
    bounds = floor.bounds.model_dump()
    mini = floor_art.minimap_for([(t.row, t.col, t.fdid) for t in floor.minimap_tiles], bounds, tile_for)
    return _png(world), (None if floor_art.is_blank(mini) else _png(mini))


def upload_floors(
    floors: Floors,
    http: httpx.Client,
    cache: Path,
    blobs: BlobStore,
    *,
    dry_run: bool = False,
    sleep: Callable[[float], None] = time.sleep,
) -> FloorReport:
    """
    Stitch, store and index every registry floor's images.

    Args:
        floors: The floor registry.
        http: The wago.tools client.
        cache: The download cache folder.
        blobs: The store to write to.
        dry_run: Stitch, but write nothing to ``blobs``.
        sleep: Waits between retries.

    Returns:
        What was written, left unchanged, found blank and failed. The index is written last and lists every image now
        stored, an earlier run's included for a floor that failed this time.
    """
    report = FloorReport()
    previous = _read_index(blobs)
    index: dict[str, str] = {}
    Image = _pillow()
    for ui_map_id, floor in sorted(floors.by_id.items()):

        def tile_for(fdid: int) -> Any | None:
            try:
                data = cached_file(http, fdid, cache, sleep=sleep)
                image = Image.open(io.BytesIO(data))
                image.load()
                return image
            except (FetchError, OSError, ValueError):
                return None

        try:
            world, mini = _floor_images(floor, tile_for)
        except floor_art.MissingTile as exc:
            report.failed[ui_map_id] = f"tile {exc} could not be fetched or read"
            for kind in FLOOR_KINDS:  # keep what an earlier run stored
                name = floor_name(ui_map_id, kind)
                if name in previous:
                    index[name] = previous[name]
            continue
        if mini is None:
            report.blank.append(ui_map_id)
        for kind, png in (("world", world), ("minimap", mini)):
            if png is None:
                continue
            key, name = floor_key(ui_map_id, kind), floor_name(ui_map_id, kind)
            if blobs.get(key) == png:
                report.unchanged.append(name)
            else:
                if not dry_run:
                    blobs.put(key, png)
                report.written.append(name)
            index[name] = short_hash(png)
    if dry_run:
        return report
    report.index = index
    body = (json.dumps(index, indent=0, sort_keys=True) + "\n").encode("utf-8")
    if blobs.get(FLOORS_INDEX_KEY) != body:
        blobs.put(FLOORS_INDEX_KEY, body)
        report.index_written = True
    return report


def _read_index(blobs: BlobStore) -> dict[str, str]:
    raw = blobs.get(FLOORS_INDEX_KEY)
    if raw is None:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return (
        {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(data, dict) else {}
    )


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Upload every image in the art manifest to the blob store.")
    parser.add_argument("--manifest", type=Path, help="art manifest file (default: the shipped one)")
    parser.add_argument("--cache", type=Path, help="download cache folder (default: KHADBOT_DATA_DIR/wago/files)")
    parser.add_argument("--dry-run", action="store_true", help="fetch and convert, write nothing to the store")
    parser.add_argument("--no-floors", action="store_true", help="skip the stitched floor images")
    args = parser.parse_args(argv)
    load_dotenv()
    try:
        manifest = load_art_files(args.manifest) if args.manifest else load_art_files()
        _pillow()
    except (ConfigurationError, ImportError) as exc:
        print(exc, file=sys.stderr)
        return 2
    from khadbot import wiring
    from khadbot.config import EncounterConfig

    cache = args.cache or Path(EncounterConfig().data_dir) / "wago" / "files"
    started = time.monotonic()
    with client() as http:
        report = upload_art(manifest.file_ids(), http, cache, wiring.blob_store(), dry_run=args.dry_run)
        floor_report = None
        if not args.no_floors:
            floor_report = upload_floors(
                load_floors(),
                http,
                cache,
                wiring.blob_store(),
                dry_run=args.dry_run,
            )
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
    failed = bool(report.failed)
    if floor_report is not None:
        print(f"floors: {verb} {len(floor_report.written)}, unchanged {len(floor_report.unchanged)}")
        print(
            f"  blank minimap, not stored (world map only) {len(floor_report.blank)}: "
            f"{', '.join(map(str, floor_report.blank)) or '-'}"
        )
        for ui_map_id, reason in floor_report.failed.items():
            print(f"  failed floor {ui_map_id}: {reason}")
        failed = failed or bool(floor_report.failed)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
