"""
encounter/config_files/memo.py

The one cache of validated files, and the memo of values derived from a model.
"""

from __future__ import annotations

import weakref
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel

# ---------------------------------------------------------------------------
# Loading and hashing
# ---------------------------------------------------------------------------


# Validated models by (kind, [category,] resolved path) -> ((st_mtime_ns, st_size), model). One entry per file.
# Plain dict operations only: a race between threads costs at most a duplicate parse.
_CONFIG_CACHE: dict[tuple[Any, ...], tuple[tuple[int, int], BaseModel]] = {}


# Values derived from a model object, by (id(model), what) -> (weak reference to the model, value). An entry goes
# when its model is collected; the reference check keeps a reused id from returning another model's value.
_DERIVED: dict[tuple[int, str], tuple[weakref.ref[BaseModel], Any]] = {}


def clear_config_cache() -> None:
    """
    Forget every cached config file.

    For tests and tools that rewrite a file faster than the file system's timestamp resolution.
    """
    _CONFIG_CACHE.clear()
    _DERIVED.clear()


def _derived[T](model: BaseModel, what: str, compute: Callable[[], T]) -> T:
    """``compute()`` for a frozen ``model``, computed once per model object. Races cost at most a duplicate."""
    key = (id(model), what)
    hit = _DERIVED.get(key)
    if hit is not None and hit[0]() is model:
        return hit[1]  # type: ignore[no-any-return]
    value = compute()

    def forget(_ref: weakref.ref[BaseModel]) -> None:
        _DERIVED.pop(key, None)

    _DERIVED[key] = (weakref.ref(model, forget), value)
    return value


def _cached_load[M: BaseModel](key: tuple[Any, ...], path: Path, build: Callable[[], M]) -> M:
    """The model for ``path``, from the cache while the file's modification time and size are unchanged."""
    stat = path.stat()  # FileNotFoundError for a missing file, as reading it would raise
    state = (stat.st_mtime_ns, stat.st_size)
    hit = _CONFIG_CACHE.get(key)
    if hit is not None and hit[0] == state:
        return hit[1]  # type: ignore[return-value]
    model = build()
    _CONFIG_CACHE[key] = (state, model)
    return model
