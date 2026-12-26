"""
tests/unit/api/test_hosted.py

The hosted API through FastAPI's TestClient: sign-in over the in-memory store, WCL faked with respx, the queue on
procrastinate's in-memory connector, SYNTH01's stores. Every report and job route is called signed in and signed
out; another user's private report and another user's job both answer 404; the CORS and CSRF policy; and an ingest
followed over server-sent events until it is done.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from helpers.api.apps import build_app
from helpers.api.hosted import Harness, build_harness

from khadbot.api import jobs as jobs_api
from khadbot.api.raids import lookup as lookup_api
from khadbot.api.schemas import BudgetWaitBody, VisitorQueueFullBody
from khadbot.auth.routes import CSRF_HEADER
from khadbot.auth.store import AccessRecord
from khadbot.encounter.ingest.fetch import FETCHED_AT_KEY
from khadbot.jobs import IngestReport, ProcessPull
from khadbot.jobs.status import JobState

CODE = "SYNTH01"
REPORT_ROUTES = [
    f"/v1/reports/{CODE}",
    f"/v1/reports/{CODE}/night",
    f"/v1/reports/{CODE}/pulls/1/digest",
    f"/v1/reports/{CODE}/pulls/1/timeline",
    f"/v1/reports/{CODE}/pulls/1/positions",
    f"/v1/reports/{CODE}/pulls/1/scene",
    f"/v1/reports/{CODE}/pulls/1/scene/casts?player=1",
    f"/v1/reports/{CODE}/pulls/1/health",
    f"/v1/reports/{CODE}/pulls/1/story",
    f"/v1/reports/{CODE}/pulls/1/deaths",
    f"/v1/reports/{CODE}/pulls/1/mechanics",
    f"/v1/reports/{CODE}/pulls/1/damage-taken",
    f"/v1/reports/{CODE}/pulls/1/events?t_from_ms=0&t_to_ms=1000",
    f"/v1/reports/{CODE}/pulls/1/findings",
    f"/v1/reports/{CODE}/players",
    "/v1/evidence/" + quote(f"ev:{CODE}:1:pull", safe=""),
]


@pytest.fixture
def h(tmp_path, service, wcl, auth_store, clock) -> Harness:
    return build_harness(tmp_path, service, wcl, auth_store, clock)


def fresh_meta(h: Harness) -> None:
    """Stamp SYNTH01's cached report.json as fetched now, long after the log ended, so it stands for good."""
    raw = h.app.state.ctx.raw
    raw.write_report_meta(CODE, {**raw.report_meta(CODE), FETCHED_AT_KEY: datetime.now(UTC).isoformat()})


async def _no_fetch(*args, **kw):
    raise AssertionError("WCL was asked for the report's metadata")


def sse_events(text: str) -> list[tuple[int, str, dict]]:
    events = []
    for block in text.strip().split("\n\n"):
        lines = [ln for ln in block.splitlines() if not ln.startswith(":")]
        if not lines:
            continue
        fields = dict(ln.split(": ", 1) for ln in lines)
        events.append((int(fields["id"]), fields["event"], json.loads(fields["data"])))
    return events


# ---------------------------------------------------------------------------
# Report access
# ---------------------------------------------------------------------------


class TestReportAccess:
    @pytest.mark.parametrize("url", REPORT_ROUTES)
    def test_signed_out_visitor_cannot_read_a_private_report(self, h, url):
        h.ingest_offline()
        resp = h.actor().get(url)
        assert resp.status_code == 404
        assert resp.json()["code"] == "report_not_found"

    @pytest.mark.parametrize("url", REPORT_ROUTES)
    def test_signed_in_user_without_access_gets_404(self, h, url):
        h.ingest_offline()
        resp = h.actor("Jaina").get(url)
        assert (resp.status_code, resp.json()["code"]) == (404, "report_not_found")

    @pytest.mark.parametrize("url", REPORT_ROUTES)
    def test_user_with_their_own_token_reads_it(self, h, url):
        h.ingest_offline()
        jaina = h.actor("Jaina")
        h.wcl.readable[h.token_of("Jaina")] = {CODE}
        assert jaina.get(url).status_code == 200
        assert h.actor("Thrall").get(url).status_code == 404  # another user, same report

    @pytest.mark.parametrize("url", REPORT_ROUTES)
    def test_public_report_is_readable_signed_in_or_out(self, h, url):
        h.ingest_offline()
        h.wcl.readable["app"] = {CODE}
        assert h.actor().get(url).status_code == 200
        assert h.actor("Jaina").get(url).status_code == 200

    def test_an_unresolvable_ref_is_the_same_404_for_everyone(self, h):
        resp = h.actor().get("/v1/evidence/nonsense")
        assert (resp.status_code, resp.json()["code"]) == (404, "unresolvable_ref")

    def test_plan_refs_stay_unavailable(self, h):
        assert h.actor().get("/v1/evidence/plan:abc:1").status_code == 501

    def test_access_is_checked_before_anything_is_read(self, h):
        """An unreadable report that was never ingested answers like one that was: 404 report_not_found."""
        resp = h.actor("Jaina").get(f"/v1/reports/{CODE}/night")
        assert (resp.status_code, resp.json()["code"]) == (404, "report_not_found")

    def test_wcl_down_fails_closed_with_503(self, h):
        import httpx

        from khadbot.wcl.client import GRAPHQL_CLIENT_URL

        h.ingest_offline()
        h.wcl.router.post(GRAPHQL_CLIENT_URL).mock(side_effect=httpx.ConnectError("down"))
        resp = h.actor().get(f"/v1/reports/{CODE}/night")
        assert (resp.status_code, resp.json()["code"]) == (503, "wcl_unavailable")

    def test_health_stays_open(self, h):
        assert h.actor().get("/v1/health").json()["status"] == "ok"

    def test_cooldown_names_need_no_sign_in(self, h):
        resp = h.actor().get("/v1/cooldowns")
        assert resp.status_code == 200
        assert resp.json()["cooldowns"]

    def test_report_list_is_the_users_own(self, h):
        h.ingest_offline()
        jaina, thrall, visitor = h.actor("Jaina"), h.actor("Thrall"), h.actor()
        h.directory.codes[jaina.user.id] = [CODE]
        assert [r["code"] for r in jaina.get("/v1/reports").json()["reports"]] == [CODE]
        assert thrall.get("/v1/reports").json() == {"reports": [], "truncated": False, "total": 0}
        assert visitor.get("/v1/reports").json()["total"] == 0


# ---------------------------------------------------------------------------
# CORS and CSRF
# ---------------------------------------------------------------------------


class TestCorsAndCsrf:
    def test_preflight_from_the_web_origin_allows_credentials_post_delete_and_the_csrf_header(self, h):
        resp = h.actor().client.options(
            "/v1/reports",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": f"{CSRF_HEADER},content-type",
            },
        )
        assert resp.status_code == 200
        assert resp.headers["access-control-allow-origin"] == "http://localhost:3000"
        assert resp.headers["access-control-allow-credentials"] == "true"
        assert {"POST", "DELETE", "GET"} <= set(resp.headers["access-control-allow-methods"].split(", "))
        assert CSRF_HEADER.lower() in resp.headers["access-control-allow-headers"].lower()

    def test_a_foreign_origin_gets_no_cors_grant(self, h):
        resp = h.actor().client.get("/v1/health", headers={"Origin": "https://evil.example"})
        assert "access-control-allow-origin" not in resp.headers
        pre = h.actor().client.options(
            "/v1/reports", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"}
        )
        assert "access-control-allow-origin" not in pre.headers

    def test_a_response_to_the_web_origin_carries_the_credentials_grant(self, h):
        resp = h.actor().client.get("/v1/health", headers={"Origin": "http://localhost:3000"})
        assert resp.headers["access-control-allow-origin"] == "http://localhost:3000"
        assert resp.headers["access-control-allow-credentials"] == "true"

    def test_state_changing_routes_need_the_csrf_header(self, h):
        jaina = h.actor("Jaina")
        resp = jaina.post("/v1/reports", csrf=False, json={"source": CODE})
        assert (resp.status_code, resp.json()["code"]) == (403, "csrf_failed")
        assert jaina.post("/v1/jobs/x/cancel", csrf=False).status_code == 403

    def test_state_changing_routes_refuse_a_foreign_origin(self, h):
        jaina = h.actor("Jaina")
        resp = jaina.post("/v1/reports", json={"source": CODE}, headers={"Origin": "https://evil.example"})
        assert (resp.status_code, resp.json()["code"]) == (403, "csrf_failed")

    def test_csrf_is_checked_before_sign_in(self, h):
        assert h.actor().post("/v1/reports", csrf=False, json={"source": CODE}).status_code == 403


# ---------------------------------------------------------------------------
# Ingest jobs
# ---------------------------------------------------------------------------


class TestVisitorOpens:
    """A signed-out visitor opens one pull of a public report on the app's token, and follows its job."""

    def test_a_visitor_opens_one_pull_of_a_public_report_on_the_app_token(self, h):
        h.wcl.readable["app"] = {CODE}
        resp = h.actor().post("/v1/reports", json={"source": CODE, "fights": [1]})
        assert resp.status_code == 202, resp.text
        job = resp.json()["job"]
        assert (job["can_cancel"], job["points_spent"]) == (False, None)
        row = h.backend.rows[job["id"]]
        assert (row.requested_by, row.auth_kind) == (None, "app")
        assert row.spec["visitor"] is True and row.spec["auth"] == {"kind": "app"}
        assert row.spec["fights"] == [1]

    def test_an_oversized_body_is_refused_before_it_is_parsed(self, h):
        resp = h.actor().post("/v1/reports", json={"source": CODE, "fights": [1], "padding": "x" * 100_000})
        assert (resp.status_code, resp.json()["code"]) == (413, "body_too_large")
        assert h.backend.rows == {}

    def test_visitors_together_may_queue_only_so_many_pulls(self, h, monkeypatch):
        monkeypatch.setenv("KHADBOT_VISITOR_MAX_JOBS", "1")
        h.wcl.readable["app"] = {CODE}
        visitor = h.actor()
        opened = visitor.post("/v1/reports", json={"source": CODE, "fights": [1]})
        assert opened.status_code == 202
        full = visitor.post("/v1/reports", json={"source": CODE, "fights": [2]})
        assert (full.status_code, full.json()["code"]) == (429, "visitor_queue_full")
        assert full.json()["wait_s"] > 0 and int(full.headers["retry-after"]) >= 1
        assert set(full.json()) == set(VisitorQueueFullBody.model_fields)
        VisitorQueueFullBody.model_validate(full.json())
        assert len(h.backend.rows) == 1  # nothing was queued for the second
        again = visitor.post("/v1/reports", json={"source": CODE, "fights": [1]})  # already loading: follow it
        assert again.status_code == 200 and again.json()["job"]["id"] == opened.json()["job"]["id"]
        h.wcl.readable[h.token_of("Jaina")] = {CODE}
        signed_in = h.actor("Jaina").post("/v1/reports", json={"source": CODE, "fights": [2]})
        assert signed_in.status_code == 202  # the limit is the visitors' own

    def test_a_visitor_may_not_name_a_fight_the_report_does_not_list(self, h, monkeypatch):
        h.wcl.readable["app"] = {CODE}
        fresh_meta(h)  # lists boss fights 1 and 2 and stands, so nothing is fetched
        monkeypatch.setattr(jobs_api.lookup, "_fetch", _no_fetch)
        resp = h.actor().post("/v1/reports", json={"source": CODE, "fights": [7]})
        assert (resp.status_code, resp.json()["code"]) == (404, "pull_not_found")
        assert h.backend.rows == {}

    def test_a_fight_missing_from_stale_metadata_is_looked_up_again(self, h, monkeypatch):
        h.wcl.readable["app"] = {CODE}  # the recorded report.json has no fetch time: it is stale
        asked = []

        async def newer(request, code, user, *rest):
            asked.append((code, user))
            meta = h.app.state.ctx.raw.report_meta(code)
            return {**meta, "fights": [*meta["fights"], {**meta["fights"][-1], "id": 3}]}

        monkeypatch.setattr(jobs_api.lookup, "report_metadata", newer)
        monkeypatch.setattr(jobs_api, "get_budget", lambda request: None)  # handed to the replaced lookup
        resp = h.actor().post("/v1/reports", json={"source": CODE, "fights": [3]})
        assert resp.status_code == 202, resp.text
        assert asked == [(CODE, None)]  # on the visitors' allowance
        listed = h.actor().post("/v1/reports", json={"source": CODE, "fights": [1]})
        assert listed.status_code == 202 and len(asked) == 1  # a fight the cache lists needs no lookup

    def test_no_points_to_read_the_pulls_answers_a_wait(self, h, monkeypatch):
        h.wcl.readable["app"] = {CODE}

        async def exhausted(*args):
            raise lookup_api.BudgetWaitError(42.0)

        monkeypatch.setattr(jobs_api.lookup, "report_metadata", exhausted)
        monkeypatch.setattr(jobs_api, "get_budget", lambda request: None)
        resp = h.actor().post("/v1/reports", json={"source": CODE, "fights": [3]})
        assert (resp.status_code, resp.json()["code"], resp.json()["wait_s"]) == (429, "budget_exhausted", 42.0)
        assert set(resp.json()) == set(BudgetWaitBody.model_fields)
        BudgetWaitBody.model_validate(resp.json())
        assert resp.headers["retry-after"] == "42" and h.backend.rows == {}

    def test_a_signed_in_user_is_not_held_to_the_listed_fights(self, h, monkeypatch):
        h.wcl.readable[h.token_of("Jaina")] = {CODE}
        monkeypatch.setattr(jobs_api.lookup, "report_metadata", _no_fetch)
        resp = h.actor("Jaina").post("/v1/reports", json={"source": CODE, "fights": [7]})
        assert resp.status_code == 202  # their own token loads it, and the ingest reports a missing fight

    def test_a_fight_in_the_url_counts_as_the_one_pull(self, h):
        h.wcl.readable["app"] = {CODE}
        resp = h.actor().post("/v1/reports", json={"source": f"https://www.warcraftlogs.com/reports/{CODE}#fight=2"})
        assert resp.status_code == 202

    def test_a_private_report_is_404_for_a_visitor_and_queues_nothing(self, h):
        h.wcl.readable[h.token_of("Jaina")] = {CODE}  # readable by Jaina only, not public
        resp = h.actor().post("/v1/reports", json={"source": CODE, "fights": [1]})
        assert (resp.status_code, resp.json()["code"]) == (404, "report_not_found")
        assert h.backend.rows == {}

    def test_a_missing_report_is_the_same_404(self, h):
        resp = h.actor().post("/v1/reports", json={"source": "NOSUCH01", "fights": [1]})
        assert (resp.status_code, resp.json()["code"]) == (404, "report_not_found")

    @pytest.mark.parametrize("body", [{"source": CODE}, {"source": CODE, "fights": [1, 2]}])
    def test_more_than_one_pull_needs_sign_in(self, h, body):
        h.wcl.readable["app"] = {CODE}
        resp = h.actor().post("/v1/reports", json=body)
        assert (resp.status_code, resp.json()["code"]) == (401, "not_signed_in")
        assert h.backend.rows == {}

    def test_a_visitor_still_needs_the_csrf_header_and_the_web_origin(self, h):
        h.wcl.readable["app"] = {CODE}
        visitor = h.actor()
        resp = visitor.post("/v1/reports", csrf=False, json={"source": CODE, "fights": [1]})
        assert (resp.status_code, resp.json()["code"]) == (403, "csrf_failed")
        foreign = visitor.post(
            "/v1/reports", json={"source": CODE, "fights": [1]}, headers={"Origin": "https://evil.example"}
        )
        assert (foreign.status_code, foreign.json()["code"]) == (403, "csrf_failed")
        assert h.backend.rows == {}

    def test_a_loaded_pull_is_ready_for_a_visitor(self, h):
        h.wcl.readable["app"] = {CODE}
        h.ingest_offline()
        h.process_offline()
        resp = h.actor().post("/v1/reports", json={"source": CODE, "fights": [1]})
        assert (resp.status_code, resp.json()) == (200, {"ready": True, "job": None})

    def test_a_visitor_follows_their_job_and_cannot_cancel_it(self, h):
        h.wcl.readable["app"] = {CODE}
        visitor = h.actor()
        job_id = visitor.post("/v1/reports", json={"source": CODE, "fights": [1]}).json()["job"]["id"]
        got = visitor.get(f"/v1/jobs/{job_id}")
        assert (got.status_code, got.json()["can_cancel"], got.json()["points_spent"]) == (200, False, None)
        assert visitor.post(f"/v1/jobs/{job_id}/cancel").status_code == 401
        assert h.backend.rows[job_id].state is JobState.QUEUED

    def test_a_signed_in_user_follows_a_visitors_job_and_cannot_cancel_it(self, h):
        h.wcl.readable["app"] = {CODE}
        job_id = h.actor().post("/v1/reports", json={"source": CODE, "fights": [1]}).json()["job"]["id"]
        jaina = h.actor("Jaina")
        again = jaina.post("/v1/reports", json={"source": CODE, "fights": [1]})
        assert (again.status_code, again.json()["job"]["id"]) == (200, job_id)  # one job per pull
        assert again.json()["job"]["can_cancel"] is False
        denied = jaina.post(f"/v1/jobs/{job_id}/cancel")
        assert (denied.status_code, denied.json()["code"]) == (403, "not_your_job")

    def test_a_visitor_follows_a_signed_in_users_job_on_a_public_report(self, h):
        h.wcl.readable["app"] = {CODE}
        job_id = h.actor("Jaina").post("/v1/reports", json={"source": CODE, "fights": [1]}).json()["job"]["id"]
        visitor = h.actor()
        again = visitor.post("/v1/reports", json={"source": CODE, "fights": [1]})
        assert (again.status_code, again.json()["job"]["id"]) == (200, job_id)
        assert (again.json()["job"]["can_cancel"], again.json()["job"]["points_spent"]) == (False, None)
        assert visitor.get(f"/v1/jobs/{job_id}").status_code == 200

    def test_a_visitor_cannot_follow_a_job_on_a_private_report(self, h):
        h.wcl.readable[h.token_of("Jaina")] = {CODE}
        job_id = h.actor("Jaina").post("/v1/reports", json={"source": CODE, "fights": [1]}).json()["job"]["id"]
        for url in (f"/v1/jobs/{job_id}", f"/v1/jobs/{job_id}/events"):
            resp = h.actor().get(url)
            assert (resp.status_code, resp.json()["code"]) == (404, "job_not_found")
        resp = h.actor().post("/v1/reports", json={"source": CODE, "fights": [1]})
        assert (resp.status_code, resp.json()["code"]) == (404, "report_not_found")

    def test_a_visitor_owns_no_job_nobody_requested(self, h):
        h.wcl.readable["app"] = {CODE}
        background = asyncio.run(h.queue.enqueue(IngestReport(code=CODE, fights=[3])))
        assert background.job.requested_by is None
        resp = h.actor().get(f"/v1/jobs/{background.job.id}")
        assert (resp.status_code, resp.json()["can_cancel"]) == (200, False)

    def test_a_visitors_job_streams_to_the_end(self, h):
        h.wcl.readable["app"] = {CODE}
        visitor = h.actor()
        job = visitor.post("/v1/reports", json={"source": CODE, "fights": [1]}).json()["job"]
        worker = h.run_worker()
        with visitor.client.stream("GET", f"/v1/jobs/{job['id']}/events") as resp:
            assert resp.status_code == 200
            text = "".join(resp.iter_text())
        worker.join(timeout=60)
        names = [e[1] for e in sse_events(text)]
        assert names[0] == "job.state" and names[-1] == "job.done"
        assert "fake-access" not in json.dumps(h.backend.rows[job["id"]].spec)

    def test_a_missing_job_is_404_for_a_visitor(self, h):
        resp = h.actor().get("/v1/jobs/x")
        assert (resp.status_code, resp.json()["code"]) == (404, "job_not_found")


class TestIngestRoutes:
    def test_signed_out_cancel_is_401(self, h):
        assert h.actor().post("/v1/jobs/x/cancel").status_code == 401

    def test_cannot_ingest_a_report_the_user_cannot_read(self, h):
        resp = h.actor("Jaina").post("/v1/reports", json={"source": CODE})
        assert (resp.status_code, resp.json()["code"]) == (404, "report_not_found")
        assert h.backend.rows == {}

    @pytest.mark.parametrize(
        "source",
        ["", "not a code!", "https://evil.example/reports/abc123", "https://www.warcraftlogs.com/guild/1", "../x"],
    )
    def test_bad_source(self, h, source):
        resp = h.actor("Jaina").post("/v1/reports", json={"source": source})
        assert resp.status_code in (400, 422)

    def test_start_returns_202_then_the_same_job_with_200(self, h):
        jaina = h.actor("Jaina")
        h.wcl.readable[h.token_of("Jaina")] = {CODE}
        first = jaina.post("/v1/reports", json={"source": f"https://www.warcraftlogs.com/reports/{CODE}#fight=1"})
        assert first.status_code == 202, first.text
        job = first.json()["job"]
        assert (job["report_code"], job["state"], job["error"]) == (CODE, "queued", None)
        row = h.backend.rows[job["id"]]
        assert (row.requested_by, row.auth_kind, row.spec["fights"]) == (jaina.user.id, "user", [1])
        assert "fake-access" not in json.dumps(row.spec)  # a user ID, never a token
        again = jaina.post("/v1/reports", json={"source": CODE, "fights": [1]})
        assert (again.status_code, again.json()["job"]["id"]) == (200, job["id"])

    def test_a_user_without_a_wcl_token_ingests_with_app_auth(self, h):
        jaina = h.actor("Jaina", tokens=False)
        h.wcl.readable["app"] = {CODE}
        job = jaina.post("/v1/reports", json={"source": CODE}).json()["job"]
        assert h.backend.rows[job["id"]].auth_kind == "app"

    def test_a_second_visitor_opening_a_loading_pull_follows_the_job_and_cannot_cancel_it(self, h):
        h.wcl.readable["app"] = {CODE}
        first = h.actor("Jaina").post("/v1/reports", json={"source": CODE, "fights": [1]})
        assert first.status_code == 202
        assert first.json()["job"]["can_cancel"] is True
        thrall = h.actor("Thrall")
        second = thrall.post("/v1/reports", json={"source": CODE, "fights": [1]})
        assert second.status_code == 200 and second.json()["ready"] is False
        followed = second.json()["job"]
        assert followed["id"] == first.json()["job"]["id"]
        assert followed["can_cancel"] is False and followed["points_spent"] is None
        assert thrall.get(f"/v1/jobs/{followed['id']}").status_code == 200
        denied = thrall.post(f"/v1/jobs/{followed['id']}/cancel")
        assert (denied.status_code, denied.json()["code"]) == (403, "not_your_job")
        assert h.backend.rows[followed["id"]].state is JobState.QUEUED

    def test_an_ingest_being_cancelled_is_not_followed(self, h):
        h.wcl.readable["app"] = {CODE}
        jaina = h.actor("Jaina")
        whole = jaina.post("/v1/reports", json={"source": CODE}).json()["job"]
        asyncio.run(h.queue.store.begin(whole["id"]))
        assert jaina.post(f"/v1/jobs/{whole['id']}/cancel").json()["cancel_requested"] is True
        resp = h.actor("Thrall").post("/v1/reports", json={"source": CODE, "fights": [1]})
        assert resp.status_code == 202
        assert resp.json()["job"]["id"] != whole["id"]

    def test_a_pull_that_is_loaded_is_ready_with_no_job(self, h):
        h.wcl.readable["app"] = {CODE}
        h.ingest_offline()
        h.process_offline()
        resp = h.actor("Jaina").post("/v1/reports", json={"source": CODE, "fights": [1]})
        assert (resp.status_code, resp.json()) == (200, {"ready": True, "job": None})
        assert h.backend.rows == {}
        whole = h.actor("Jaina").post("/v1/reports", json={"source": CODE})  # a whole report is never ready
        assert whole.status_code == 202 and whole.json()["ready"] is False

    def test_ready_reads_the_reports_pulls_once_for_several_fights(self, h, monkeypatch):
        h.wcl.readable["app"] = {CODE}
        h.ingest_offline()
        h.process_offline()
        blobs = h.app.state.ctx.data.store.blobs
        reads: list[str] = []
        real_get = blobs.get

        def counting(key):
            if key.endswith("/pulls.json"):
                reads.append(key)
            return real_get(key)

        monkeypatch.setattr(blobs, "get", counting)
        resp = h.actor("Jaina").post("/v1/reports", json={"source": CODE, "fights": [1, 2]})
        assert (resp.status_code, resp.json()) == (200, {"ready": True, "job": None})
        assert len(reads) == 1

    def test_a_pull_whose_records_are_from_older_inputs_is_not_ready(self, h, monkeypatch):
        from khadbot.encounter import digest

        h.wcl.readable["app"] = {CODE}
        h.ingest_offline()
        h.process_offline()
        monkeypatch.setattr(digest, "RECORDS_VERSION", digest.RECORDS_VERSION + 1)
        resp = h.actor("Jaina").post("/v1/reports", json={"source": CODE, "fights": [1]})
        assert resp.status_code == 202 and resp.json()["ready"] is False
        h.process_offline()  # the records rebuilt under the new version
        resp = h.actor("Jaina").post("/v1/reports", json={"source": CODE, "fights": [1]})
        assert resp.json() == {"ready": True, "job": None}

    def test_a_job_shows_its_pulls_before_they_report(self, h):
        h.wcl.readable["app"] = {CODE}
        job = h.actor("Jaina").post("/v1/reports", json={"source": CODE, "fights": [2]}).json()["job"]
        (pull,) = job["pulls"]
        assert (pull["pull_key"], pull["fight"]) == (f"{CODE}:2", 2)
        assert [(s["name"], s["state"]) for s in pull["steps"]] == [
            ("download", "waiting"),
            ("prepare", "waiting"),
            ("analyse", "waiting"),
        ]

    def test_other_users_and_missing_jobs_are_404(self, h):
        h.wcl.readable["app"] = {CODE}
        jaina, thrall = h.actor("Jaina"), h.actor("Thrall")
        job_id = jaina.post("/v1/reports", json={"source": CODE}).json()["job"]["id"]
        for call in (
            lambda a, i: a.get(f"/v1/jobs/{i}"),
            lambda a, i: a.get(f"/v1/jobs/{i}/events"),
            lambda a, i: a.post(f"/v1/jobs/{i}/cancel"),
        ):
            resp = call(jaina, "missing")
            assert (resp.status_code, resp.json()["code"]) == (404, "job_not_found")
        assert h.backend.rows[job_id].state is JobState.QUEUED
        assert thrall.post(f"/v1/jobs/{job_id}/cancel").status_code == 403  # a reader may follow it, not stop it
        assert h.backend.rows[job_id].state is JobState.QUEUED  # Thrall's cancel did nothing

    def test_a_user_who_cannot_read_the_report_cannot_follow_its_job(self, h):
        h.wcl.readable[h.token_of("Jaina")] = {CODE}
        job_id = h.actor("Jaina").post("/v1/reports", json={"source": CODE}).json()["job"]["id"]
        for url in (f"/v1/jobs/{job_id}", f"/v1/jobs/{job_id}/events"):
            assert h.actor("Thrall").get(url).json()["code"] == "job_not_found"

    def test_process_jobs_are_not_exposed(self, h):
        h.wcl.readable["app"] = {CODE}
        jaina = h.actor("Jaina")
        job = jaina.post("/v1/reports", json={"source": CODE}).json()["job"]
        child = asyncio.run(h.queue.enqueue(ProcessPull(pull_key=f"{CODE}:1"), parent=h.backend.rows[job["id"]]))
        assert jaina.get(f"/v1/jobs/{child.job.id}").status_code == 404

    def test_losing_access_to_the_report_hides_its_job(self, h):
        jaina = h.actor("Jaina")
        h.wcl.readable[h.token_of("Jaina")] = {CODE}
        job_id = jaina.post("/v1/reports", json={"source": CODE}).json()["job"]["id"]
        h.wcl.readable.clear()
        h.clock.advance(hours=2)  # past the cached answer
        for url in (f"/v1/jobs/{job_id}", f"/v1/jobs/{job_id}/events"):
            assert jaina.get(url).json()["code"] == "job_not_found"

    def test_cancel_drops_a_queued_job(self, h):
        h.wcl.readable["app"] = {CODE}
        jaina = h.actor("Jaina")
        job_id = jaina.post("/v1/reports", json={"source": CODE}).json()["job"]["id"]
        resp = jaina.post(f"/v1/jobs/{job_id}/cancel")
        assert (resp.status_code, resp.json()["state"]) == (200, "cancelled")
        assert jaina.get(f"/v1/jobs/{job_id}").json()["state"] == "cancelled"

    def test_ingest_end_to_end_over_server_sent_events(self, h):
        jaina = h.actor("Jaina")
        h.wcl.readable[h.token_of("Jaina")] = {CODE}
        job = jaina.post("/v1/reports", json={"source": CODE}).json()["job"]
        worker = h.run_worker()
        with jaina.client.stream("GET", f"/v1/jobs/{job['id']}/events") as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            text = "".join(resp.iter_text())
        worker.join(timeout=60)
        events = sse_events(text)
        ids = [e[0] for e in events]
        names = [e[1] for e in events]
        assert ids == sorted(set(ids))  # increasing within the connection
        assert names[0] == "job.state"
        assert names[-1] == "job.done"
        assert "error" not in names
        final = events[-1][2]
        assert (final["state"], final["pct"], final["report_code"]) == ("done", 100.0, CODE)
        assert {p["pull_key"] for p in final["pulls"]} == {f"{CODE}:1", f"{CODE}:2"}
        assert all(s["state"] == "done" for p in final["pulls"] for s in p["steps"])
        got = jaina.get(f"/v1/jobs/{job['id']}").json()
        assert got["state"] == "done" and got["error"] is None
        night = jaina.get(f"/v1/reports/{CODE}/night")  # the ingested report is readable now
        assert night.status_code == 200 and night.json()["sections"]

    def test_a_stream_closes_at_the_keepalive_once_the_caller_loses_access(self, h, monkeypatch):
        monkeypatch.setenv("KHADBOT_SSE_KEEPALIVE_S", "0.05")
        jaina = h.actor("Jaina")
        h.wcl.readable[h.token_of("Jaina")] = {CODE}  # private to Jaina; the job stays queued (no worker)
        job = jaina.post("/v1/reports", json={"source": CODE}).json()["job"]
        asks, reads = len(h.wcl.report_checks), []
        cached = h.store.get_access

        def get_access(user_id, code):  # the third read finds the report gone from her account
            reads.append(code)
            if len(reads) >= 3:
                return AccessRecord(readable=False, via=None, checked_at=h.clock())
            return cached(user_id, code)

        monkeypatch.setattr(h.store, "get_access", get_access)
        text = jaina.get(f"/v1/jobs/{job['id']}/events").text  # opening, then one keepalive per read
        assert [e[1] for e in sse_events(text)] == ["job.state"]  # it closed with no further event
        assert text.count(": keepalive") == 1 and len(reads) == 3
        assert len(h.wcl.report_checks) == asks  # every check answered from the cached record
        assert jaina.get(f"/v1/jobs/{job['id']}/events").json()["code"] == "job_not_found"

    def test_a_finished_job_streams_its_state_and_closes(self, h):
        jaina = h.actor("Jaina")
        h.wcl.readable[h.token_of("Jaina")] = {CODE}
        job = jaina.post("/v1/reports", json={"source": CODE}).json()["job"]
        h.run_worker().join(timeout=60)
        text = jaina.get(f"/v1/jobs/{job['id']}/events").text  # a reconnect after the end: current state, no replay
        assert [e[1] for e in sse_events(text)] == ["job.state", "job.done"]

    def test_open_streams_are_capped_and_counted_down_when_they_close(self, h, monkeypatch):
        jaina = h.actor("Jaina")
        h.wcl.readable[h.token_of("Jaina")] = {CODE}
        job = jaina.post("/v1/reports", json={"source": CODE}).json()["job"]
        h.run_worker().join(timeout=60)
        monkeypatch.setenv("KHADBOT_SSE_MAX_STREAMS", "3")
        h.app.state.job_streams = 3  # three streams are open in this process
        refused = jaina.get(f"/v1/jobs/{job['id']}/events")
        assert refused.status_code == 503 and refused.json()["code"] == "too_many_streams"
        assert jaina.get(f"/v1/jobs/{job['id']}").status_code == 200  # the job itself can still be read
        h.app.state.job_streams = 2
        assert jaina.get(f"/v1/jobs/{job['id']}/events").status_code == 200
        assert h.app.state.job_streams == 2  # the stream that just ran to its end was counted and released

    def test_a_failed_job_ends_with_a_typed_error_event(self, h):
        jaina = h.actor("Jaina")
        h.wcl.readable[h.token_of("Jaina")] = {"NOPAGES"}
        # An offline ingest of a report with no cached pages fails with not_in_cache.
        enq = asyncio.run(h.queue.enqueue(IngestReport(code="NOPAGES", offline=True), requested_by=jaina.user.id))
        h.run_worker().join(timeout=60)
        assert h.backend.rows[enq.job.id].state is JobState.FAILED
        events = sse_events(jaina.get(f"/v1/jobs/{enq.job.id}/events").text)
        assert [e[1] for e in events] == ["job.state", "error"]
        assert events[-1][2]["code"] == "not_in_cache"


class TestHostedApp:
    def test_jobs_need_auth(self, tmp_path):
        with pytest.raises(ValueError, match="hosted API"):
            build_app(data_dir=tmp_path, jobs=object())  # type: ignore[arg-type]

    def test_the_contract_holds_every_hosted_route(self):
        from khadbot.api.app import hosted_documentation_app

        paths = hosted_documentation_app().openapi()["paths"]
        assert set(paths["/v1/reports"]) == {"get", "post"}
        assert {"/v1/jobs/{job_id}", "/v1/jobs/{job_id}/events", "/v1/jobs/{job_id}/cancel", "/v1/me"} <= set(paths)

    def test_without_sign_in_there_are_no_job_routes(self, tmp_path):
        client = TestClient(build_app(data_dir=tmp_path))
        assert client.post("/v1/reports", json={"source": CODE}).status_code == 405
        assert client.get("/v1/jobs/x").status_code == 404
