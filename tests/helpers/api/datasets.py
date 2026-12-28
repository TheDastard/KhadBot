"""
tests/helpers/api/datasets.py

Datasets the API tests run against, each served by ``create_app`` through FastAPI's TestClient:

- ``synth``: the synthetic SYNTH01 report with its own encounter file and cooldown registries. Always available.
- ``real``: the recorded fixture reports, ingested through WCL replay into a data directory the way
  ``scripts/data/build_fixture_data.py`` builds one (copied from the shared ``real_records`` fixture). Needs the Git
  LFS pages.
"""

from __future__ import annotations

import asyncio
import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from helpers.api.apps import build_app
from helpers.encounter.real_fixtures import REAL_PULLS, REAL_REPORTS, WCL_FIXTURES
from helpers.encounter.synth import (
    FIXTURES,
    SYNTH_DEFENSIVE_COOLDOWN_IDS,
    SYNTH_ENEMY_CAST_IDS,
    SYNTH_OFFENSIVE_COOLDOWN_IDS,
    install_synth_encounter,
    synth_registries,
)
from khadbot import wiring
from khadbot.api.views import ApiContext
from khadbot.encounter.annotate import AnnotationCache
from khadbot.encounter.digest import PullRecords, build_digest, build_pull_records
from khadbot.encounter.evidence import EncounterData
from khadbot.encounter.findings import SqliteFindingsStore
from khadbot.encounter.ingest import ingest_report
from khadbot.encounter.ingest.fetch import RawPageCache
from khadbot.encounter.models import PullDigest
from khadbot.encounter.store import ParquetEventStore
from khadbot.storage import local_blob_store

# A recorded report with two encounter-and-difficulty groups (Heroic Ula'tek and Mythic Nymrissa).
MULTI_GROUP_REPORT = "H7z1fqDXjRTFnbtg"


@dataclass
class Dataset:
    name: str
    client: TestClient
    ctx: ApiContext
    code: str  # a report to exercise every endpoint on
    store: ParquetEventStore
    enc_root: Path | None
    # defensive / offensive / utility (and cooldown_builds for SYNTH01); empty means the config defaults
    registries: dict[str, Any]
    cache: AnnotationCache
    data_dir: Path

    @property
    def fights(self) -> list[int]:
        return [p.fight_id for p in self.store.pulls(self.code)]

    def records(self, fight: int, code: str | None = None) -> PullRecords:
        """Uncapped records built independently of the app's ``EncounterData``."""
        key = f"{code or self.code}:{fight}"
        return build_pull_records(key, self.store, self.enc_root, cache=self.cache, **self.registries)

    def digest(self, fight: int) -> PullDigest:
        return build_digest(f"{self.code}:{fight}", self.store, self.enc_root, cache=self.cache, **self.registries)

    def produced_from(self) -> dict[str, str]:
        """What the app's records of the first pull were built from, which a cached review is keyed by."""
        return dict(self.ctx.records(self.code, self.fights[0]).digest.produced_from)

    def ordinals(self, code: str | None = None) -> dict[int, int]:
        """
        Each boss fight's place within its encounter and difficulty in the whole report, read here straight from the
        cached ``report.json`` (every fight, loaded or not), or empty when it isn't cached. What the API labels by.
        """
        path = self.data_dir / "raw" / (code or self.code) / "report.json"
        if not path.exists():
            return {}
        fights = json.loads(path.read_text(encoding="utf-8")).get("fights") or []
        bosses = sorted((f for f in fights if f.get("encounterID")), key=lambda f: (int(f["startTime"]), f["id"]))
        seen: dict[tuple, int] = {}
        out: dict[int, int] = {}
        for f in bosses:
            group = (f["encounterID"], f.get("difficulty"))
            seen[group] = seen.get(group, 0) + 1
            out[f["id"]] = seen[group]
        return out

    def ordinal(self, fight: int, place: int, code: str | None = None) -> int:
        """The ordinal the API gives ``fight``: its place in the whole report, else ``place`` among loaded pulls."""
        return self.ordinals(code).get(fight, place)

    def encounter_data(self) -> EncounterData:
        """A fresh ``EncounterData`` over the same store and files as the app's."""
        return EncounterData(self.store, enc_root=self.enc_root, cache=self.cache, **self.registries)


def build_synth(root: Path) -> Dataset:
    shutil.copytree(FIXTURES / "wcl" / "SYNTH01", root / "raw" / "SYNTH01")
    store = ParquetEventStore(root / "events")
    result = asyncio.run(
        ingest_report(
            "SYNTH01",
            store=store,
            cache=RawPageCache(root / "raw"),
            offline=True,
            defensive_spell_ids=SYNTH_DEFENSIVE_COOLDOWN_IDS,
            offensive_spell_ids=SYNTH_OFFENSIVE_COOLDOWN_IDS,
            enemy_cast_ids=SYNTH_ENEMY_CAST_IDS,
        )
    )
    assert not result.failed, result.failed
    enc_root = root / "encounters"
    install_synth_encounter(enc_root)
    registries = synth_registries()
    cache = AnnotationCache(root / "annotated")
    data = EncounterData(store, enc_root=enc_root, cache=cache, **registries)
    app = build_app(data, SqliteFindingsStore(root / "khadbot.sqlite"), data_dir=root)
    return Dataset("synth", TestClient(app), app.state.ctx, "SYNTH01", store, enc_root, registries, cache, root)


def digest_real(root: Path, ingested: Path) -> None:
    """Copy ``ingested`` (the ``real_events`` fixture) into ``root`` and build every pull's annotations and records."""
    shutil.copytree(ingested / "events", root / "events")
    data = wiring.encounter_data(local_blob_store(root))
    for key in REAL_PULLS:
        data.records(key)


def build_real(root: Path, digested: Path) -> Dataset:
    """The recorded reports over a copy of ``digested`` (the ``real_records`` fixture), with each one's report.json."""
    for stage in ("events", "annotated", "records"):
        shutil.copytree(digested / stage, root / stage)
    store = ParquetEventStore(root / "events")
    for code in REAL_REPORTS:
        (root / "raw" / code).mkdir(parents=True)
        shutil.copyfile(WCL_FIXTURES / code / "report.json", root / "raw" / code / "report.json")
    app = build_app(data_dir=root)
    ctx: ApiContext = app.state.ctx
    return Dataset("real", TestClient(app), ctx, MULTI_GROUP_REPORT, store, None, {}, ctx.data.cache, root)
