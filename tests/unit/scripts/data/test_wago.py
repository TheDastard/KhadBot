"""
tests/unit/scripts/data/test_wago.py

The shared wago.tools reader against a stubbed wago.tools: the build list, table downloads that skip cached tables,
and reading a downloaded table. No network.
"""

from __future__ import annotations

from pathlib import Path

import httpx
from helpers.scripts import load_script

wago = load_script("data", "wago")


def test_builds_reads_the_products_versions() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/builds"
        return httpx.Response(200, json={"wowxptr": [{"version": "12.2.0.2"}, {"version": "12.2.0.1"}], "wow": []})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert wago.builds(client, "wowxptr") == ["12.2.0.2", "12.2.0.1"]
        assert wago.builds(client, "wowt") == []


def test_download_skips_tables_already_there(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "Cached.csv").write_text("ID\n", encoding="utf-8")
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.url.path}?{request.url.query.decode()}")
        return httpx.Response(200, content=b"ID,Name_lang\n1,One\n")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        wago.download(client, "12.2.0.1", raw, ["Cached", "Fresh"])

    assert seen == ["/db2/Fresh/csv?build=12.2.0.1"]
    assert (raw / "Cached.csv").read_text(encoding="utf-8") == "ID\n"
    assert wago.load(raw, "Fresh") == [{"ID": "1", "Name_lang": "One"}]
    assert sorted(p.name for p in raw.iterdir()) == ["Cached.csv", "Fresh.csv"]
