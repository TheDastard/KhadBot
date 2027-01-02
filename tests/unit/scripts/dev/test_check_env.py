"""
tests/unit/scripts/dev/test_check_env.py

scripts/dev/check_env.py: compares an environment file with its example by name, rebuilds it from the example with
its values kept, and never prints a value.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from helpers.scripts import load_script

check_env = load_script("dev", "check_env")

EXAMPLE = """\
# --- Section one ---
# A comment about A.
A_ONE=placeholder
# A_TWO=2

# --- Section two ---
# B_ONE=http://localhost  # trailing note
export B_TWO=x
not a setting = here
#   uv run python -c "X=1"
"""


# ---------------------------------------------------------------------------
# Parsing and comparing
# ---------------------------------------------------------------------------


def test_env_keys_reads_set_commented_and_exported_names():
    assert check_env.env_keys(EXAMPLE) == ["A_ONE", "A_TWO", "B_ONE", "B_TWO"]


def test_commented_out_names_count_as_present(tmp_path: Path):
    example, copy = tmp_path / ".env.example", tmp_path / ".env"
    example.write_text(EXAMPLE, encoding="utf-8")
    copy.write_text("A_ONE=real-secret\n# A_TWO=\nB_ONE=1\nB_TWO=2\n", encoding="utf-8")
    assert check_env.compare(example, copy).in_sync


def test_compare_reports_missing_and_extra(tmp_path: Path):
    example, copy = tmp_path / ".env.example", tmp_path / ".env"
    example.write_text(EXAMPLE, encoding="utf-8")
    copy.write_text("A_ONE=real-secret\nOLD_NAME=1\n", encoding="utf-8")
    drift = check_env.compare(example, copy)
    assert drift.missing == ["A_TWO", "B_ONE", "B_TWO"]
    assert drift.extra == ["OLD_NAME"]


# ---------------------------------------------------------------------------
# Rebuilding
# ---------------------------------------------------------------------------


def test_rebuild_keeps_the_examples_layout_and_the_copys_values():
    copy = "export B_TWO=two\n# my note\nB_ONE=http://remote # old note\nOLD=1\nA_ONE=real\n"
    result = check_env.rebuild(EXAMPLE, copy)
    expected = (
        EXAMPLE.replace("A_ONE=placeholder", "A_ONE=real")
        .replace("# B_ONE=http://localhost  # trailing note", "B_ONE=http://remote     # trailing note")
        .replace("export B_TWO=x", "export B_TWO=two")
    )
    assert result.text == expected
    assert result.added == ["A_TWO"]
    assert result.removed == ["OLD"]
    assert result.defaulted == []


def test_rebuild_is_stable():
    once = check_env.rebuild(EXAMPLE, "A_ONE=real\nB_ONE=a-value-longer-than-the-examples\n").text
    assert "B_ONE=a-value-longer-than-the-examples # trailing note\n" in once
    assert check_env.rebuild(EXAMPLE, once).text == once


@pytest.mark.parametrize(
    ("example", "copy", "expected"),
    [
        ("# P=a\nP=b\n# P=c\n", "P=c\n", "# P=a\nP=c\n# P=c\n"),  # the line the example sets
        ("# P=a\n# P=b\n", "P=b\n", "# P=a\nP=b\n"),  # the commented line showing the value
        ("# P=a\n# P=b\n", "P=z\n", "P=z\n# P=b\n"),  # else the first one
        ("# P=a\n", "P=1\nP=2\n", "P=2\n"),  # the copy's last value is the one in effect
        ("# P=a\n", "# P=1\n", "# P=a\n"),  # a commented-out value is not a value
    ],
)
def test_rebuild_picks_one_line_per_name(example: str, copy: str, expected: str):
    assert check_env.rebuild(example, copy).text == expected


@pytest.mark.parametrize(
    "value",
    ["17 3 * * *", "a=b==", "has#hash", "'single # quoted'", '"double \\" # quoted"', '"two\nX=1\nlines"', r"C:\new\1"],
)
def test_rebuild_carries_values_over_exactly(value: str):
    result = check_env.rebuild("# P=\n# Q=\n", f"P={value}\nQ=after\n")
    assert result.text == f"P={value}\nQ=after\n"
    assert result.removed == []


def test_rebuild_reports_empty_settings_the_example_fills():
    result = check_env.rebuild("P=1\nQ=2\nR=3\n", 'P=\nQ=""\n# R=x\n')
    assert result.text == "P=1\nQ=2\nR=3\n"
    assert result.defaulted == ["P", "Q", "R"]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # Git exports GIT_DIR, GIT_INDEX_FILE and friends to `rebase --exec` commands and hooks. Left set, every git call
    # below would act on the real checkout instead of tmp_path (git init would mark it bare).
    for name in [n for n in os.environ if n.startswith("GIT_")]:
        monkeypatch.delenv(name)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "deploy").mkdir()
    (tmp_path / ".env.example").write_text("A=placeholder\n# B=\n", encoding="utf-8")
    (tmp_path / "deploy" / "dev.env.example").write_text("C=1\n", encoding="utf-8")
    (tmp_path / "deploy" / "dev.env").write_text("C=1\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_cli_reports_names_never_values(repo: Path, capsys: pytest.CaptureFixture[str]):
    (repo / ".env").write_text("A=very-secret-value\nGONE=other-secret\n", encoding="utf-8")
    assert check_env.main([]) == 0
    out = capsys.readouterr().out
    assert "missing: B" in out and "GONE" in out
    assert "secret" not in out


def test_cli_strict_fails_on_drift(repo: Path):
    (repo / ".env").write_text("A=x\n", encoding="utf-8")
    assert check_env.main(["--strict"]) == 1
    (repo / ".env").write_text("A=x\n# B=\n", encoding="utf-8")
    assert check_env.main(["--strict"]) == 0


def test_cli_fix_rebuilds_and_keeps_a_backup(repo: Path, capsys: pytest.CaptureFixture[str]):
    old = "GONE=old-secret\nA=secret\n"
    (repo / ".env").write_text(old, encoding="utf-8")
    assert check_env.main(["--fix"]) == 0
    assert (repo / ".env").read_text(encoding="utf-8") == "A=secret\n# B=\n"
    assert (repo / ".env.bak").read_text(encoding="utf-8") == old
    out = capsys.readouterr().out
    assert "added: B" in out and "GONE" in out
    assert "secret" not in out
    assert not (repo / "deploy" / "dev.env.bak").exists()  # already matched

    # A second run changes nothing, so it must not replace the backup.
    assert check_env.main(["--fix"]) == 0
    assert (repo / ".env.bak").read_text(encoding="utf-8") == old


def test_hook_is_quiet_when_in_sync_or_missing_and_never_fails(repo: Path, capsys: pytest.CaptureFixture[str]):
    assert check_env.main(["--hook"]) == 0  # no .env yet
    (repo / ".env").write_text("A=x\n# B=\n", encoding="utf-8")
    assert check_env.main(["--hook"]) == 0
    assert capsys.readouterr() == ("", "")
    (repo / ".env").write_text("A=x\n", encoding="utf-8")
    assert check_env.main(["--hook"]) == 0
    assert "missing: B" in capsys.readouterr().err


def test_a_worktree_reads_the_main_checkouts_env_but_never_rebuilds_it(
    repo: Path, tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
):
    for args in (["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "x"]):
        subprocess.run(["git", *args], cwd=repo, check=True)
    worktree = tmp_path_factory.mktemp("wt") / "wt"
    subprocess.run(["git", "worktree", "add", "-q", str(worktree)], cwd=repo, check=True)

    here, main = check_env.checkout_roots(worktree)
    assert here == worktree.resolve()
    assert main == repo.resolve()
    assert check_env.pairs(here, main)[0] == (worktree.resolve() / ".env.example", repo.resolve() / ".env")

    (repo / ".env").write_text("A=x\n", encoding="utf-8")
    (worktree / "deploy" / "dev.env").write_text("C=2\nGONE=1\n", encoding="utf-8")
    monkeypatch.chdir(worktree)
    assert check_env.main(["--fix"]) == 0
    assert (repo / ".env").read_text(encoding="utf-8") == "A=x\n"
    assert (worktree / "deploy" / "dev.env").read_text(encoding="utf-8") == "C=2\n"
