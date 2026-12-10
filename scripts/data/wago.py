"""
scripts/data/wago.py

Shared reading of wago.tools' published client tables (https://wago.tools/apis) for the data scripts: the product's
builds, a table's CSV for one build, downloaded once into a folder and reused, and the rows of a downloaded table. The
scripts that use it (``dump_journal.py``, ``build_art_manifest.py``) put this folder on ``sys.path`` to import it.
This reads data others published; it never touches the game client (DATA-8 in `docs/decisions/game-data.md`).
"""

from __future__ import annotations

import csv
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path

import httpx

WAGO = "https://wago.tools"
PRODUCTS = ("wow", "wowxptr")  # live, then the PTR

Row = dict[str, str]


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------


def client() -> httpx.Client:
    """An HTTP client wago.tools answers (large tables need the long timeout)."""
    return httpx.Client(timeout=120, follow_redirects=True)


def builds(client: httpx.Client, product: str) -> list[str]:
    """The product's builds on wago.tools, newest first."""
    data = client.get(f"{WAGO}/api/builds").raise_for_status().json()
    return [b["version"] for b in data.get(product, [])]


def download(client: httpx.Client, build: str, raw: Path, tables: Iterable[str]) -> None:
    """Fetch each table into ``raw/<Table>.csv`` for ``build``, skipping tables already there."""
    raw.mkdir(parents=True, exist_ok=True)
    for table in tables:
        path = raw / f"{table}.csv"
        if path.exists():
            continue
        resp = client.get(f"{WAGO}/db2/{table}/csv", params={"build": build}).raise_for_status()
        tmp = path.with_suffix(".csv.tmp")
        tmp.write_bytes(resp.content)
        tmp.replace(path)  # a download cut short never passes for a cached table
        print(f"downloaded {table} for {build} ({len(resp.content) // 1024} KB)", file=sys.stderr)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def rows(raw: Path, table: str) -> Iterator[Row]:
    """The rows of a downloaded table one at a time, as dicts keyed by column name (for tables too big to hold)."""
    with (raw / f"{table}.csv").open(encoding="utf-8", newline="") as f:
        yield from csv.DictReader(f)


def load(raw: Path, table: str) -> list[Row]:
    """The rows of a downloaded table, as dicts keyed by column name."""
    return list(rows(raw, table))


__all__ = ["PRODUCTS", "WAGO", "Row", "builds", "client", "download", "load", "rows"]
