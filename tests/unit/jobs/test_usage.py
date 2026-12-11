"""
tests/unit/jobs/test_usage.py

The usage ledger: the ledger contract (tests/helpers/jobs/usage_contract.py) on the in-memory ledger, which Postgres
runs in tests/integration/hosted/test_usage_pg.py; what ``record_wcl_points`` and ``record_llm_usage`` write (an LLM
row's cost comes from the price table; fake usage, no model call); and the report that formats the totals.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from helpers.db.seed import MemorySeed
from helpers.jobs.memory_backends import MemoryUsageLedger
from helpers.jobs.usage_contract import UsageLedgerContract

from khadbot.jobs.model_prices import PriceTable
from khadbot.jobs.usage import (
    LlmUsage,
    format_usage_report,
    llm_entry,
    record_llm_usage,
    record_wcl_points,
    wcl_entry,
)

PRICES = PriceTable.model_validate(
    {
        "checked": "2026-01-01",
        "source": "https://example.test/pricing",
        "models": {"m": {"input": 2, "cache_write": 2.5, "cache_read": 0.1, "output": 10}},
    }
)
EPOCH = datetime(2020, 1, 1, tzinfo=UTC)


async def test_a_runs_wcl_points_are_written_once():
    ledger = MemoryUsageLedger()
    assert await record_wcl_points(ledger, 42.5, job_id="j1", run=1, user_id="u1", report_code="R1")
    assert not await record_wcl_points(ledger, 42.5, job_id="j1", run=1, user_id="u1", report_code="R1")
    (row,) = ledger.entries
    assert (row.kind.value, row.wcl_points, row.job_id, row.run, row.user_id, row.report_code) == (
        "wcl",
        42.5,
        "j1",
        1,
        "u1",
        "R1",
    )


async def test_a_retried_job_writes_one_row_per_run_that_spent_points():
    ledger = MemoryUsageLedger()
    assert await record_wcl_points(ledger, 10, job_id="j1", run=1)
    assert not await record_wcl_points(ledger, 0, job_id="j1", run=2)  # this run spent nothing
    assert await record_wcl_points(ledger, 15, job_id="j1", run=3)
    assert not await record_wcl_points(ledger, 15, job_id="j1", run=3)  # the same run settled twice
    assert [(e.run, e.wcl_points) for e in ledger.entries] == [(1, 10), (3, 15)]


def test_a_jobs_wcl_row_must_name_its_run():
    with pytest.raises(ValueError, match="names the run"):
        wcl_entry(5, job_id="j1")
    assert (
        wcl_entry(5).run is None and llm_entry("m", LlmUsage(input_tokens=1, output_tokens=1), job_id="j1").run is None
    )


@pytest.mark.parametrize("points", [None, 0, 0.0])
async def test_a_job_that_spent_nothing_writes_no_row(points):
    ledger = MemoryUsageLedger()
    assert not await record_wcl_points(ledger, points, job_id="j1", run=1)
    assert ledger.entries == []


async def test_an_llm_call_is_costed_from_the_price_table():
    ledger = MemoryUsageLedger()
    entry = await record_llm_usage(
        ledger,
        model="m",
        usage=LlmUsage(input_tokens=1_000_000, cached_input_tokens=500_000, output_tokens=100_000),
        job_id="j1",
        user_id="u1",
        prices=PRICES,
    )
    assert entry.cost_usd == pytest.approx(1.0 + 0.05 + 1.0)
    assert ledger.entries == [entry] and entry.kind.value == "llm" and entry.model == "m"


async def test_a_langchain_usage_mapping_is_read_with_its_cache_counts():
    ledger = MemoryUsageLedger()
    entry = await record_llm_usage(
        ledger,
        model="m",
        usage={
            "input_tokens": 1000,
            "output_tokens": 200,
            "total_tokens": 1200,
            "input_token_details": {"cache_read": 600, "cache_creation": 100},
        },
        prices=PRICES,
    )
    assert (entry.input_tokens, entry.cached_input_tokens, entry.cache_write_tokens, entry.output_tokens) == (
        1000,
        600,
        100,
        200,
    )
    assert entry.cost_usd == pytest.approx((300 * 2 + 600 * 0.1 + 100 * 2.5 + 200 * 10) / 1e6)


async def test_a_model_without_a_price_is_recorded_with_a_null_cost():
    ledger = MemoryUsageLedger()
    entry = await record_llm_usage(
        ledger, model="unlisted", usage=LlmUsage(input_tokens=5, output_tokens=5), prices=PRICES
    )
    assert entry.cost_usd is None and entry.input_tokens == 5


async def test_the_report_lists_each_group_and_a_total():
    ledger = MemoryUsageLedger()
    await record_wcl_points(ledger, 30, job_id="j1", run=1, user_id="u1")
    await record_llm_usage(ledger, model="m", usage=LlmUsage(input_tokens=1_000_000, output_tokens=0), prices=PRICES)
    text = format_usage_report(ledger.totals(EPOCH, "kind"), "kind", datetime(2026, 10, 1, tzinfo=UTC))
    lines = text.splitlines()
    assert lines[0] == "Usage since 2026-10-01 by kind"
    assert lines[1].split()[:2] == ["kind", "calls"]
    assert [ln.split()[0] for ln in lines[2:4]] == ["llm", "wcl"]
    assert lines[-1].startswith("total") and "$2.0000" in lines[-1] and "30.0" in lines[-1]


def test_an_empty_ledger_says_so():
    assert "No usage recorded." in format_usage_report([], "user", EPOCH)


# ---------------------------------------------------------------------------
# The ledger contract
# ---------------------------------------------------------------------------


@pytest.fixture
def ledger() -> MemoryUsageLedger:
    return MemoryUsageLedger()


@pytest.fixture
def seed(ledger) -> MemorySeed:
    def report(code: str, guild_id: int | None) -> None:
        if guild_id is not None:
            ledger.guilds[code] = guild_id

    return MemorySeed(report)


class TestUsageLedger(UsageLedgerContract):
    pass
