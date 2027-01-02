"""
scripts/dev/check_env.py

Compare the gitignored environment files with the committed examples they were copied from, by variable name, and
rebuild them from those examples:

- ``.env`` (the main checkout's, which worktrees share through ``load_dotenv``) against ``.env.example``;
- ``deploy/dev.env`` (this checkout's) against ``deploy/dev.env.example``.

A name counts as present whether it is set or commented out (``# KHADBOT_FOO=``), so a copy that keeps the
example's commented-out settings is in sync. The check reports names the example has that the copy lacks (a new
setting) and names the copy has that the example lacks (a removed or misspelt setting). ``--fix`` carries values
over from the old copy, but nothing ever prints one, so the output is safe to show anywhere.

Usage:

- ``check_env.py``: report; exits 0 (``--strict``: exits 1 when anything is out of sync).
- ``check_env.py --fix``: replace each copy with its example, then put the values the old copy set back in. The
  layout and comments become the example's, and names it no longer lists are dropped. The old file is kept beside the
  copy as ``<name>.bak`` (gitignored). In a worktree this leaves ``.env`` alone: it belongs to the main checkout, and
  another branch's example could drop settings that checkout still uses.
- ``check_env.py --hook``: the post-checkout and post-merge git hook. Quiet when in sync or when a copy doesn't exist
  yet (``scripts/dev/setup.ps1`` creates them), and never fails.

Needs only the standard library, so it runs from pre-commit's own environment as well as ``uv run``.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# A setting line: ``NAME=...``, ``# NAME=...`` or ``export NAME=...``. Prose lines start with something else.
KEY_LINE = re.compile(r"^\s*(?:#\s*)?(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=")
# A value as python-dotenv reads it: quoted (may span lines), or bare up to a comment or the end of the line.
_VALUE = r"""(?P<value>(?:'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")(?=[ \t]*(?:\#|$))|[^\r\n]*?(?=[ \t]+\#|[ \t]*$))"""
# A setting that is in effect, anywhere in a file. Any case, so that no name is dropped unreported.
ASSIGNMENT = re.compile(
    r"^[ \t]*(?:export[ \t]+)?(?P<name>[A-Za-z_][A-Za-z0-9_]*)[ \t]*=[ \t]*" + _VALUE, re.MULTILINE | re.DOTALL
)
# One of an example's setting lines, in effect or commented out, split so that its value can be replaced.
SETTING_LINE = re.compile(
    r"^\s*(?P<hash>#\s*)?(?P<assign>(?:export\s+)?(?P<name>[A-Z][A-Z0-9_]*)\s*=[ \t]*)"
    + _VALUE
    + r"(?P<gap>[ \t]*)(?P<comment>#.*)?$"
)
EMPTY_VALUES = ("", "''", '""')

# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def env_keys(text: str) -> list[str]:
    """Return the variable names a dotenv text sets or lists commented out, in first-seen order."""
    seen: dict[str, None] = {}
    # Values go first, so that no line inside a quoted one is taken for a setting.
    for line in ASSIGNMENT.sub(r"\g<name>=", text).splitlines():
        if match := KEY_LINE.match(line):
            seen.setdefault(match.group(1), None)
    return list(seen)


def set_values(text: str) -> dict[str, str]:
    """Return the value of each name a dotenv text sets and doesn't leave empty, quotes kept; the last one wins."""
    found = {m["name"]: m["value"] for m in ASSIGNMENT.finditer(text)}
    return {name: value for name, value in found.items() if value not in EMPTY_VALUES}


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Drift:
    """How one copy differs from its example, by name."""

    example: Path
    copy: Path
    missing: list[str]  # in the example, not in the copy
    extra: list[str]  # in the copy, not in the example

    @property
    def in_sync(self) -> bool:
        return not self.missing and not self.extra


def compare(example: Path, copy: Path) -> Drift:
    """Compare ``copy`` with ``example`` by variable name. ``copy`` must exist."""
    want = env_keys(example.read_text(encoding="utf-8"))
    have = env_keys(copy.read_text(encoding="utf-8"))
    have_set, want_set = set(have), set(want)
    return Drift(
        example=example,
        copy=copy,
        missing=[k for k in want if k not in have_set],
        extra=[k for k in have if k not in want_set],
    )


# ---------------------------------------------------------------------------
# Rebuilding
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Rebuild:
    """A copy made afresh from its example, and what that changes, by name."""

    text: str
    added: list[str]  # in the example, not in the old copy
    removed: list[str]  # in the old copy, not in the example
    defaulted: list[str]  # listed in the old copy without a value, set by the example


def _with_value(line: str, value: str) -> str:
    """Return an example's setting line, uncommented and set to ``value``, its trailing comment kept in its column."""
    match = SETTING_LINE.match(line)
    assert match is not None, "only called on setting lines"
    body = f"{match['assign']}{value}"
    if not match["comment"]:
        return body
    column = len(match["assign"]) + len(match["value"]) + len(match["gap"])
    return f"{body.ljust(column - 1)} {match['comment']}"


def rebuild(example_text: str, copy_text: str) -> Rebuild:
    """Return the example's text with the copy's values in it.

    A value goes on the line where the example sets its name. When the example only lists the name commented out, it
    goes on the line that already shows that value, else on the first one, which is uncommented.
    """
    values = set_values(copy_text)
    lines = example_text.splitlines()
    candidates: dict[str, list[tuple[int, re.Match[str]]]] = {}
    for index, line in enumerate(lines):
        if match := SETTING_LINE.match(line):
            candidates.setdefault(match["name"], []).append((index, match))

    for name, found in candidates.items():
        if name not in values:
            continue
        active = [index for index, match in found if not match["hash"]]
        same = [index for index, match in found if match["value"] == values[name]]
        target = active[-1] if active else (same or [found[0][0]])[0]
        lines[target] = _with_value(lines[target], values[name])

    listed = dict.fromkeys([*env_keys(copy_text), *values])
    return Rebuild(
        text="\n".join(lines) + "\n",
        added=[name for name in candidates if name not in listed],
        removed=[name for name in listed if name not in candidates],
        defaulted=[name for name in set_values(example_text) if name in listed and name not in values],
    )


def backup_path(copy: Path) -> Path:
    """Where ``fix`` keeps the previous version of a copy. Gitignored, like the copy."""
    return copy.with_name(copy.name + ".bak")


def fix(example: Path, copy: Path) -> Rebuild | None:
    """Rebuild ``copy`` from ``example``, keeping the old file as a backup. Return None when nothing changes."""
    old = copy.read_text(encoding="utf-8")
    result = rebuild(example.read_text(encoding="utf-8"), old)
    if result.text == old:
        return None
    backup_path(copy).write_bytes(copy.read_bytes())
    copy.write_text(result.text, encoding="utf-8")
    return result


# ---------------------------------------------------------------------------
# Locating the files
# ---------------------------------------------------------------------------


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def checkout_roots(cwd: Path) -> tuple[Path, Path]:
    """Return (this checkout's root, the main checkout's root). They are the same outside a worktree."""
    here = Path(_git("rev-parse", "--show-toplevel", cwd=cwd)).resolve()
    common = Path(_git("rev-parse", "--git-common-dir", cwd=cwd))
    if not common.is_absolute():
        common = here / common
    return here, common.resolve().parent


def pairs(here: Path, main: Path) -> list[tuple[Path, Path]]:
    """The (example, copy) pairs to check. ``.env`` lives only in the main checkout; ``dev.env`` in each one."""
    return [
        (here / ".env.example", main / ".env"),
        (here / "deploy" / "dev.env.example", here / "deploy" / "dev.env"),
    ]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _report_drift(drift: Drift) -> list[str]:
    lines = [f"{drift.copy} is out of sync with {drift.example.name}:"]
    if drift.missing:
        lines.append(f"  missing: {', '.join(drift.missing)}")
    if drift.extra:
        lines.append(f"  not in {drift.example.name} (removed or misspelt?): {', '.join(drift.extra)}")
    return lines


def _report_fix(example: Path, copy: Path, result: Rebuild | None) -> list[str]:
    if result is None:
        return [f"{copy} already matches {example.name}."]
    lines = [f"Rebuilt {copy} from {example.name}; the old file is {backup_path(copy).name}."]
    if result.added:
        lines.append(f"  added: {', '.join(result.added)}")
    if result.removed:
        lines.append(f"  removed (not in {example.name}): {', '.join(result.removed)}")
    if result.defaulted:
        lines.append(f"  had no value, now the example's: {', '.join(result.defaulted)}")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1] if __doc__ else None)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fix", action="store_true", help="rebuild each copy from its example, keeping its values")
    mode.add_argument("--hook", action="store_true", help="git hook: quiet when in sync, never fails")
    parser.add_argument("--strict", action="store_true", help="exit 1 when anything is out of sync")
    args = parser.parse_args(argv)

    try:
        here, main_root = checkout_roots(Path.cwd())
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"check_env: not in a git checkout ({exc})", file=sys.stderr)
        return 0 if args.hook else 1

    out: list[str] = []
    drifted = False
    for example, copy in pairs(here, main_root):
        if not example.exists():
            continue
        if not copy.exists():
            if not args.hook:
                out.append(f"{copy} doesn't exist; scripts/dev/setup.ps1 creates it from {example.name}.")
            continue
        if args.fix:
            if copy.parent == main_root != here:
                out.append(f"{copy} belongs to the main checkout; run this there to rebuild it.")
            else:
                out += _report_fix(example, copy, fix(example, copy))
            continue
        drift = compare(example, copy)
        if drift.in_sync:
            if not args.hook:
                out.append(f"{copy} is in sync with {example.name}.")
            continue
        drifted = True
        out += _report_drift(drift)

    if drifted:
        out.append("Run `mise run env:fix` to rebuild it from the example with your values kept.")
    if out:
        print("\n".join(out), file=sys.stderr if args.hook else sys.stdout)
    return 1 if (args.strict and drifted) else 0


if __name__ == "__main__":
    sys.exit(main())
