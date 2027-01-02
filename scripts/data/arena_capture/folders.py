"""
scripts/data/arena_capture/folders.py

Where the main checkout and the data folder are, also from a worktree. Kept apart from ``capture.py`` so a script that
only needs the data folder doesn't need the image libraries too.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def main_checkout() -> Path:
    """The main checkout's folder, also from a worktree."""
    git = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=REPO, capture_output=True, text=True
    )
    return Path(git.stdout.strip()).parent if git.returncode == 0 else REPO


def data_root() -> Path:
    """``KHADBOT_DATA_DIR``, a relative one from the main checkout even when this is a worktree."""
    from khadbot.config import EncounterConfig

    configured = Path(EncounterConfig().data_dir)
    return configured if configured.is_absolute() else main_checkout() / configured


__all__ = ["data_root", "main_checkout"]
