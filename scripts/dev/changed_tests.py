"""
scripts/dev/changed_tests.py

Run the unit tests the current changes affect: ``mise run test:changed``.

pytest-testmon records the code each test executes in ``.testmondata`` and selects the tests whose code changed since
they last ran. Three things it can't see are added on top of its selection:

- **Shared fixtures.** A session- or module-scoped fixture runs once, so testmon links the code that builds it only to
  the test that happened to trigger it. When a selected test uses such a fixture, every other test that uses the same
  one is selected too.
- **Files that aren't Python**, and Python that tests run in a subprocess. ``changed_tests.yaml`` maps paths changed
  since ``main`` (committed or not) to the tests that read them; a file that is not Python and matches no rule runs
  the whole suite.
- **Repo-wide checks**, listed under ``always`` in the same file, which run every time.

A checkout with no ``.testmondata`` starts from a copy of the main checkout's; with none there either, the first run
is the whole suite. ``--full`` runs everything and records it again.

This is for quick feedback while working. ``mise run check`` stays the gate: the tests that need the recorded WCL
fixtures skip in CI, so only a full local run proves them.

The module is also the pytest plugin that lists what a run collected (``-p changed_tests``, with ``ITEMS_ENV`` set).

Usage: ``changed_tests.py [--base REF] [--list | --full] [pytest options]``
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import yaml
from check_commit_msg import path_matches

ROOT = Path(__file__).resolve().parents[2]
RULES = Path(__file__).with_name("changed_tests.yaml")
DATA_FILE = ".testmondata"
SUITE = "tests/unit"

# Where the plugin writes what a collection found: ``{node ID: [keys of the shared fixtures it uses]}``.
ITEMS_ENV = "KHADBOT_CHANGED_TESTS_ITEMS"
# Tests per xdist worker worth starting one for; a handful of tests runs in this process.
TESTS_PER_WORKER = 8

Items = dict[str, list[str]]


# ---------------------------------------------------------------------------
# Pytest plugin
# ---------------------------------------------------------------------------


def pytest_collection_finish(session) -> None:
    """Write each collected test and its shared fixtures to the file ``ITEMS_ENV`` names."""
    out = os.environ.get(ITEMS_ENV)
    if out:
        items = {item.nodeid: _shared_fixtures(item) for item in session.items}
        Path(out).write_text(json.dumps(items), encoding="utf-8")


def _shared_fixtures(item) -> list[str]:
    """Keys of the repo's own fixtures that ``item`` shares with other tests, direct or through another fixture.

    A session fixture is one instance for the run; a module or class fixture is one per test file at most, so its key
    names the file.
    """
    keys = []
    info = getattr(item, "_fixtureinfo", None)  # absent on items that aren't functions
    for name, defs in (info.name2fixturedefs if info else {}).items():
        definition = defs[-1]
        if definition.scope == "function" or not definition.baseid.startswith("tests"):
            continue
        where = item.nodeid.split("::")[0] if definition.scope in ("module", "class") else "session"
        keys.append(f"{definition.baseid}:{name}@{where}")
    return keys


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------


class RulesError(Exception):
    """``changed_tests.yaml`` is not a valid rules file."""


@dataclass(frozen=True)
class Rule:
    """The tests to run when a file matching ``paths`` changes; ``None`` means the whole suite."""

    paths: tuple[str, ...]
    tests: tuple[str, ...] | None


@dataclass(frozen=True)
class Rules:
    always: tuple[str, ...]
    rules: tuple[Rule, ...]

    def tests_for(self, path: str) -> tuple[str, ...] | None:
        """The test paths a change to ``path`` adds, or ``None`` for the whole suite. The first matching rule wins."""
        for rule in self.rules:
            if path_matches(path, rule.paths):
                return rule.tests
        return () if path.endswith(".py") else None


def load_rules(path: Path = RULES) -> Rules:
    """Load and validate the rules file.

    Raises:
        RulesError: A key is missing, unknown or of the wrong type.
    """
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != {"always", "rules"} or not isinstance(data["rules"], list):
        raise RulesError(f"{path.name}: expected the top-level keys 'always' and 'rules'")
    rules = []
    for i, raw in enumerate(data["rules"], 1):
        if not isinstance(raw, dict) or set(raw) != {"paths", "tests"}:
            raise RulesError(f"{path.name}: rule {i} needs exactly 'paths' and 'tests'")
        tests = None if raw["tests"] == "all" else _strings(raw["tests"], f"{path.name}: rule {i} 'tests'")
        rules.append(Rule(_strings(raw["paths"], f"{path.name}: rule {i} 'paths'"), tests))
    return Rules(_strings(data["always"], f"{path.name}: 'always'"), tuple(rules))


def _strings(value: object, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise RulesError(f"{where} must be a list of strings")
    return tuple(value)


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------


def expand_shared(selected: Iterable[str], items: Items) -> set[str]:
    """``selected`` plus every test that shares a fixture with one of them.

    A fixture every test uses (an autouse one in the root conftest) links nothing, so it is ignored.
    """
    selected = set(selected)
    counts: dict[str, int] = {}
    for keys in items.values():
        for key in keys:
            counts[key] = counts.get(key, 0) + 1
    used = {key for test in selected for key in items.get(test, ()) if counts[key] < len(items)}
    return selected | {test for test, keys in items.items() if used.intersection(keys)}


def under(items: Iterable[str], paths: Iterable[str]) -> set[str]:
    """The tests in the given test files or folders."""
    prefixes = tuple(p.rstrip("/") for p in paths)
    return {t for t in items if any(t == p or t.startswith((f"{p}::", f"{p}/")) for p in prefixes)}


def select(affected: Iterable[str], items: Items, changed: Iterable[str], rules: Rules) -> tuple[set[str], list[str]]:
    """The tests to run, and the changed files that ask for the whole suite.

    Args:
        affected: What testmon selected.
        items: Every test of the suite with its shared fixtures.
        changed: Repo-relative paths changed since the base.
        rules: The rules file.
    """
    chosen = under(items, rules.always)
    whole = []
    for path in changed:
        tests = rules.tests_for(path)
        if tests is None:
            whole.append(path)
        else:
            chosen |= under(items, tests)
    if whole:
        return set(items), whole
    # A rule's tests come from the files that read the data, so only testmon's need their fixtures' other users.
    return chosen | expand_shared(set(affected) & set(items), items), []


# ---------------------------------------------------------------------------
# Git and testmon's data file
# ---------------------------------------------------------------------------


def _git(*args: str, root: Path = ROOT) -> str:
    # git sets GIT_DIR and the like for hooks and `rebase --exec`, and they override -C: without this, a command meant
    # for ``root`` would run on the repository that started us.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True, encoding="utf-8", env=env
    ).stdout


def default_base(root: Path = ROOT) -> str:
    """``origin/main``, or the local ``main`` in a clone without that remote branch."""
    refs = _git("for-each-ref", "--format=%(refname)", "refs/remotes/origin/main", "refs/heads/main", root=root).split()
    return "refs/remotes/origin/main" if "refs/remotes/origin/main" in refs else "refs/heads/main"


def changed_files(base: str, root: Path = ROOT) -> list[str]:
    """Files that differ from where this branch left ``base``: committed, staged, unstaged and untracked."""
    fork = _git("merge-base", base, "HEAD", root=root).strip()
    # --no-renames lists a moved file under both names, so a rule for either applies.
    diff = _git("diff", "--name-only", "--no-renames", "-z", fork, root=root)
    new = _git("ls-files", "--others", "--exclude-standard", "-z", root=root)
    return sorted({p for p in (diff + new).split("\0") if p})


def seed_data(root: Path = ROOT) -> bool:
    """Make sure ``root`` has testmon data, copying the main checkout's if need be. False when there is none."""
    target = root / DATA_FILE
    if target.is_file():
        return True
    common = Path(_git("rev-parse", "--path-format=absolute", "--git-common-dir", root=root).strip())
    source = common.parent / DATA_FILE
    if not source.is_file():
        return False
    # SQLite's own copy: it is safe beside a run that is writing the source, and includes its write-ahead log.
    partial = target.with_name(f"{DATA_FILE}-copy")
    partial.unlink(missing_ok=True)
    with (
        closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as src,
        closing(sqlite3.connect(partial)) as dst,
    ):
        src.backup(dst)
    partial.replace(target)
    print(f"changed tests: started from the main checkout's {DATA_FILE}", flush=True)
    return True


# ---------------------------------------------------------------------------
# Running pytest
# ---------------------------------------------------------------------------


class CollectError(Exception):
    """pytest could not collect the suite; the message is its output."""


def _pytest(*args: str) -> list[str]:
    return [sys.executable, "-m", "pytest", "--no-cov", *args]


def collect(tmp: Path) -> tuple[Items, set[str]]:
    """Every test of the suite with its shared fixtures, and the ones testmon selects.

    Raises:
        CollectError: A test module failed to import.
    """

    search = os.pathsep.join(p for p in (str(Path(__file__).parent), os.environ.get("PYTHONPATH")) if p)

    def run(name: str, *options: str) -> Items:
        log = tmp / f"{name}.log"
        out = tmp / f"{name}.json"
        env = {**os.environ, "PYTHONPATH": search, ITEMS_ENV: str(out)}
        command = _pytest(SUITE, "--collect-only", "-q", "-p", "changed_tests", *options)
        with log.open("w", encoding="utf-8") as output:
            code = subprocess.run(command, cwd=ROOT, env=env, stdout=output, stderr=output).returncode
        if code not in (0, 5) or not out.is_file():  # 5: nothing collected
            raise CollectError(log.read_text(encoding="utf-8", errors="replace")[-6000:])
        return json.loads(out.read_text(encoding="utf-8"))

    # Two collections at once: testmon leaves a file whose tests are all unaffected out of its own.
    with ThreadPoolExecutor(2) as pool:
        everything = pool.submit(run, "all")
        affected = pool.submit(run, "affected", "--testmon", "--testmon-nocollect")
        return everything.result(), set(affected.result())


def workers(tests: int) -> str:
    """The ``-n`` value for a run of this many tests: 0 (no workers) for a handful, up to one per CPU."""
    wanted = min(tests // TESTS_PER_WORKER, os.cpu_count() or 1)
    return str(wanted) if wanted > 1 else "0"


def run_tests(tests: set[str] | None, tmp: Path, extra: list[str]) -> int:
    """Run ``tests`` (``None`` for the whole suite) with testmon recording; returns pytest's exit code."""
    if tests is None:
        which, count = [SUITE], "auto"
    else:
        # An argument file: hundreds of node IDs don't fit on a Windows command line.
        names = tmp / "tests.txt"
        names.write_text("\n".join(sorted(tests)) + "\n", encoding="utf-8")
        which, count = [f"@{names}"], workers(len(tests))
    args = ["--testmon", "--testmon-noselect", "-n", count, "-q", *extra, *which]
    return subprocess.run(_pytest(*args), cwd=ROOT).returncode


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the unit tests the current changes affect.", allow_abbrev=False)
    parser.add_argument("--base", help="compare with this ref's merge base (default: origin/main)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true", help="print the selected tests without running them")
    mode.add_argument("--full", action="store_true", help="run the whole suite and record it again")
    args, extra = parser.parse_known_args(argv)

    with tempfile.TemporaryDirectory(prefix="khadbot-tests-") as folder:
        tmp = Path(folder)
        if args.full or not seed_data():
            if args.list:
                print(f"changed tests: no {DATA_FILE} yet, so the whole suite would run")
                return 0
            print("changed tests: running the whole suite to record what each test executes", flush=True)
            return run_tests(None, tmp, extra)

        rules = load_rules()
        try:
            items, affected = collect(tmp)
        except CollectError as error:
            print(f"changed tests: pytest could not collect the suite\n{error}", file=sys.stderr)
            return 2
        chosen, whole = select(affected, items, changed_files(args.base or default_base()), rules)
        if args.list:
            print("\n".join(sorted(chosen)))
        if whole:
            print(f"changed tests: no rule narrows {', '.join(whole[:5])}; the whole suite", file=sys.stderr)
        print(f"changed tests: {len(chosen)} of {len(items)} selected", file=sys.stderr, flush=True)
        return 0 if args.list else run_tests(None if len(chosen) == len(items) else chosen, tmp, extra)


if __name__ == "__main__":
    sys.exit(main())
