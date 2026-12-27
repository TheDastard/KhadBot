"""
tests/unit/scripts/dev/test_changed_tests.py

scripts/dev/changed_tests.py: which tests a set of changes selects, the rules file it reads, and the git and data-file
steps around it. The rules file is also checked against the repository, so a new kind of data file fails here until a
rule says which tests read it.
"""

from __future__ import annotations

import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

import pytest
from helpers.scripts import load_script

commits = load_script("dev", "check_commit_msg")  # changed_tests imports it by name
changed = load_script("dev", "changed_tests")

ROOT = Path(__file__).resolve().parents[4]

RULES = changed.Rules(
    always=("tests/unit/test_repo.py",),
    rules=(
        changed.Rule(("config/special.yaml",), None),
        changed.Rule(("docs/**",), ()),
        changed.Rule(("config/**",), ("tests/unit/api", "tests/unit/test_a.py")),
    ),
)
SHARED = "tests:events@session"
AUTOUSE = "tests:console@session"
ITEMS = {
    "tests/unit/test_repo.py::test_files": [AUTOUSE],
    "tests/unit/test_a.py::test_builds": [AUTOUSE, SHARED],
    "tests/unit/test_ab.py::test_reads": [AUTOUSE, SHARED],
    "tests/unit/api/test_b.py::TestB::test_x[a/b::c]": [AUTOUSE],
    "tests/unit/test_c.py::test_c": [AUTOUSE],
}


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------


def _select(affected=(), files=()):
    chosen, whole = changed.select(affected, ITEMS, files, RULES)
    return {t.split("::")[0].removeprefix("tests/unit/") for t in chosen}, whole


def test_no_change_runs_only_the_repo_checks():
    assert _select() == ({"test_repo.py"}, [])


def test_a_selected_test_brings_every_user_of_its_shared_fixture():
    assert _select(["tests/unit/test_a.py::test_builds"]) == ({"test_repo.py", "test_a.py", "test_ab.py"}, [])


def test_a_fixture_every_test_uses_links_nothing():
    assert _select(["tests/unit/test_c.py::test_c"]) == ({"test_repo.py", "test_c.py"}, [])


def test_a_rule_adds_its_files_and_folders_and_no_lookalikes():
    """``test_a.py`` in a rule is that file, not ``test_ab.py``."""
    assert _select(files=["config/x.yaml"]) == ({"test_repo.py", "test_a.py", "api/test_b.py"}, [])


def test_the_first_matching_rule_wins():
    assert _select(files=["config/special.yaml"])[1] == ["config/special.yaml"]


def test_an_unknown_data_file_runs_everything():
    chosen, whole = changed.select([], ITEMS, ["data/new.json", "docs/a.md"], RULES)
    assert chosen == set(ITEMS)
    assert whole == ["data/new.json"]


def test_python_without_a_rule_is_left_to_testmon():
    assert _select(files=["src/khadbot/config.py"]) == ({"test_repo.py"}, [])


def test_a_test_testmon_knows_but_pytest_no_longer_collects_is_dropped():
    assert _select(["tests/unit/test_gone.py::test_x"]) == ({"test_repo.py"}, [])


@pytest.mark.parametrize(("tests", "expected"), [(1, "0"), (15, "0"), (16, "2"), (10_000, "4")])
def test_workers_scale_with_the_tests(monkeypatch, tests, expected):
    monkeypatch.setattr(changed.os, "cpu_count", lambda: 4)
    assert changed.workers(tests) == expected


# ---------------------------------------------------------------------------
# Rules file
# ---------------------------------------------------------------------------


def _tracked_files() -> list[str]:
    try:
        return [p for p in changed._git("ls-files", "-z").split("\0") if p]
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")


def test_every_tracked_data_file_matches_a_rule():
    rules = changed.load_rules()
    orphans = [
        f
        for f in _tracked_files()
        if not f.endswith(".py") and not any(commits.path_matches(f, rule.paths) for rule in rules.rules)
    ]
    assert orphans == [], "add a rule to scripts/dev/changed_tests.yaml for: " + ", ".join(orphans[:20])


def test_every_test_path_in_the_rules_exists():
    rules = changed.load_rules()
    named = {*rules.always, *(t for rule in rules.rules for t in rule.tests or ())}
    assert [t for t in sorted(named) if not (ROOT / t).exists()] == []


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("rules: []\n", "top-level"),
        ("always: []\nrules: {}\n", "top-level"),
        ("always: x\nrules: []\n", "'always' must be a list"),
        ("always: []\nrules:\n  - paths: [a]\n", "rule 1 needs"),
        ("always: []\nrules:\n  - paths: a\n    tests: []\n", "'paths' must be a list"),
        ("always: []\nrules:\n  - paths: [a]\n    tests: some\n", "'tests' must be a list"),
    ],
)
def test_a_bad_rules_file_is_refused(tmp_path, body, message):
    path = tmp_path / "rules.yaml"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(changed.RulesError, match=message):
        changed.load_rules(path)


# ---------------------------------------------------------------------------
# Git and testmon's data file
# ---------------------------------------------------------------------------


@pytest.fixture
def repo(tmp_path) -> Path:
    """A repository whose ``main`` holds four files, checked out on a branch cut from it."""
    root = tmp_path / "main"
    root.mkdir()
    changed._git("init", "-q", "-b", "main", root=root)
    for key, value in (("user.name", "t"), ("user.email", "t@example.com"), ("core.hooksPath", "none")):
        changed._git("config", key, value, root=root)
    (root / ".gitignore").write_text("*.ignored\n.testmondata*\n", encoding="utf-8")
    for name in ("committed", "unstaged", "moved"):
        (root / name).write_text(f"{name}\n", encoding="utf-8")
    _commit(root)
    changed._git("switch", "-q", "-c", "work", root=root)
    return root


def _commit(root: Path) -> None:
    changed._git("add", "-A", root=root)
    changed._git("commit", "-q", "-m", "x", root=root)


def test_changed_files_are_the_branchs_own_and_the_working_trees(repo):
    changed._git("switch", "-q", "main", root=repo)
    (repo / "on_main").write_text("later\n", encoding="utf-8")
    _commit(repo)
    changed._git("switch", "-q", "work", root=repo)
    (repo / "committed").write_text("new\n", encoding="utf-8")
    changed._git("mv", "moved", "renamed", root=repo)
    _commit(repo)
    (repo / "unstaged").write_text("new\n", encoding="utf-8")
    (repo / "untracked").write_text("new\n", encoding="utf-8")
    (repo / "x.ignored").write_text("new\n", encoding="utf-8")

    assert changed.default_base(repo) == "refs/heads/main"
    assert changed.changed_files("main", repo) == ["committed", "moved", "renamed", "unstaged", "untracked"]


def test_git_ignores_the_repository_a_hook_or_rebase_points_it_at(repo, tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.setenv("GIT_DIR", str(repo / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(repo))
    before = (repo / ".git" / "config").read_bytes()
    changed._git("init", "-q", root=other)
    changed._git("config", "user.name", "someone else", root=other)
    assert (other / ".git").is_dir()
    assert (repo / ".git" / "config").read_bytes() == before


def test_a_worktree_starts_from_the_main_checkouts_data(repo, tmp_path):
    worktree = tmp_path / "worktree"
    changed._git("worktree", "add", "-q", "--detach", str(worktree), root=repo)
    assert not changed.seed_data(worktree)

    with closing(sqlite3.connect(repo / changed.DATA_FILE)) as data:
        data.execute("PRAGMA journal_mode = WAL")
        data.execute("CREATE TABLE t (x)")
        data.execute("INSERT INTO t VALUES (1)")
        data.commit()  # still in the write-ahead log while this connection is open
        assert changed.seed_data(worktree)

    with closing(sqlite3.connect(worktree / changed.DATA_FILE)) as copy:
        assert copy.execute("SELECT x FROM t").fetchall() == [(1,)]
        copy.execute("INSERT INTO t VALUES (2)")
        copy.commit()
    assert changed.seed_data(worktree)  # its own data now: not copied over again
    with closing(sqlite3.connect(worktree / changed.DATA_FILE)) as copy:
        assert copy.execute("SELECT count(*) FROM t").fetchone() == (2,)
