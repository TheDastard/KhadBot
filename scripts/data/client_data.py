"""
scripts/data/client_data.py

Tables and files of the installed game, for the data scripts: which builds are installed, a table as CSV, and files by
their file ID. They are read from the disk by the readers inside wow.export's own code, which Node runs without a
window (``client_reader.js``). It uses the private copy of wow.export that renders the arena backgrounds
(``docs/arena-backgrounds/README.md``) and never changes it, so it also works while that copy is open.

    uv run python scripts/data/client_data.py check      read one small table and one icon from each installed build

A script puts this folder on ``sys.path`` and imports it:

    tables = export_tables(["SpellName", "SpellMisc"])            # live; product="wowxptr" for the PTR
    for row in rows(tables.raw, "SpellName"): ...
    files = export_files([136243], out)                           # live, then the PTR for files live lacks

Tables are kept in ``<data>/client/<build>/<Table>.csv`` and read once per build. ``<Table>.json`` beside each says
which build it came from and how many encrypted rows were skipped: rows Blizzard has locked with a key nobody has
published. ``refresh=True`` reads a table again, for when one has been. Files are written to the caller's folder.

Nothing is ever downloaded from Blizzard: what the disk lacks is an error that names it. The layouts of the tables
(WoWDBDefs) and the published keys (TACTKeys) come from GitHub, and are kept in ``<data>/client/published/`` for when
GitHub can't be reached.
"""

from __future__ import annotations

import argparse
import codecs
import contextlib
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE / "arena_capture"))
import wowexport_patch  # noqa: E402
from folders import data_root  # noqa: E402

READER_JS = HERE / "client_reader.js"
SETUP = "uv run python scripts/data/arena_capture/capture.py setup"
REPAIR = "Run Scan and Repair on the game in the Battle.net app, then try again."
PRODUCTS = ("wow", "wowxptr")  # live and the PTR
MIN_NODE = 24  # the version mise.toml pins
HEAP_MB = 8192  # the largest tables need about 3 GB

CHECK_TABLE = "ChrClasses"
CHECK_ICON = 136243

Row = dict[str, str]
Event = dict[str, Any]


class ClientDataError(Exception):
    """The installed game could not be read. The message says what to do about it."""


class FilesUnreadable(ClientDataError):
    """
    Files the build lists could not be read from the disk.

    Attributes:
        files: The reason for each, by file ID.
        read: Where each file that was read is, by file ID.
        absent: The files in none of the builds looked at.
        skipped_products: Products not looked at because they aren't installed; an absent file may be in one of them.
    """

    def __init__(self, files: Mapping[int, str], found: Files, advice: str) -> None:
        reasons = "\n".join(f"  {fdid}: {reason}" for fdid, reason in files.items())
        super().__init__(f"these files could not be read from the installed game:\n{reasons}\n{advice}")
        self.files = dict(files)
        self.read = found.read
        self.absent = found.absent
        self.skipped_products = found.skipped_products


@dataclass(frozen=True)
class Build:
    """An installed build: its product (``wow``, ``wowxptr``), version (``12.1.7.71586``) and build key."""

    product: str
    version: str
    key: str

    def __str__(self) -> str:
        return f"{self.product} {self.version}"


@dataclass(frozen=True)
class Tables:
    """Exported tables: the build's version, and the folder ``rows`` and ``load`` read them from."""

    build: str
    raw: Path


@dataclass(frozen=True)
class Files:
    """
    Exported files.

    Attributes:
        read: Where each file is, by file ID.
        absent: The files in none of the builds looked at.
        skipped_products: Products not looked at because they aren't installed; an absent file may be in one of them.
    """

    read: dict[int, Path] = field(default_factory=dict)
    absent: list[int] = field(default_factory=list)
    skipped_products: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Note:
    """What ``<Table>.json`` says about a cached table: its build's key, its rows and the encrypted ones skipped."""

    build_key: str
    rows: int
    encrypted_sections: int
    encrypted_rows: int


def _say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------
# Reading exported tables
# ---------------------------------------------------------------------------


def rows(raw: Path, table: str) -> Iterator[Row]:
    """The rows of an exported table one at a time, as dicts keyed by column name (for tables too big to hold)."""
    with (raw / f"{table}.csv").open(encoding="utf-8", newline="") as f:
        yield from csv.DictReader(f)


def load(raw: Path, table: str) -> list[Row]:
    """The rows of an exported table, as dicts keyed by column name."""
    return list(rows(raw, table))


# ---------------------------------------------------------------------------
# The game and its builds
# ---------------------------------------------------------------------------


def parse_builds(build_info: str) -> dict[str, Build]:
    """The builds a game folder's ``.build.info`` lists, by product; an inactive entry never replaces another."""
    lines = [line.split("|") for line in build_info.splitlines() if line.strip() and not line.startswith("#")]
    if not lines:
        return {}
    names = [name.split("!")[0] for name in lines[0]]
    found: dict[str, Build] = {}
    for line in lines[1:]:
        entry = dict(zip(names, line, strict=False))
        product = entry.get("Product", "")
        if product and (product not in found or entry.get("Active") == "1"):
            found[product] = Build(product, entry.get("Version", ""), entry.get("Build Key", ""))
    return found


def _copy() -> Path:
    return data_root() / "tools" / "wowexport-capture"


def _wowexport_settings() -> list[Path]:
    """wow.export's own settings files, which name the game folders opened in it: the copy's, then the app's."""
    app = Path(os.environ.get("LOCALAPPDATA", "")) / "wow.export" / "User Data"
    return [_copy() / "profile" / "Default" / "config.json", app / "Default" / "config.json"]


def _builds_in(game: Path) -> dict[str, Build]:
    try:
        return parse_builds((game / ".build.info").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return {}


def find_game() -> Path:
    """
    The game's folder: the first one opened in wow.export that has live or the PTR installed.

    Raises:
        ClientDataError: There is none.
    """
    looked: list[str] = []
    for settings in _wowexport_settings():
        try:
            recent = json.loads(settings.read_text(encoding="utf-8")).get("recentLocal", [])
        except (OSError, ValueError):
            continue
        for path in dict.fromkeys(str(entry["path"]) for entry in recent if entry.get("path")):
            if _builds_in(Path(path)).keys() & set(PRODUCTS):
                return Path(path)
            looked.append(path)
    where = f" (looked in {', '.join(dict.fromkeys(looked))})" if looked else ""
    raise ClientDataError(
        f"World of Warcraft was not found{where}. Install it, open it once in wow.export itself so its folder is "
        f"known, then try again."
    )


def installed_builds() -> dict[str, Build]:
    """
    The installed builds by product: ``wow`` is live, ``wowxptr`` the PTR.

    Raises:
        ClientDataError: The game was not found.
    """
    return _builds_in(find_game())


def _listed(builds: Mapping[str, Build]) -> str:
    return ", ".join(str(b) for b in builds.values()) or "nothing"


# ---------------------------------------------------------------------------
# wow.export's readers and Node
# ---------------------------------------------------------------------------

CUT = re.compile(r"^// src/app\.js\r?$", re.MULTILINE)  # the app's own start-up code; the readers are all above it
READERS = {
    "core": "require_core",
    "tact_keys": "require_tact_keys",
    "CASCLocal": "require_casc_source_local",
    "WDCReader": "require_WDCReader",
    "DBDParser": "require_DBDParser",
    "BufferWrapper": "require_buffer",
    "BLTE": "require_blte_reader",
}


def readers_source(app: str) -> str:
    """
    The part of wow.export's ``app.js`` that holds its readers, exporting the ones ``client_reader.js`` uses.

    Raises:
        ClientDataError: The start-up code or a reader isn't there exactly once.
    """
    cuts = [m.start() for m in CUT.finditer(app)]
    found = {name: len(re.findall(rf"^var {name} = ", app, re.MULTILINE)) for name in READERS.values()}
    wrong = [f"{name} {n} times" for name, n in found.items() if n != 1]
    if len(cuts) != 1:
        wrong.insert(0, f"its start-up code {len(cuts)} times")
    if wrong:
        raise ClientDataError(
            f"wow.export's code is not what this reader was written for: found {', '.join(wrong)}, expected each "
            f"once. Make the copy again from wow.export {wowexport_patch.VERSION}: delete {_copy()}, then run {SETUP}"
        )
    exports = ", ".join(f"{key}: {name}()" for key, name in READERS.items())
    return f"{app[: cuts[0]]}\nmodule.exports = {{ {exports} }};\n"


def copied_readers() -> str:
    """
    The readers from the private copy of wow.export, from the unpatched file when there is one.

    Raises:
        ClientDataError: There is no copy, or it is another version.
    """
    copy = _copy()
    app = copy / "src" / "app.js"
    original = app.with_name("app.js.orig")
    try:
        version = wowexport_patch.version(copy)
        source = (original if original.exists() else app).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ClientDataError(f"there is no copy of wow.export in {copy}. Make it: {SETUP}") from None
    if version != wowexport_patch.VERSION:
        raise ClientDataError(
            f"the copy of wow.export in {copy} is version {version}; this reader was written for "
            f"{wowexport_patch.VERSION}. Install that version, delete the copy, then run {SETUP}"
        )
    return readers_source(source)


def _output(*command: str) -> str:
    """A command's output, run in the repository, where mise knows which Node to use; empty when it fails."""
    program = shutil.which(command[0])
    if program is None:
        return ""
    done = subprocess.run([program, *command[1:]], cwd=REPO, capture_output=True, encoding="utf-8", errors="replace")
    return done.stdout.strip() if done.returncode == 0 else ""


def find_node() -> str:
    """
    The Node program itself, not mise's stand-in for it, which only works inside some folders.

    Raises:
        ClientDataError: Node is missing or too old.
    """
    ask = ("-p", "process.execPath + '\\n' + process.versions.node")
    found = _output("node", *ask)
    if not found and (path := _output("mise", "which", "node")):
        found = _output(path, *ask)
    if not found:
        raise ClientDataError("Node was not found. Run `mise install` in the repository, then try again.")
    path, version = found.splitlines()[-2:]
    if int(version.split(".")[0]) < MIN_NODE:
        raise ClientDataError(f"Node {version} is too old; {MIN_NODE} is needed. Run `mise install` in the repository.")
    return path


# ---------------------------------------------------------------------------
# Published layouts and keys
# ---------------------------------------------------------------------------

_GITHUB = "https://raw.githubusercontent.com/wowdev"
_MIRROR = "https://www.kruithne.net/wow.export/data"


def _valid_keys(text: str) -> bool:
    return re.search(r"^[0-9A-Fa-f]{16}\s+[0-9A-Fa-f]{32}(\s|$)", text, re.MULTILINE) is not None


def _valid_table_list(text: str) -> bool:
    try:
        return bool(_table_files(text))
    except (ValueError, TypeError, AttributeError):
        return False


def _valid_layout(text: str) -> bool:
    return text.startswith("COLUMNS")


def _table_files(text: str) -> dict[str, int]:
    """Table name -> its file ID, from WoWDBDefs' list."""
    entries = json.loads(text)
    return {e["tableName"]: int(e["db2FileDataID"]) for e in entries if e.get("tableName") and e.get("db2FileDataID")}


def _http() -> httpx.Client:
    return httpx.Client(timeout=30, follow_redirects=True)


class Published:
    """
    The community's published files, downloaded each time and kept for when they can't be.

    A host that can't be reached isn't asked again.
    """

    def __init__(self, http: httpx.Client, folder: Path) -> None:
        self.http = http
        self.folder = folder
        self.unreachable: set[str] = set()
        self.saved: list[str] = []  # the names a saved copy stood in for

    def _download(self, url: str, valid: Callable[[str], bool]) -> bytes | None:
        host = httpx.URL(url).host
        if host in self.unreachable:
            return None
        try:
            resp = self.http.get(url)
        except httpx.DecodingError:  # a garbled answer says nothing about the host's other files
            return None
        except httpx.RequestError:  # no connection, or a sign-in page's endless redirects
            self.unreachable.add(host)
            return None
        data = resp.content.removeprefix(codecs.BOM_UTF8)  # wow.export's parser takes the mark for part of the text
        return data if resp.status_code == 200 and valid(data.decode("utf-8", errors="replace")) else None

    def _get(self, name: str, urls: Sequence[str], valid: Callable[[str], bool]) -> Path:
        path = self.folder / name
        for url in urls:
            data = self._download(url, valid)
            if data is not None:
                self.folder.mkdir(parents=True, exist_ok=True)
                tmp = _temporary(path)
                try:
                    tmp.write_bytes(data)
                    tmp.replace(path)
                except PermissionError:
                    if not path.exists():
                        raise  # otherwise another run has it open, and downloaded it just now
                finally:
                    tmp.unlink(missing_ok=True)
                return path
        if path.exists():
            _say(f"{name} could not be downloaded; using the copy saved earlier")
            self.saved.append(name)
            return path
        raise ClientDataError(
            f"{name} could not be downloaded from {' or '.join(urls)}, and no earlier copy is saved. Check the "
            f"internet connection, then try again."
        )

    def keys(self) -> Path:
        return self._get("WoW.txt", [f"{_GITHUB}/TACTKeys/master/WoW.txt", f"{_MIRROR}/tact/wow"], _valid_keys)

    def table_files(self) -> dict[str, int]:
        urls = [f"{_GITHUB}/WoWDBDefs/refs/heads/master/manifest.json", f"{_MIRROR}/dbd"]
        return _table_files(self._get("manifest.json", urls, _valid_table_list).read_text(encoding="utf-8"))

    def layout(self, table: str) -> Path:
        urls = [
            f"{_GITHUB}/WoWDBDefs/refs/heads/master/definitions/{table}.dbd",
            f"{_MIRROR}/dbd/?def={table}",
        ]
        return self._get(f"{table}.dbd", urls, _valid_layout)


# ---------------------------------------------------------------------------
# Running the reader
# ---------------------------------------------------------------------------


def _temporary(path: Path) -> Path:
    """A name beside ``path`` no other run uses."""
    return path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")


def run_node(node: str, job: Path) -> Generator[Event]:
    """
    Run ``client_reader.js`` on a job and give its results as they come. Leaving early stops it.

    Raises:
        ClientDataError: It ended without finishing the job.
    """
    command = [node, f"--max-old-space-size={HEAP_MB}", str(READER_JS), str(job)]
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(
            command, cwd=REPO, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors, encoding="utf-8"
        )
        assert process.stdout is not None
        last = ""
        try:
            for line in process.stdout:
                event: Event = json.loads(line)
                last = event["event"]
                yield event
            code = process.wait()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stdout.close()
        if last not in ("done", "error"):
            errors.seek(0)
            tail = "\n".join(errors.read().decode("utf-8", errors="replace").strip().splitlines()[-15:])
            raise ClientDataError(f"the reader stopped early (exit code {code}):\n{tail}")


def _table_problem(event: Event, build: Build, published: Published) -> str:
    """What to tell someone about the reader's ``error`` result."""
    table, detail = event["table"], event["detail"]
    if table is None:
        return f"{build} could not be opened: {detail}. {REPAIR}"
    if event["code"] == "absent":
        return f"{table} is not in {build}. The game may have dropped or renamed it since the script was written."
    if event["code"] == "no_layout":
        saved = " Only a saved copy of its layouts could be used; try again online." * (
            f"{table}.dbd" in published.saved
        )
        return (
            f"{table} has no published layout for {build} (layout {detail}).{saved} Try again once "
            f"https://github.com/wowdev/WoWDBDefs describes this build."
        )
    if event["code"] == "not_local":
        return f"{table} is in {build} but not on this disk ({detail}). {REPAIR}"
    return f"{table} could not be read from {build}: {detail}"


def _read(build: Build, tables: Mapping[str, Path], files: Mapping[int, Path]) -> Generator[Event]:
    """
    Read tables (name -> CSV to write) and files (ID -> file to write) from an installed build.

    Gives the reader's ``table`` and ``file`` results, each once what it names is written and the build is still the
    installed one. Leaving early stops the reader.

    Raises:
        ClientDataError: Something the read needs is missing, a table can't be read, or the game was updated meanwhile.
    """
    game = find_game()
    source = copied_readers()
    node = find_node()
    updated = ClientDataError(f"the game was updated while {build} was being read. Let it finish, then try again.")
    with (
        tempfile.TemporaryDirectory(prefix="khadbot-client-", ignore_cleanup_errors=True) as folder,
        _http() as http,
    ):
        published = Published(http, data_root() / "client" / "published")
        keys = published.keys()
        ids = published.table_files() if tables else {}
        if unknown := [t for t in tables if t not in ids]:
            raise ClientDataError(f"the game has no table called {', '.join(unknown)}. Check the spelling.")
        work = Path(folder)
        (work / "casc").mkdir()
        readers = work / "readers.js"
        readers.write_text(source, encoding="utf-8", newline="\n")
        job = work / "job.json"
        job.write_text(
            json.dumps(
                {
                    "readers": str(readers),
                    "work": str(work),
                    "game": str(game),
                    "product": build.product,
                    "version": build.version,
                    "keys": str(keys),
                    "tables": [
                        {"name": t, "fdid": ids[t], "layout": str(published.layout(t)), "out": str(out)}
                        for t, out in tables.items()
                    ],
                    "files": [{"fdid": fdid, "out": str(out.absolute())} for fdid, out in files.items()],
                }
            ),
            encoding="utf-8",
        )
        with contextlib.closing(run_node(node, job)) as events:
            for event in events:
                kind = event["event"]
                if kind == "network":
                    raise ClientDataError(f"wow.export's code tried to connect ({event['target']}), so it was stopped.")
                if _builds_in(game).get(build.product) != build:
                    raise updated
                if kind == "opened" and (event["version"], event["key"]) != (build.version, build.key):
                    raise updated
                if kind == "error":
                    raise ClientDataError(_table_problem(event, build, published))
                if kind in ("table", "file"):
                    yield event


# ---------------------------------------------------------------------------
# Exporting tables
# ---------------------------------------------------------------------------


def _note(raw: Path, table: str) -> Note | None:
    try:
        return Note(**json.loads((raw / f"{table}.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return None


def _cached(raw: Path, table: str, build: Build | None) -> bool:
    """Whether a table is cached, and from this very build when it is installed."""
    if not (raw / f"{table}.csv").exists():
        return False
    note = _note(raw, table)
    return build is None or (note is not None and note.build_key == build.key)


def _in_use(path: Path) -> str:
    return f"{path} could not be replaced: another program has it open. Close it, then try again."


def _describe(table: str, version: str, note: Note | None, how: str) -> str:
    text = f"{table} for {version}: {how}"
    if note is None:
        return text
    text += f", {note.rows} rows"
    if note.encrypted_sections:
        text += f"; skipped at least {note.encrypted_rows} encrypted rows in {note.encrypted_sections} sections"
    return text


def _keep(raw: Path, table: str, tmp: Path, note: Note) -> None:
    """
    Move a table just read into the cache. The CSV goes first: cut short, its old note makes it read again.

    Raises:
        ClientDataError: Windows refused, because another program has the cached table open.
    """
    path = raw / f"{table}.json"
    beside = _temporary(path)
    try:
        beside.write_text(json.dumps(asdict(note)) + "\n", encoding="utf-8")
        tmp.replace(raw / f"{table}.csv")
        beside.replace(path)
    except PermissionError as exc:
        if _note(raw, table) != note:  # the same note: another run has read the same table meanwhile
            raise ClientDataError(_in_use(raw / f"{table}.csv")) from exc
    finally:
        beside.unlink(missing_ok=True)


def _read_tables(build: Build, raw: Path, names: Iterable[str]) -> None:
    raw.mkdir(parents=True, exist_ok=True)
    writing = {t: _temporary(raw / f"{t}.csv") for t in names}
    try:
        with contextlib.closing(_read(build, writing, {})) as events:
            for event in events:
                table = event["name"]
                note = Note(build.key, event["rows"], event["encrypted_sections"], event["encrypted_rows"])
                _keep(raw, table, writing[table], note)
                _say(_describe(table, build.version, note, "read from the game"))
    finally:
        for tmp in writing.values():
            tmp.unlink(missing_ok=True)


def export_tables(
    names: Iterable[str], *, product: str = "wow", build: str | None = None, refresh: bool = False
) -> Tables:
    """
    Tables of one build as CSV files, read from the installed game unless they are cached.

    An array column ``Name`` becomes ``Name_0``, ``Name_1`` and so on. Rows encrypted with an unpublished key are left
    out and counted in what it prints.

    Args:
        names: The tables, such as ``SpellName``.
        product: The product to read when no build is given: ``wow`` (live) or ``wowxptr`` (the PTR).
        build: A version number instead: an installed build, or one whose tables are all cached.
        refresh: Read the tables again even when they are cached.

    Returns:
        The build's version and the folder the tables are in.

    Raises:
        ClientDataError: The build isn't available, or a table can't be read. Tables read before it stay cached.
    """
    names = list(dict.fromkeys(names))
    try:
        installed = installed_builds()
    except ClientDataError:
        if build is None:
            raise
        installed = {}
    if build is None:
        target = installed.get(product)
        if target is None:
            raise ClientDataError(
                f"{product} is not installed (installed: {_listed(installed)}). Install it, then try again."
            )
    else:
        asked_first = sorted(installed.values(), key=lambda b: b.product != product)
        target = next((b for b in asked_first if b.version == build), None)
    version = target.version if target else str(build)
    raw = data_root() / "client" / version
    wanted = [t for t in names if refresh or not _cached(raw, t, target)]
    if wanted and target is None:
        raise ClientDataError(
            f"{version} is not installed, so {', '.join(wanted)} can't be read from it"
            f"{' again' if refresh else ' and no earlier copy is saved'}. Use an installed build: {_listed(installed)}."
        )
    for table in names:
        if table not in wanted:
            _say(_describe(table, version, _note(raw, table), "already exported"))
    if wanted and target is not None:
        _read_tables(target, raw, wanted)
    return Tables(version, raw)


# ---------------------------------------------------------------------------
# Exporting files
# ---------------------------------------------------------------------------

_FILE_PROBLEMS = {"not_local": "not on this disk", "encrypted": "encrypted with an unpublished key"}
_WAIT_FOR_KEYS = "The encrypted ones can be read once their keys are published."


def _read_files(
    build: Build, out: Path, fdids: Iterable[int]
) -> tuple[dict[int, Path], list[int], dict[int, tuple[str, str]]]:
    """Read files from one build: where each is, those the build doesn't have, and each failure's status and reason."""
    writing = {fdid: _temporary(out / f"{fdid}.blp") for fdid in fdids}
    read: dict[int, Path] = {}
    absent: list[int] = []
    failed: dict[int, tuple[str, str]] = {}
    try:
        with contextlib.closing(_read(build, {}, writing)) as events:
            for event in events:
                fdid, status = event["fdid"], event["status"]
                if status == "ok":
                    read[fdid] = out / f"{fdid}.blp"
                elif status == "absent":
                    absent.append(fdid)
                else:
                    reason = f"{_FILE_PROBLEMS.get(status, 'damaged')} in {build} ({event['detail']})"
                    failed[fdid] = (status, reason)
        for fdid, path in read.items():
            try:
                writing[fdid].replace(path)
            except PermissionError as exc:
                raise ClientDataError(_in_use(path)) from exc
    finally:
        for tmp in writing.values():
            tmp.unlink(missing_ok=True)
    _say(f"files from {build}: {len(read)} read, {len(absent)} not in this build, {len(failed)} unreadable")
    return read, absent, failed


def export_files(fdids: Iterable[int], out: Path, *, products: Sequence[str] = PRODUCTS) -> Files:
    """
    Game files by file ID, written to ``out/<fdid>.blp``.

    Each product is asked only for the files the ones before it don't have. One that isn't installed is skipped and
    named in the result, because a file said to be absent may be in it.

    Raises:
        FilesUnreadable: A build has files that aren't on the disk, are encrypted or are damaged. Every other file was
            still read, and the error carries the same results.
        ClientDataError: No product is installed, or something the read needs is missing.
    """
    left = list(dict.fromkeys(fdids))
    installed = installed_builds()
    skipped = [p for p in products if p not in installed]
    if len(skipped) == len(products):
        raise ClientDataError(f"none of {', '.join(products)} is installed (installed: {_listed(installed)}).")
    for product in skipped:
        _say(f"{product} is not installed, so files only it has will be missing")
    out.mkdir(parents=True, exist_ok=True)
    read: dict[int, Path] = {}
    failed: dict[int, tuple[str, str]] = {}
    for product in products:
        if product in installed and left:
            found, left, unreadable = _read_files(installed[product], out, left)
            read |= found
            failed |= unreadable
    result = Files(read, left, skipped)
    if failed:
        encrypted = {status == "encrypted" for status, _ in failed.values()}
        advice = " ".join(text for kind, text in ((True, _WAIT_FOR_KEYS), (False, REPAIR)) if kind in encrypted)
        raise FilesUnreadable({fdid: reason for fdid, (_, reason) in failed.items()}, result, advice)
    return result


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def check() -> None:
    """
    Read one small table and one icon from live and the PTR, without the cache, and print what came back.

    Raises:
        ClientDataError: Neither is installed, or a read failed.
    """
    installed = installed_builds()
    if not installed.keys() & set(PRODUCTS):
        raise ClientDataError(f"neither {' nor '.join(PRODUCTS)} is installed (installed: {_listed(installed)}).")
    for product in PRODUCTS:
        build = installed.get(product)
        if build is None:
            print(f"{product}: not installed")
            continue
        with tempfile.TemporaryDirectory(prefix="khadbot-check-") as folder:
            table, icon = Path(folder) / f"{CHECK_TABLE}.csv", Path(folder) / f"{CHECK_ICON}.blp"
            with contextlib.closing(_read(build, {CHECK_TABLE: table}, {CHECK_ICON: icon})) as events:
                for event in events:
                    if event["event"] == "file" and event["status"] != "ok":
                        raise ClientDataError(f"icon {CHECK_ICON} could not be read from {build}: {event['detail']}")
            classes = load(Path(folder), CHECK_TABLE)
            data = icon.read_bytes()
        if not classes or not data.startswith(b"BLP2"):
            raise ClientDataError(f"{build} gave {len(classes)} {CHECK_TABLE} rows and an icon that isn't a BLP.")
        print(
            f"{build}: {CHECK_TABLE} {len(classes)} rows, icon {CHECK_ICON} {len(data)} bytes, no connection attempted"
        )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="read one small table and one icon from each installed build")
    p.parse_args(argv)
    load_dotenv()
    try:
        check()
    except ClientDataError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


__all__ = [
    "Build",
    "ClientDataError",
    "Files",
    "FilesUnreadable",
    "Row",
    "Tables",
    "export_files",
    "export_tables",
    "installed_builds",
    "load",
    "rows",
]


if __name__ == "__main__":
    sys.exit(main())
