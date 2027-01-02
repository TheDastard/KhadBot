"""
tests/unit/scripts/data/test_client_reader.py

The reader of the installed game, ``scripts/data/client_data.py``, against a made-up install: finding builds, the copy
of wow.export and Node, the published layouts and keys, the table cache, live then the PTR for files, and every error
someone has to act on. The Node side is replaced by a stand-in that answers the job it is given. No game, wow.export
or network.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from helpers.scripts import load_script

client_data = load_script("data", "client_data")

LIVE, PTR = "12.1.7.1", "12.2.0.2"
APP = "".join(f"var {name} = 1;\n" for name in client_data.READERS.values()) + "// src/app.js\nstart();\n"
KEYS = f"{'A' * 16} {'B' * 32} a note\n"
TABLE_IDS = {"SpellName": 1990283, "Map": 1349477, "ChrClasses": 1361031}
TABLE_LIST = json.dumps([{"tableName": t, "db2FileDataID": i} for t, i in TABLE_IDS.items()] + [{"tableName": "Old"}])


def build_info(**builds: tuple[str, str]) -> str:
    """A ``.build.info`` listing product=(version, key)."""
    lines = ["Branch!STRING:0|Active!DEC:1|Build Key!HEX:16|Version!STRING:0|Product!STRING:0"]
    lines += [f"us|1|{key}|{version}|{product}" for product, (version, key) in builds.items()]
    return "\n".join(lines) + "\n"


class FakeGame:
    """The install, and the Node side reading it: ``tables`` and ``files`` say what each product has."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.tables: dict[str, dict[str, str]] = {"wow": {}, "wowxptr": {}}
        self.files: dict[str, dict[int, bytes | str]] = {"wow": {}, "wowxptr": {}}  # bytes, or why not
        self.encrypted = (0, 0)
        self.jobs: list[dict[str, Any]] = []
        self.before_event: Callable[[dict[str, Any]], None] = lambda event: None
        self.stopped = 0
        self.install(wow=(LIVE, "k1"), wowxptr=(PTR, "k2"))

    def install(self, **builds: tuple[str, str]) -> None:
        self.folder.mkdir(exist_ok=True)
        (self.folder / ".build.info").write_text(build_info(**builds), encoding="utf-8")

    def run(self, node: str, job_file: Path) -> Iterator[dict[str, Any]]:
        job = json.loads(job_file.read_text(encoding="utf-8"))
        self.jobs.append({**job, "folder": job_file.parent})
        try:
            for event in self._events(job):
                self.before_event(event)
                yield event
        finally:
            self.stopped += 1

    def _events(self, job: dict[str, Any]) -> Iterator[dict[str, Any]]:
        product = job["product"]
        build = client_data.parse_builds((self.folder / ".build.info").read_text(encoding="utf-8"))[product]
        yield {"event": "opened", "version": build.version, "key": build.key}
        for table in job["tables"]:
            text = self.tables[product].get(table["name"])
            if text is None or not text.startswith("ID"):
                yield {"event": "error", "code": text or "absent", "table": table["name"], "detail": "why"}
                return
            Path(table["out"]).write_text(text, encoding="utf-8", newline="")
            sections, skipped = self.encrypted
            yield {
                "event": "table",
                "name": table["name"],
                "rows": text.count("\n") - 1,
                "encrypted_sections": sections,
                "encrypted_rows": skipped,
            }
        for file in job["files"]:
            data = self.files[product].get(file["fdid"], "absent")
            if isinstance(data, bytes):
                Path(file["out"]).write_bytes(data)
            status = "ok" if isinstance(data, bytes) else data
            yield {"event": "file", "fdid": file["fdid"], "status": status, "detail": "why"}
        yield {"event": "done"}


class FakeWeb:
    """GitHub and the mirror: ``down`` and ``broken`` hosts answer no one, ``answers`` replaces a file's text."""

    def __init__(self) -> None:
        self.down: set[str] = set()
        self.broken: dict[str, httpx.Response] = {}  # the answer a host gives to everything
        self.answers: dict[str, str] = {}
        self.asked: list[str] = []

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self._answer), follow_redirects=True)

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(f"{request.url.host}{request.url.path}")
        if request.url.host in self.down:
            raise httpx.ConnectError("unreachable")
        if request.url.host in self.broken:
            return self.broken[request.url.host]
        name = request.url.path.rsplit("/", 1)[-1]
        text = {"WoW.txt": KEYS, "wow": KEYS, "manifest.json": TABLE_LIST}.get(name, "COLUMNS\nint ID\n")
        return httpx.Response(200, text=self.answers.get(name, text))


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A data folder holding a copy of wow.export that knows the game's folder."""
    monkeypatch.setenv("KHADBOT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    copy = tmp_path / "data" / "tools" / "wowexport-capture"
    (copy / "src").mkdir(parents=True)
    (copy / "src" / "app.js").write_text(APP, encoding="utf-8")
    (copy / "package.json").write_text('{"version": "0.2.21"}', encoding="utf-8")
    (copy / "profile" / "Default").mkdir(parents=True)
    settings = {"recentLocal": [{"path": str(tmp_path / "gone")}, {"path": str(tmp_path / "game"), "product": "wow"}]}
    (copy / "profile" / "Default" / "config.json").write_text(json.dumps(settings), encoding="utf-8")
    return tmp_path / "data"


@pytest.fixture
def game(data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeGame:
    fake = FakeGame(tmp_path / "game")
    monkeypatch.setattr(client_data, "run_node", fake.run)
    monkeypatch.setattr(client_data, "find_node", lambda: "node")
    return fake


@pytest.fixture(autouse=True)
def web(monkeypatch: pytest.MonkeyPatch) -> FakeWeb:
    fake = FakeWeb()
    monkeypatch.setattr(client_data, "_http", fake.client)
    return fake


# ---------------------------------------------------------------------------
# The game, the copy of wow.export and Node
# ---------------------------------------------------------------------------


def test_builds_are_listed_by_product(game: FakeGame) -> None:
    builds = client_data.installed_builds()
    assert {p: (b.version, b.key) for p, b in builds.items()} == {"wow": (LIVE, "k1"), "wowxptr": (PTR, "k2")}


def test_an_inactive_entry_never_hides_the_active_one() -> None:
    text = build_info(wow=(LIVE, "k1")) + "eu|0|old|11.0.0.1|wow\n"
    assert client_data.parse_builds(text)["wow"].version == LIVE
    assert client_data.parse_builds("") == {}


def test_a_missing_game_says_where_it_looked(data: Path, tmp_path: Path) -> None:
    with pytest.raises(client_data.ClientDataError, match="not found") as failed:
        client_data.installed_builds()
    assert str(tmp_path / "gone") in str(failed.value) and "wow.export" in str(failed.value)


def test_the_installed_app_names_the_game_when_the_copy_does_not(data: Path, tmp_path: Path) -> None:
    FakeGame(tmp_path / "game")
    settings = data / "tools" / "wowexport-capture" / "profile" / "Default" / "config.json"
    installed = tmp_path / "local" / "wow.export" / "User Data" / "Default" / "config.json"
    installed.parent.mkdir(parents=True)
    settings.replace(installed)
    assert client_data.find_game() == tmp_path / "game"


def test_the_readers_are_everything_above_the_start_up_code() -> None:
    for app in (APP, APP.replace("\n", "\r\n")):
        source = client_data.readers_source(app)
        assert "start();" not in source and "src/app.js" not in source
        assert "core: require_core()" in source.splitlines()[-1]


@pytest.mark.parametrize(
    ("app", "found"),
    [
        (APP.replace("// src/app.js", "// elsewhere"), "start-up code 0 times"),
        (APP + "// src/app.js\n", "start-up code 2 times"),
        (APP.replace("var require_WDCReader", "var other"), "require_WDCReader 0 times"),
    ],
)
def test_changed_code_in_wow_export_stops(data: Path, app: str, found: str) -> None:
    with pytest.raises(client_data.ClientDataError, match=found):
        client_data.readers_source(app)


def test_the_unpatched_file_is_read_when_there_is_one(data: Path) -> None:
    original = data / "tools" / "wowexport-capture" / "src" / "app.js.orig"
    original.write_text("// unpatched\n" + APP, encoding="utf-8")
    assert client_data.copied_readers().startswith("// unpatched")


def test_another_version_of_wow_export_stops(data: Path) -> None:
    (data / "tools" / "wowexport-capture" / "package.json").write_text('{"version": "0.3.0"}', encoding="utf-8")
    with pytest.raises(client_data.ClientDataError, match=r"0\.3\.0.*0\.2\.21"):
        client_data.copied_readers()


def test_a_missing_copy_names_the_setup_command(game: FakeGame, data: Path) -> None:
    (data / "tools" / "wowexport-capture" / "src" / "app.js").unlink()
    with pytest.raises(client_data.ClientDataError, match=r"capture\.py setup"):
        client_data.export_tables(["Map"])


@pytest.mark.parametrize(
    ("outputs", "result"),
    [
        ({"node": "/real/node\n24.1.0"}, "/real/node"),
        ({"mise": "/mise/node", "/mise/node": "/mise/node\n25.0.0"}, "/mise/node"),
        ({"node": "/real/node\n20.1.0"}, "20.1.0 is too old"),
        ({}, "Node was not found"),
    ],
)
def test_node_is_found_or_the_reason_given(
    monkeypatch: pytest.MonkeyPatch, outputs: dict[str, str], result: str
) -> None:
    monkeypatch.setattr(client_data, "_output", lambda program, *args: outputs.get(program, ""))
    if result.startswith("/"):
        assert client_data.find_node() == result
    else:
        with pytest.raises(client_data.ClientDataError, match=result):
            client_data.find_node()


def test_a_reader_that_dies_is_reported_with_its_output(tmp_path: Path) -> None:
    # Python refuses Node's options, so it ends at once with a message and no results
    with pytest.raises(client_data.ClientDataError, match="(?s)stopped early.*option"):
        list(client_data.run_node(sys.executable, tmp_path / "job.json"))


# ---------------------------------------------------------------------------
# Published layouts and keys
# ---------------------------------------------------------------------------


def test_published_files_come_from_github_and_are_kept(web: FakeWeb, tmp_path: Path) -> None:
    published = client_data.Published(web.client(), tmp_path)
    assert published.table_files() == TABLE_IDS
    assert published.layout("Map") == tmp_path / "Map.dbd"
    published.keys()
    assert {a.split("/")[0] for a in web.asked} == {"raw.githubusercontent.com"}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Map.dbd", "WoW.txt", "manifest.json"]


def test_a_byte_order_mark_is_not_saved(web: FakeWeb, tmp_path: Path) -> None:
    web.answers = {
        "Map.dbd": "\ufeffCOLUMNS\nint ID\n",
        "manifest.json": "\ufeff" + TABLE_LIST,
        "WoW.txt": "\ufeff" + KEYS,
    }
    published = client_data.Published(web.client(), tmp_path)
    assert published.layout("Map").read_bytes().startswith(b"COLUMNS")
    assert published.keys().read_text(encoding="utf-8") == KEYS
    assert published.table_files() == TABLE_IDS


def test_the_mirror_stands_in_and_a_dead_host_is_asked_once(web: FakeWeb, tmp_path: Path) -> None:
    web.down = {"raw.githubusercontent.com"}
    published = client_data.Published(web.client(), tmp_path)
    assert published.keys().read_text(encoding="utf-8") == KEYS
    published.layout("Map")
    assert [a.split("/")[0] for a in web.asked].count("raw.githubusercontent.com") == 1


def test_a_bad_download_never_replaces_the_saved_copy(
    web: FakeWeb, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    client_data.Published(web.client(), tmp_path).keys()
    web.answers = {"WoW.txt": "<html>busy</html>", "wow": ""}
    published = client_data.Published(web.client(), tmp_path)
    assert published.keys().read_text(encoding="utf-8") == KEYS
    assert published.saved == ["WoW.txt"] and "saved earlier" in capsys.readouterr().err


HOSTS = ("raw.githubusercontent.com", "www.kruithne.net")


def sign_in_page(host: str) -> httpx.Response:
    """A network's sign-in page sends every address back to itself."""
    return httpx.Response(302, headers={"Location": f"https://{host}/signin"})


def test_endless_redirects_fall_back_to_the_saved_copy(web: FakeWeb, tmp_path: Path) -> None:
    client_data.Published(web.client(), tmp_path).keys()
    client_data.Published(web.client(), tmp_path).layout("Map")
    web.broken = {host: sign_in_page(host) for host in HOSTS}
    published = client_data.Published(web.client(), tmp_path)
    assert published.keys().read_text(encoding="utf-8") == KEYS
    asked = len(web.asked)
    published.layout("Map")
    assert published.saved == ["WoW.txt", "Map.dbd"]
    assert len(web.asked) == asked  # neither host was tried again


def test_a_garbled_answer_falls_back_but_the_host_is_asked_again(web: FakeWeb, tmp_path: Path) -> None:
    def garbled(request: httpx.Request) -> httpx.Response:
        web.asked.append(request.url.host)
        return httpx.Response(200, headers={"Content-Encoding": "gzip"}, stream=httpx.ByteStream(b"not gzip"))

    client_data.Published(web.client(), tmp_path).keys()
    web.asked.clear()
    with httpx.Client(transport=httpx.MockTransport(garbled)) as http:
        published = client_data.Published(http, tmp_path)
        for _ in range(2):
            assert published.keys().read_text(encoding="utf-8") == KEYS
    assert web.asked == [*HOSTS, *HOSTS]


@pytest.mark.parametrize("name", ["WoW.txt", "manifest.json", "Map.dbd"])
def test_nothing_published_and_nothing_saved_stops(web: FakeWeb, tmp_path: Path, name: str) -> None:
    web.down = {"raw.githubusercontent.com", "www.kruithne.net"}
    published = client_data.Published(web.client(), tmp_path)
    get = {
        "WoW.txt": published.keys,
        "manifest.json": published.table_files,
        "Map.dbd": lambda: published.layout("Map"),
    }
    with pytest.raises(client_data.ClientDataError, match=f"{name} could not be downloaded"):
        get[name]()


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------


def test_a_table_is_read_once_per_build(game: FakeGame, data: Path) -> None:
    game.tables["wow"] = {"Map": 'ID,Name_lang,Flags_0\n1,"Two\r\nlines, ""quoted""",-1\n'}
    tables = client_data.export_tables(["Map", "Map"])
    assert tables == client_data.Tables(LIVE, data / "client" / LIVE)
    assert client_data.load(tables.raw, "Map") == [{"ID": "1", "Name_lang": 'Two\r\nlines, "quoted"', "Flags_0": "-1"}]
    assert client_data.export_tables(["Map"]) == tables
    assert len(game.jobs) == 1
    assert sorted(p.name for p in tables.raw.iterdir()) == ["Map.csv", "Map.json"]


def test_the_job_names_the_build_and_each_tables_file_and_layout(game: FakeGame, data: Path) -> None:
    game.tables["wowxptr"] = {"Map": "ID\n1\n"}
    client_data.export_tables(["Map"], product="wowxptr")
    job = game.jobs[0]
    assert (job["product"], job["version"], job["files"]) == ("wowxptr", PTR, [])
    assert job["tables"][0]["fdid"] == TABLE_IDS["Map"]
    assert Path(job["tables"][0]["layout"]) == data / "client" / "published" / "Map.dbd"
    assert not job["folder"].exists()


def test_skipped_encrypted_rows_are_said_again_from_the_cache(
    game: FakeGame, capsys: pytest.CaptureFixture[str]
) -> None:
    game.tables["wow"] = {"Map": "ID\n1\n"}
    game.encrypted = (2, 30)
    for _ in range(2):
        client_data.export_tables(["Map"])
        assert "1 rows; skipped at least 30 encrypted rows in 2 sections" in capsys.readouterr().err
    game.encrypted = (0, 0)  # the key was published
    client_data.export_tables(["Map"], refresh=True)
    assert "encrypted" not in capsys.readouterr().err
    assert len(game.jobs) == 2


def test_another_build_key_for_the_same_version_reads_again(game: FakeGame) -> None:
    game.tables["wow"] = {"Map": "ID\n1\n"}
    raw = client_data.export_tables(["Map"]).raw
    game.install(wow=(LIVE, "k9"))
    game.tables["wow"] = {"Map": "ID\n2\n"}
    client_data.export_tables(["Map"])
    assert client_data.load(raw, "Map") == [{"ID": "2"}]


def test_a_table_without_its_note_is_read_again(game: FakeGame) -> None:
    game.tables["wow"] = {"Map": "ID\n1\n"}
    raw = client_data.export_tables(["Map"]).raw
    (raw / "Map.json").write_text("{", encoding="utf-8")
    client_data.export_tables(["Map"])
    assert len(game.jobs) == 2


def test_a_build_no_longer_installed_is_used_from_the_cache(game: FakeGame, data: Path) -> None:
    game.tables["wow"] = {"Map": "ID\n1\n"}
    client_data.export_tables(["Map"])
    game.install(wow=("12.1.7.9", "k3"))
    assert client_data.export_tables(["Map"], build=LIVE).build == LIVE
    with pytest.raises(client_data.ClientDataError, match=r"(?s)SpellName can't be read.*wow 12\.1\.7\.9"):
        client_data.export_tables(["Map", "SpellName"], build=LIVE)
    with pytest.raises(client_data.ClientDataError, match="can't be read from it again"):
        client_data.export_tables(["Map"], build=LIVE, refresh=True)
    (game.folder / ".build.info").unlink()  # even with no game at all
    assert client_data.export_tables(["Map"], build=LIVE).build == LIVE
    assert len(game.jobs) == 1


def test_a_build_number_picks_the_installed_product_that_has_it(game: FakeGame) -> None:
    game.tables["wowxptr"] = {"Map": "ID\n1\n"}
    assert client_data.export_tables(["Map"], build=PTR).build == PTR
    assert game.jobs[0]["product"] == "wowxptr"


def test_a_product_that_is_not_installed_lists_the_ones_that_are(game: FakeGame) -> None:
    game.install(wow=(LIVE, "k1"))
    with pytest.raises(client_data.ClientDataError, match=f"wowxptr is not installed .installed: wow {LIVE}"):
        client_data.export_tables(["Map"], product="wowxptr")


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("absent", f"SpellName is not in wow {LIVE}"),
        ("no_layout", "no published layout"),
        ("not_local", "not on this disk.*Scan and Repair"),
        ("failed", "could not be read from wow .*why"),
    ],
)
def test_a_table_that_cannot_be_read_says_why(game: FakeGame, code: str, message: str) -> None:
    game.tables["wow"] = {"Map": "ID\n1\n", "SpellName": code}
    with pytest.raises(client_data.ClientDataError, match=message):
        client_data.export_tables(["Map", "SpellName"])
    raw = client_data.export_tables(["Map"]).raw  # read before the failure, so kept
    assert sorted(p.name for p in raw.iterdir()) == ["Map.csv", "Map.json"]
    assert len(game.jobs) == 1 and game.stopped == 1


def test_a_missing_layout_says_when_only_a_saved_copy_was_used(game: FakeGame, web: FakeWeb) -> None:
    game.tables["wow"] = {"Map": "ID\n1\n"}
    client_data.export_tables(["Map"])
    web.down = {"raw.githubusercontent.com", "www.kruithne.net"}
    game.tables["wow"] = {"Map": "no_layout"}
    with pytest.raises(client_data.ClientDataError, match="try again online"):
        client_data.export_tables(["Map"], refresh=True)


def test_a_table_read_before_reads_offline_from_a_new_build(game: FakeGame, web: FakeWeb) -> None:
    game.tables["wow"] = {"Map": "ID\n1\n"}
    client_data.export_tables(["Map"])
    web.down = {"raw.githubusercontent.com", "www.kruithne.net"}
    game.install(wow=("12.1.7.9", "k3"))
    assert client_data.export_tables(["Map"]).build == "12.1.7.9"


def test_an_unknown_table_stops_before_the_game_is_opened(game: FakeGame) -> None:
    with pytest.raises(client_data.ClientDataError, match="no table called Spellname"):
        client_data.export_tables(["Spellname"])
    assert game.jobs == []


@pytest.mark.parametrize("when", ["opened", "table"])
def test_a_game_updated_during_the_read_caches_nothing(game: FakeGame, data: Path, when: str) -> None:
    game.tables["wow"] = {"Map": "ID\n1\n"}

    def update(event: dict[str, Any]) -> None:
        if event["event"] == when:
            game.install(wow=("12.1.7.9", "k3"))

    game.before_event = update
    with pytest.raises(client_data.ClientDataError, match="was updated while"):
        client_data.export_tables(["Map"])
    assert list((data / "client" / LIVE).iterdir()) == []
    assert game.stopped == 1 and not game.jobs[0]["folder"].exists()


def test_a_reader_that_opened_another_build_stops(game: FakeGame) -> None:
    game.tables["wow"] = {"Map": "ID\n1\n"}
    game.before_event = lambda event: event.update(key="other") if event["event"] == "opened" else None
    with pytest.raises(client_data.ClientDataError, match="was updated while"):
        client_data.export_tables(["Map"])


def test_a_connection_attempt_is_an_error(game: FakeGame, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        client_data, "run_node", lambda node, job: (e for e in [{"event": "network", "target": "https.get"}])
    )
    with pytest.raises(client_data.ClientDataError, match=r"tried to connect .https\.get"):
        client_data.export_tables(["Map"])


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


def test_the_ptr_is_asked_only_for_what_live_lacks(game: FakeGame, tmp_path: Path) -> None:
    game.files = {"wow": {1: b"live"}, "wowxptr": {1: b"ptr", 2: b"new"}}
    files = client_data.export_files([1, 2, 3, 1], tmp_path / "out")
    assert {i: p.read_bytes() for i, p in files.read.items()} == {1: b"live", 2: b"new"}
    assert files.absent == [3] and files.skipped_products == []
    assert [[f["fdid"] for f in job["files"]] for job in game.jobs] == [[1, 2, 3], [2, 3]]
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["1.blp", "2.blp"]


def test_a_relative_folder_is_the_callers(game: FakeGame, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)  # Node runs in the repository, so it needs the whole path
    game.files["wow"] = {1: b"live"}
    client_data.export_files([1], Path("out"))
    assert (tmp_path / "out" / "1.blp").read_bytes() == b"live"
    assert Path(game.jobs[0]["files"][0]["out"]).is_absolute()


def test_a_ptr_that_is_not_installed_is_named(
    game: FakeGame, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    game.install(wow=(LIVE, "k1"))
    game.files["wow"] = {1: b"live"}
    files = client_data.export_files([1, 2], tmp_path)
    assert (files.absent, files.skipped_products) == ([2], ["wowxptr"])
    assert "wowxptr is not installed" in capsys.readouterr().err


def test_unreadable_files_stop_after_every_other_was_read(game: FakeGame, tmp_path: Path) -> None:
    game.files = {
        "wow": {1: b"live", 2: "not_local", 3: "encrypted", 4: "failed"},
        "wowxptr": {2: b"never asked", 5: b"new"},
    }
    with pytest.raises(client_data.FilesUnreadable) as failed:
        client_data.export_files([1, 2, 3, 4, 5], tmp_path)
    assert sorted(failed.value.files) == [2, 3, 4] and sorted(failed.value.read) == [1, 5]
    assert "2: not on this disk in wow" in str(failed.value) and "Scan and Repair" in str(failed.value)
    assert sorted(p.name for p in tmp_path.glob("*.blp*")) == ["1.blp", "5.blp"]


def test_unreadable_files_keep_the_absent_ones_and_the_ptr_not_looked_at(game: FakeGame, tmp_path: Path) -> None:
    game.install(wow=(LIVE, "k1"))
    game.files["wow"] = {1: b"live", 2: "failed"}
    with pytest.raises(client_data.FilesUnreadable, match="2: damaged in wow") as failed:
        client_data.export_files([1, 2, 3], tmp_path)
    assert (list(failed.value.files), list(failed.value.read)) == ([2], [1])
    assert (failed.value.absent, failed.value.skipped_products) == ([3], ["wowxptr"])


@pytest.mark.parametrize(
    ("statuses", "repair", "wait"),
    [
        (["encrypted"], False, True),
        (["not_local"], True, False),
        (["failed"], True, False),
        (["encrypted", "failed"], True, True),
    ],
)
def test_repair_is_advised_only_when_it_can_help(
    game: FakeGame, tmp_path: Path, statuses: list[str], repair: bool, wait: bool
) -> None:
    game.files["wow"] = dict(enumerate(statuses))
    with pytest.raises(client_data.FilesUnreadable) as failed:
        client_data.export_files(range(len(statuses)), tmp_path)
    assert ("Scan and Repair" in str(failed.value)) is repair
    assert ("once their keys are published" in str(failed.value)) is wait


def test_no_files_opens_nothing_and_no_product_is_an_error(game: FakeGame, tmp_path: Path) -> None:
    assert client_data.export_files([], tmp_path).read == {} and game.jobs == []
    with pytest.raises(client_data.ClientDataError, match="none of wowt is installed"):
        client_data.export_files([1], tmp_path, products=["wowt"])


# ---------------------------------------------------------------------------
# The check command
# ---------------------------------------------------------------------------


def test_check_reads_each_installed_build(game: FakeGame, data: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for product in client_data.PRODUCTS:
        game.tables[product] = {client_data.CHECK_TABLE: "ID\n1\n2\n"}
        game.files[product] = {client_data.CHECK_ICON: b"BLP2icon"}
    assert client_data.main(["check"]) == 0
    out = capsys.readouterr().out
    assert f"wow {LIVE}: ChrClasses 2 rows" in out and f"wowxptr {PTR}: ChrClasses 2 rows" in out
    assert not (data / "client" / LIVE).exists()
    game.install(wow=(LIVE, "k1"))
    assert client_data.main(["check"]) == 0
    assert "wowxptr: not installed" in capsys.readouterr().out


def test_check_fails_without_a_build_or_with_a_bad_icon(game: FakeGame, capsys: pytest.CaptureFixture[str]) -> None:
    game.tables["wow"] = {client_data.CHECK_TABLE: "ID\n1\n"}
    game.files["wow"] = {client_data.CHECK_ICON: b"not an icon"}
    assert client_data.main(["check"]) == 1
    assert "isn't a BLP" in capsys.readouterr().err
    game.install(wowf=("1.60.1.1", "k5"))
    assert client_data.main(["check"]) == 1
    assert "World of Warcraft was not found" in capsys.readouterr().err
