"""
tests/unit/api/test_night_sources.py

``night.SqlSource`` without Postgres: every fixture report is projected in memory and the source runs against
``InMemoryQueries``, which answers the queries from those rows with the SQL's filters and order. What the SQL itself
returns is checked by the hosted tests (tests/integration/hosted/test_read_models_pg.py).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from helpers.db.read_models import NO_POOL, InMemoryQueries, project_reports
from helpers.encounter.findings import make

from khadbot.api import create_app
from khadbot.api.night import SqlSource, build_night, facts_from_rows
from khadbot.api.views import ApiError
from khadbot.db.read_models import project
from khadbot.encounter.findings import SqliteFindingsStore
from khadbot.encounter.models import ProducedBy


def codes(ds) -> list[str]:
    return ds.ctx.data.store.reports()


@pytest.fixture
def sql_source(dataset, monkeypatch) -> SqlSource:
    InMemoryQueries(project_reports(dataset.ctx.data, dataset.ctx.raw, codes(dataset))).install(monkeypatch)
    return SqlSource(NO_POOL)


def test_sql_source_unknown_report(sql_source):
    with pytest.raises(ApiError) as exc:
        sql_source.pulls("NOPE")
    assert (exc.value.status, exc.value.code) == (404, "report_not_found")
    assert sql_source.title("NOPE") is None


def test_sql_source_opens_no_pool_until_it_reads(monkeypatch):
    import khadbot.db

    opened = []
    monkeypatch.setattr(khadbot.db, "get_pool", lambda: opened.append(1) or NO_POOL)
    source = SqlSource()
    assert opened == []
    monkeypatch.setattr(khadbot.db.queries, "report", lambda conn, code: None)
    assert source.title("ABC") is None
    assert opened == [1]


def test_app_serves_from_the_given_source(synth_dataset, monkeypatch):
    InMemoryQueries(project_reports(synth_dataset.ctx.data, synth_dataset.ctx.raw, ["SYNTH01"])).install(monkeypatch)
    source = SqlSource(NO_POOL)
    app = create_app(
        synth_dataset.ctx.data, synth_dataset.ctx.findings, data_dir=synth_dataset.data_dir, read_source=source
    )
    assert app.state.ctx.read_source is source
    client = TestClient(app)
    assert (
        client.get("/v1/reports/SYNTH01/night").json() == synth_dataset.client.get("/v1/reports/SYNTH01/night").json()
    )
    assert client.get("/v1/reports/SYNTH01").json() == synth_dataset.client.get("/v1/reports/SYNTH01").json()


# ===========================================================================
# Findings
# ===========================================================================


def test_findings_counts(synth_dataset, monkeypatch, tmp_path):
    """Fresh and stale (events or encounter file changed) findings are counted; flagged ones are left out."""
    ds = synth_dataset
    store = SqliteFindingsStore(tmp_path / "khadbot.sqlite")
    pulls = ds.store.pulls(ds.code)
    assert len(pulls) >= 2
    first, second = (facts_from_rows(*_rows(ds, p)) for p in pulls[:2])

    def put(pull, key, events_hash, encfile_hash, *, flag=False, minutes=0):
        pf = make(f"{key}0000-1", pull=pull.pull_key, key=key, minutes=minutes)
        produced = ProducedBy(
            model_id="m",
            prompt_version="p",
            graph_version="1",
            encfile_hash=encfile_hash,
            events_hashes={pull.pull_key: events_hash} if events_hash is not None else {},
        )
        store.put(pf.model_copy(update={"produced_by": produced}))
        if flag:
            store.flag(f"{key}0000-1")

    put(first, "a", first.pull.events_hash, first.pull.encfile_hash)  # fresh
    put(first, "b", first.pull.events_hash, None, minutes=1)  # no encounter file recorded: still fresh
    put(second, "c", "old-events", second.pull.encfile_hash)  # stale: events changed
    put(second, "d", second.pull.events_hash, "old-file", flag=True)  # flagged: left out

    InMemoryQueries(project_reports(ds.ctx.data, ds.ctx.raw, [ds.code]), store).install(monkeypatch)
    night = build_night(SqlSource(NO_POOL), ds.code)
    section = next(s for s in night.sections if any(t.fight == first.fight_id for t in s.trend))
    assert (section.findings_available, section.findings_stale) == (2, 1)

    # An encounter file changed since the review is stale too.
    put(first, "e", first.pull.events_hash, "old-file", minutes=2)
    section = next(s for s in build_night(SqlSource(NO_POOL), ds.code).sections)
    assert section.findings_stale == 2


def _rows(ds, pull):
    rows = project(pull, ds.ctx.data.records(pull.pull_key))
    return rows.pull, rows.deaths, rows.mechanics
