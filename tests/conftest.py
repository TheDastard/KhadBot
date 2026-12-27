"""
tests/conftest.py

Shared pytest fixtures available to all test modules.
Fixtures here are automatically discovered by pytest — no imports needed.

Fixture groups:
  - CLI console              — used by the CLI tests
  - Encounter datasets       — used by the API, read-model and hosted read-model tests
"""

import io
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from dotenv import find_dotenv, load_dotenv
from rich.console import Console

# The test run's one load of .env, as main() does for the app: settings tests rely on (and, from a worktree, the main
# checkout's .env, found by walking up) reach every test. Variables already in the environment, CI's included, win.
load_dotenv(find_dotenv())

# ---------------------------------------------------------------------------
# CLI console fixture
# ---------------------------------------------------------------------------
# Shared across the CLI tests under tests/unit/cli/.


@pytest.fixture(scope="session", autouse=True)
def mock_cli_console() -> Console:
    """
    Stub cli.console with a StringIO-backed Console so Rich never touches
    the real terminal during any CLI test.

    Session-scoped because sys.modules entries persist for the entire test
    run — re-registering per test would have no effect once cli.console is
    already cached after the first import.

    autouse=True means every test benefits from this automatically; tests
    that want to inspect console output can request the fixture directly
    and read from its underlying StringIO buffer.
    """
    buf = io.StringIO()
    test_console = Console(file=buf, force_terminal=False, width=120)

    mock_module = MagicMock()
    mock_module.console = test_console
    sys.modules["cli.console"] = mock_module

    yield test_console


@pytest.fixture(autouse=True)
def forget_wcl_token_refusals():
    """
    WarcraftLogsClient remembers refused app credentials process-wide; forget them around every test, so one test's
    mocked refusal never makes another's token request fail without being sent.
    """
    from khadbot.wcl.client import forget_token_refusals

    forget_token_refusals()
    yield
    forget_token_refusals()


# ---------------------------------------------------------------------------
# Role-scripted fake LLMs
# ---------------------------------------------------------------------------
# Used by encounter-mode tests: each role ("analyst", "conversation") gets its
# own scripted model, and khadbot.llm_factory.get_llm is patched to hand them out.


@pytest.fixture
def role_fakes(monkeypatch) -> dict:
    """Mutable ``{role: model}`` dict; get_llm(role=...) looks the model up at call time."""
    fakes: dict = {}
    monkeypatch.setattr("khadbot.llm_factory.get_llm", lambda provider=None, *, role=None: fakes[role])
    return fakes


# ---------------------------------------------------------------------------
# Opt-in markers: perf (timing budgets) and eval (golden questions on real models)
# ---------------------------------------------------------------------------

OPT_IN_MARKERS = ("perf", "eval")


def pytest_collection_modifyitems(config, items):
    """Skip tests carrying an opt-in marker (OPT_IN_MARKERS) unless the run selected it with -m."""
    selected = config.getoption("-m") or ""
    for marker in OPT_IN_MARKERS:
        if marker in selected:
            continue
        skip = pytest.mark.skip(reason=f"{marker} test; run with -m {marker}")
        for item in items:
            if marker in item.keywords:
                item.add_marker(skip)


# ---------------------------------------------------------------------------
# Golden files
# ---------------------------------------------------------------------------


def pytest_addoption(parser):
    parser.addoption(
        "--update-goldens",
        action="store_true",
        default=False,
        help="Rewrite golden files under tests/golden instead of comparing against them",
    )


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config):
    """Run serially when rewriting goldens, so `-n auto` from the mise tasks can't interleave the rewrites.

    Runs before pytest-xdist's own hook (a conftest's tryfirst hook is called before a plugin's), which then sees
    zero workers and turns distribution off.
    """
    import os

    if config.getoption("--update-goldens") or os.environ.get("UPDATE_GOLDEN"):
        if hasattr(config.option, "numprocesses"):
            config.option.numprocesses = 0


@pytest.fixture
def update_goldens(request) -> bool:
    """True when goldens should be rewritten (--update-goldens, or UPDATE_GOLDEN=1 for older tests)."""
    import os

    return bool(request.config.getoption("--update-goldens") or os.environ.get("UPDATE_GOLDEN"))


# ---------------------------------------------------------------------------
# Encounter datasets
# ---------------------------------------------------------------------------
# Ingested data directories served by the dashboard API (tests/helpers/api/datasets.py), built once per run:
# ``synth`` always, ``real`` when the recorded fixtures' Git LFS pages are pulled. Shared across:
#   tests/unit/api/
#   tests/unit/db/test_read_models.py
#   tests/integration/hosted/test_read_models_pg.py


@pytest.fixture(scope="session")
def synth_dataset(tmp_path_factory):
    from helpers.api.datasets import build_synth

    return build_synth(tmp_path_factory.mktemp("api_synth"))


@pytest.fixture(scope="session")
def real_events(tmp_path_factory) -> Path:
    """
    Every recorded fixture pull ingested through WCL replay into a ``LocalBlobStore``: a directory holding
    ``events/``, built once per run for all xdist workers (tests/helpers/shared.py). Read-only: copy ``events/``
    before writing.
    """
    from helpers.encounter.real_fixtures import REAL_REPORTS
    from helpers.shared import shared_build
    from helpers.storage.data_dir import ingest_fixture_data_dir

    if not REAL_REPORTS:
        pytest.skip("real WCL fixtures not pulled from Git LFS")
    return shared_build(tmp_path_factory, "real_events", ingest_fixture_data_dir)


@pytest.fixture(scope="session")
def real_records(tmp_path_factory, real_events) -> Path:
    """
    ``real_events`` with every pull digested: a directory holding ``events/``, ``annotated/`` and ``records/``, built
    once per run for all xdist workers. Read-only: copy what a test writes to.
    """
    from helpers.api.datasets import digest_real
    from helpers.shared import shared_build

    return shared_build(tmp_path_factory, "real_records", lambda root: digest_real(root, real_events))


@pytest.fixture(scope="session")
def real_dataset(tmp_path_factory, real_records):
    from helpers.api.datasets import build_real

    return build_real(tmp_path_factory.mktemp("api_real"), real_records)


@pytest.fixture(params=["synth", "real"])
def dataset(request):
    """Each test that takes ``dataset`` runs once per dataset."""
    return request.getfixturevalue(f"{request.param}_dataset")
