"""
tests/unit/api/test_features.py

``GET /v1/health`` says what the API offers: one ``features`` flag per optional area, each true only when that
area's routes are mounted. Checked for the hosted API with the sign-in and job routers mounted, for a partial deploy
and for the app the unit tests build without sign-in (optional routes answer as unknown routes); each flag is
compared with whether its routes answer.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from helpers.api.hosted import Harness, build_harness
from helpers.jobs.budget import FakeReader, MovableClock, budget_config
from helpers.jobs.memory_backends import MemoryBudgetBackend

from khadbot.api import create_app
from khadbot.api.schemas import Features
from khadbot.auth.routes import current_user, optional_user
from khadbot.auth.store import User
from khadbot.config import AuthConfig
from khadbot.jobs.budget_store import BudgetManager

ALL_OFF = {
    "sign_in": False,
    "ingest_jobs": False,
    "live_watch": False,
    "budget": False,
    "reviews": False,
    "chat": False,
    "report_lookup": False,
    "raid_search": False,
}

# One request per flag whose route is mounted exactly when the flag is true. A route that is not mounted answers with
# the framework's own 404 (``{"detail": "Not Found"}``); a mounted one answers with the API's ``{code, message}`` body
# or a non-404 status.
PROBES = {
    "sign_in": ("GET", "/v1/me"),
    "ingest_jobs": ("GET", "/v1/jobs/nope"),
    "live_watch": ("GET", "/v1/reports/ABC123/watch"),
    "budget": ("GET", "/v1/budget"),
    "reviews": ("GET", "/v1/reports/ABC123/pulls/1/review"),
    "report_lookup": ("GET", "/v1/lookup/report"),
    "raid_search": ("GET", "/v1/search/guild?url=not-a-guild"),  # 400 before any WCL request
}


def answers(client: TestClient, method: str, path: str) -> bool:
    resp = client.request(method, path)
    return not (resp.status_code == 404 and resp.json() == {"detail": "Not Found"})


@pytest.fixture
def h(tmp_path, service, wcl, auth_store, clock) -> Harness:
    harness = build_harness(tmp_path, service, wcl, auth_store, clock)
    harness.app.state.budget = BudgetManager(
        MemoryBudgetBackend(), budget_config(), clock=MovableClock(), reader=FakeReader()
    )
    return harness


class FakeAuth:
    """Stands in for ``AuthService``: sign-in mounted without a jobs router."""

    config = AuthConfig()


class TestWithoutSignIn:
    """The app the API's unit tests build without ``auth``: the read routes only, and no CORS."""

    def test_reports_every_feature_off(self, tmp_path):
        body = TestClient(create_app(data_dir=tmp_path)).get("/v1/health").json()
        assert body == {"status": "ok", "api_version": body["api_version"], "features": ALL_OFF}

    def test_dataset_apps_offer_no_optional_area(self, client):
        assert client.get("/v1/health").json()["features"] == ALL_OFF

    @pytest.mark.parametrize("flag", PROBES)
    def test_optional_routes_answer_404_like_unknown_routes(self, tmp_path, flag):
        client = TestClient(create_app(data_dir=tmp_path))
        method, path = PROBES[flag]
        assert client.request(method, path).json() == {"detail": "Not Found"}
        assert client.get("/v1/no-such-route").json() == {"detail": "Not Found"}

    def test_lists_no_reports(self, tmp_path):
        assert TestClient(create_app(data_dir=tmp_path)).get("/v1/reports").json()["total"] == 0

    def test_allows_no_cross_origin_reads(self, tmp_path):
        resp = TestClient(create_app(data_dir=tmp_path)).get("/v1/health", headers={"Origin": "http://localhost:3000"})
        assert "access-control-allow-origin" not in resp.headers


class TestHostedMode:
    def test_reports_hosted_mode_with_what_is_mounted(self, h):
        body = h.actor().get("/v1/health").json()
        assert body["features"] == {
            **ALL_OFF,
            "sign_in": True,
            "ingest_jobs": True,
            "live_watch": True,
            "reviews": True,
            "budget": True,
            "report_lookup": True,
            "raid_search": True,
        }

    @pytest.mark.parametrize("flag", PROBES)
    def test_every_flag_matches_whether_its_routes_answer(self, h, flag):
        visitor = h.actor()
        flags = visitor.get("/v1/health").json()["features"]
        method, path = PROBES[flag]
        assert flags[flag] is True
        assert answers(visitor.client, method, path) is flags[flag]

    def test_health_is_open_to_visitors(self, h):
        assert h.actor().get("/v1/health").status_code == 200


class TestPartialDeploy:
    def test_sign_in_without_a_job_queue_reports_no_ingest_jobs(self, tmp_path):
        user = User(id="u1", wcl_user_id=42, name="Tester")
        app = create_app(data_dir=tmp_path, auth=FakeAuth())  # type: ignore[arg-type]
        app.dependency_overrides[optional_user] = lambda: user
        app.dependency_overrides[current_user] = lambda: user
        client = TestClient(app)
        body = client.get("/v1/health").json()
        assert body["features"] == {
            **ALL_OFF,
            "sign_in": True,
            "budget": True,
            "report_lookup": True,
            "raid_search": True,
        }
        assert answers(client, *PROBES["ingest_jobs"]) is False  # jobs not mounted: flag and route agree

    def test_live_watch_needs_the_job_queue_like_its_routes(self, tmp_path):
        app = create_app(data_dir=tmp_path, auth=FakeAuth())  # type: ignore[arg-type]
        client = TestClient(app)
        assert client.get("/v1/health").json()["features"]["live_watch"] is False
        assert answers(client, *PROBES["live_watch"]) is False


class TestBuilding:
    @pytest.mark.parametrize("extra", ["jobs", "reports", "budget"])
    def test_hosted_services_without_sign_in_are_refused(self, tmp_path, extra):
        with pytest.raises(ValueError, match="pass auth with them"):
            create_app(data_dir=tmp_path, **{extra: object()})  # type: ignore[arg-type]

    def test_the_documentation_app_is_hosted(self, tmp_path):
        from khadbot.api.app import hosted_documentation_app

        body = TestClient(hosted_documentation_app(tmp_path)).get("/v1/health").json()
        assert body["features"] == {
            **ALL_OFF,
            "sign_in": True,
            "ingest_jobs": True,
            "live_watch": True,
            "reviews": True,
            "budget": True,
            "report_lookup": True,
            "raid_search": True,
        }


def test_features_model_has_one_flag_per_area():
    assert set(Features().model_dump()) == set(ALL_OFF)
