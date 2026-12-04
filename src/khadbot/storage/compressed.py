"""
storage/compressed.py

``CompressedBlobStore``: wraps a ``BlobStore`` and zstd-compresses the objects whose keys start with one of the given
prefixes. The compressed object is stored under the key plus ``.zst``; callers keep using the plain key, and listings
show the plain keys. Both modes compress ``raw/`` only (the raw WCL pages, which are large and compress well);
parquet, which is already compressed, and the small JSON files are stored as they are. With ``read_plain`` the store
also reads objects under those prefixes that were written uncompressed, as a data directory from before local mode
compressed holds them.
"""

from __future__ import annotations

import builtins
from collections.abc import Iterable
from typing import Any

from khadbot.storage.blob import BlobInfo, BlobStore, validate_key, validate_prefix

# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------

ZST_SUFFIX = ".zst"


def _zstd() -> Any:
    """The ``zstandard`` module (a core dependency), imported when a compressed store is first used."""
    import zstandard

    return zstandard


# Level 9 gives 27% smaller objects than zstd's default level 3 on the recorded raw pages for about 4x the CPU
# (58 MB/s against 253 MB/s), which is still far faster than WCL delivers pages. Decompression speed does not depend
# on the level. docs/wcl/costs.md ("Raw page compression") has the measurements.
DEFAULT_LEVEL = 9


class CompressedBlobStore:
    """
    ``BlobStore`` that stores keys under ``prefixes`` zstd-compressed, as ``<key>.zst`` in ``inner``.

    Each prefix is a directory prefix ending in ``/`` (``"raw/"``). By default objects under those prefixes that are
    not ``.zst`` objects are not seen by this store, so ``list`` never returns a key ``get`` can't read.

    With ``read_plain`` such an object is read as the key it is stored under, written before compression was turned
    on: ``get`` and ``exists`` fall back to it when there is no ``.zst`` object, listings show it (with its stored,
    uncompressed size), ``put`` writes the key compressed and removes the plain copy, and ``delete`` removes both.
    A plain object whose own key ends in ``.zst`` would read as a compressed one, so it is not supported; no raw
    cache key does.
    """

    def __init__(
        self, inner: BlobStore, prefixes: Iterable[str], *, level: int = DEFAULT_LEVEL, read_plain: bool = False
    ) -> None:
        self.inner = inner
        self.read_plain = read_plain
        self.prefixes = tuple(prefixes)
        for prefix in self.prefixes:
            if not prefix.endswith("/") or not validate_prefix(prefix):
                raise ValueError(f"compressed prefix {prefix!r} must be a directory prefix ending in '/'")
        self.level = level

    def __repr__(self) -> str:
        plain = ", read_plain=True" if self.read_plain else ""
        return f"CompressedBlobStore({self.inner!r}, prefixes={self.prefixes!r}{plain})"

    def _compressed(self, key: str) -> bool:
        return key.startswith(self.prefixes)

    def get(self, key: str) -> bytes | None:
        if not self._compressed(validate_key(key)):
            return self.inner.get(key)
        data = self.inner.get(key + ZST_SUFFIX)
        if data is None:
            return self.inner.get(key) if self.read_plain else None
        # A fresh decompressor per call: zstandard's objects are not safe to share between threads.
        return _zstd().ZstdDecompressor().decompress(data)

    def put(self, key: str, data: bytes) -> None:
        if not self._compressed(validate_key(key)):
            self.inner.put(key, data)
            return
        self.inner.put(key + ZST_SUFFIX, _zstd().ZstdCompressor(level=self.level).compress(data))
        if self.read_plain:
            self.inner.delete(key)  # a stale plain copy from before compression would otherwise be listed twice

    def exists(self, key: str) -> bool:
        if not self._compressed(validate_key(key)):
            return self.inner.exists(key)
        return self.inner.exists(key + ZST_SUFFIX) or (self.read_plain and self.inner.exists(key))

    def list(self, prefix: str = "") -> builtins.list[str]:
        validate_prefix(prefix)
        keys: set[str] = set()
        for stored in self.inner.list(prefix):
            key = self._plain_key(stored)
            if key is not None and key.startswith(prefix):
                keys.add(key)
        return sorted(keys)

    def list_info(self, prefix: str = "") -> builtins.list[BlobInfo]:
        validate_prefix(prefix)
        infos: dict[str, BlobInfo] = {}
        for info in self.inner.list_info(prefix):
            key = self._plain_key(info.key)
            if key is None or not key.startswith(prefix):
                continue
            # With both a .zst and a plain copy of a key, the .zst one is what ``get`` reads.
            if key not in infos or info.key.endswith(ZST_SUFFIX):
                infos[key] = BlobInfo(key, info.modified, info.size)
        return sorted(infos.values(), key=lambda i: i.key)

    def delete(self, key: str) -> None:
        if not self._compressed(validate_key(key)):
            self.inner.delete(key)
            return
        self.inner.delete(key + ZST_SUFFIX)
        if self.read_plain:
            self.inner.delete(key)

    def _plain_key(self, stored: str) -> str | None:
        """The key a stored object is seen as here, or None when this store does not see it."""
        if not self._compressed(stored):
            return stored
        if stored.endswith(ZST_SUFFIX):
            return stored.removesuffix(ZST_SUFFIX)
        return stored if self.read_plain else None


__all__ = ["DEFAULT_LEVEL", "ZST_SUFFIX", "CompressedBlobStore"]
