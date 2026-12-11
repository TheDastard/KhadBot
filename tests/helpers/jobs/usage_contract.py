"""
tests/helpers/jobs/usage_contract.py

The behaviour every ``UsageLedger`` must have, as one test class: each run of a job writes its WCL spend once, so a
retried job keeps a row per run, other rows are all kept, a row's guild comes from its report when it names none, and
totals sum the rows since a time by user, guild or kind, largest cost first. tests/unit/jobs/test_usage.py runs it on
the in-memory ledger and tests/integration/hosted/test_usage_pg.py on the ``usage`` table.

Each module defines ``ledger`` (an empty ``UsageLedger``) and ``seed`` (``helpers.db.seed``: the users, reports and
jobs the rows name).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from khadbot.jobs.model_prices import PriceTable
from khadbot.jobs.usage import LlmUsage, UsageTotal, llm_entry, wcl_entry

PRICES = PriceTable.model_validate(
    {
        "checked": "2026-01-01",
        "source": "https://example.test/pricing",
        "models": {"m": {"input": 2, "cache_write": 2.5, "cache_read": 0.1, "output": 10}},
    }
)
EPOCH = datetime(2020, 1, 1, tzinfo=UTC)


def llm(tokens_in: int = 1_000_000, tokens_out: int = 0, model: str = "m", **kw):
    return llm_entry(model, LlmUsage(input_tokens=tokens_in, output_tokens=tokens_out), prices=PRICES, **kw)


def by_key(totals: list[UsageTotal]) -> dict[str, UsageTotal]:
    return {t.key: t for t in totals}


class UsageLedgerContract:
    @pytest.fixture(autouse=True)
    def _rows(self, seed) -> None:
        seed.users("u1", "u2")
        seed.report("GUILDED", 77)
        seed.report("LONER", None)
        seed.jobs("j1", "j2")

    def test_a_runs_wcl_spend_is_written_once(self, ledger):
        assert ledger.record(wcl_entry(30.5, job_id="j1", run=1, user_id="u1", report_code="GUILDED"))
        assert not ledger.record(wcl_entry(30.5, job_id="j1", run=1, user_id="u1", report_code="GUILDED"))  # again
        assert not ledger.record(wcl_entry(99, job_id="j1", run=1))  # whatever the second row says
        (wcl,) = ledger.totals(EPOCH, "kind")
        assert (wcl.key, wcl.calls, wcl.wcl_points) == ("wcl", 1, 30.5)

    def test_each_run_of_a_job_keeps_its_own_wcl_row(self, ledger):
        assert ledger.record(wcl_entry(10, job_id="j1", run=1))
        assert ledger.record(wcl_entry(15, job_id="j1", run=2))  # the queue retried it
        assert not ledger.record(wcl_entry(15, job_id="j1", run=2))
        assert ledger.record(wcl_entry(10, job_id="j2", run=1))
        (wcl,) = ledger.totals(EPOCH, "kind")
        assert (wcl.calls, wcl.wcl_points) == (3, 35)

    def test_wcl_rows_without_a_job_and_llm_rows_are_all_kept(self, ledger):
        assert ledger.record(wcl_entry(5))
        assert ledger.record(wcl_entry(5))
        assert ledger.record(wcl_entry(7, job_id="j1", run=1))
        assert ledger.record(llm(job_id="j1"))
        assert ledger.record(llm(job_id="j1"))
        kinds = by_key(ledger.totals(EPOCH, "kind"))
        assert (kinds["wcl"].calls, kinds["wcl"].wcl_points) == (3, 17)
        assert kinds["llm"].calls == 2

    def test_the_guild_comes_from_the_report_unless_the_row_names_one(self, ledger):
        ledger.record(wcl_entry(30, report_code="GUILDED"))
        ledger.record(wcl_entry(12, report_code="LONER"))
        ledger.record(wcl_entry(4, report_code="UNKNOWN"))
        ledger.record(wcl_entry(2, report_code="LONER", guild_id=5))
        guilds = {t.key: t.wcl_points for t in ledger.totals(EPOCH, "guild")}
        assert guilds == {"77": 30, "(none)": 16, "5": 2}

    def test_totals_sum_tokens_and_cost_by_user(self, ledger):
        ledger.record(wcl_entry(30, user_id="u1"))
        ledger.record(llm(1_000_000, 100_000, user_id="u1"))
        ledger.record(llm(500_000, 0, user_id="u2"))
        ledger.record(llm(10, 10, model="unpriced"))  # a null cost counts as nothing
        users = by_key(ledger.totals(EPOCH, "user"))
        assert set(users) == {"u1", "u2", "(none)"}
        u1 = users["u1"]
        assert (u1.calls, u1.wcl_points, u1.input_tokens, u1.output_tokens) == (2, 30, 1_000_000, 100_000)
        assert u1.cost_usd == pytest.approx(2.0 + 1.0)
        assert users["u2"].cost_usd == pytest.approx(1.0)
        assert (users["(none)"].calls, users["(none)"].cost_usd, users["(none)"].input_tokens) == (1, 0, 10)

    def test_totals_sum_cached_tokens(self, ledger):
        usage = LlmUsage(input_tokens=1000, output_tokens=200, cached_input_tokens=600, cache_write_tokens=100)
        ledger.record(llm_entry("m", usage, prices=PRICES))
        ledger.record(llm_entry("m", usage, prices=PRICES))
        (total,) = ledger.totals(EPOCH, "kind")
        assert (total.input_tokens, total.cached_input_tokens, total.output_tokens) == (2000, 1200, 400)
        assert total.cost_usd == pytest.approx(2 * (300 * 2 + 600 * 0.1 + 100 * 2.5 + 200 * 10) / 1e6)

    def test_totals_are_ordered_by_cost_then_points_then_key(self, ledger):
        ledger.record(wcl_entry(10, user_id="u2"))
        ledger.record(wcl_entry(10, user_id="u1"))
        ledger.record(wcl_entry(50))
        ledger.record(llm(1000, user_id="u2"))
        assert [t.key for t in ledger.totals(EPOCH, "user")] == ["u2", "(none)", "u1"]

    def test_totals_skip_rows_before_since(self, ledger):
        now = datetime.now(UTC)
        ledger.record(wcl_entry(5, at=now - timedelta(days=2)))
        ledger.record(wcl_entry(7, at=now))
        assert [t.wcl_points for t in ledger.totals(now - timedelta(days=1), "kind")] == [7]
        assert ledger.totals(now - timedelta(days=1), "kind")[0].calls == 1
        assert ledger.totals(now + timedelta(hours=1), "kind") == []

    def test_an_empty_ledger_has_no_totals(self, ledger):
        assert ledger.totals(EPOCH, "user") == ledger.totals(EPOCH, "guild") == ledger.totals(EPOCH, "kind") == []
