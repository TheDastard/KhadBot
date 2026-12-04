"""
tests/helpers/shared.py

Test data built once per pytest run and shared by every xdist worker.

A session-scoped fixture runs once per worker, so an expensive build (ingesting the recorded WCL fixtures) used to run
on every worker that drew a test needing it. ``shared_build`` builds it once, behind a file lock, in the run's own
base temp directory: xdist gives each worker ``<run>/popen-gwN`` as its base temp, and ``<run>`` (``pytest-N``) is
fresh for every run, so a later run never sees data an earlier run built, and nothing has to be keyed on the code or
fixtures that produced it. A serial run builds into its own base temp the same way.

The shared directory is read-only by convention: a consumer copies what it needs into its own ``tmp_path`` before it
writes anything, so no test sees another's writes.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from filelock import FileLock

# A file in the finished directory that says the build completed; a build that raised leaves none, and the next
# worker to ask builds again from scratch.
_DONE = ".built"


def shared_build(tmp_path_factory: pytest.TempPathFactory, name: str, build: Callable[[Path], None]) -> Path:
    """
    The directory ``build`` filled for ``name`` in this pytest run, building it first if no worker has yet.

    Args:
        tmp_path_factory: pytest's session temp factory.
        name: The build's directory name, unique among shared builds.
        build: Fills the empty directory it is given.

    Returns:
        The built directory. Treat it as read-only.
    """
    base = tmp_path_factory.getbasetemp()
    run_root = base.parent if os.environ.get("PYTEST_XDIST_WORKER") else base
    target = run_root / f"shared-{name}"
    with FileLock(str(run_root / f"shared-{name}.lock")):
        if not (target / _DONE).is_file():
            shutil.rmtree(target, ignore_errors=True)
            target.mkdir()
            build(target)
            (target / _DONE).touch()
    return target
