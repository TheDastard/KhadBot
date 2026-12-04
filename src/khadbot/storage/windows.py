"""
storage/windows.py

The Windows file calls ``LocalBlobStore`` reads and overwrites objects with, so a reader never blocks a writer.

Python's ``open`` shares a file only for reading and writing, and ``os.replace`` (``MoveFileExW``) refuses to
replace a file anyone has open. A reader that re-reads a key in a loop therefore keeps its file open almost all the
time, and an overwrite of that key can only land in the instants between two reads: under load it outlasted the
store's retries and failed. Here readers open with ``FILE_SHARE_DELETE`` and writers rename with POSIX semantics
(``FileRenameInfoEx`` with ``FILE_RENAME_FLAG_POSIX_SEMANTICS``, Windows 10 1809 and later on NTFS): the new file
takes the name at once, and a reader that already has the old one open keeps reading the whole old object.

A file system without POSIX renames (FAT, some network shares) falls back to ``os.replace``. Other processes that
open the file with a plain ``open`` still conflict, so the store keeps retrying sharing violations around both calls.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Win32 calls
# ---------------------------------------------------------------------------

if sys.platform == "win32":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _GENERIC_READ = 0x80000000
    _DELETE = 0x00010000
    _SHARE_ALL = 0x1 | 0x2 | 0x4  # FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
    _OPEN_EXISTING = 3
    _FILE_ATTRIBUTE_NORMAL = 0x80
    _FILE_RENAME_INFO_EX = 22  # FILE_INFO_BY_HANDLE_CLASS.FileRenameInfoEx
    _RENAME_REPLACE_POSIX = 0x1 | 0x2  # FILE_RENAME_FLAG_REPLACE_IF_EXISTS | FILE_RENAME_FLAG_POSIX_SEMANTICS
    # Errors that mean the file system or Windows version has no POSIX rename: ERROR_INVALID_FUNCTION,
    # ERROR_NOT_SUPPORTED, ERROR_INVALID_PARAMETER.
    _NO_POSIX_RENAME = {1, 50, 87}

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    _kernel32.CreateFileW.restype = wintypes.HANDLE
    _kernel32.SetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    _kernel32.SetFileInformationByHandle.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _INVALID_HANDLE = wintypes.HANDLE(-1).value

    def _open_handle(path: Path, access: int) -> int:
        """Open ``path`` with every share mode; a failure raises the matching ``OSError`` subclass."""
        handle = _kernel32.CreateFileW(
            str(path), access, _SHARE_ALL, None, _OPEN_EXISTING, _FILE_ATTRIBUTE_NORMAL, None
        )
        if handle == _INVALID_HANDLE:
            raise ctypes.WinError(ctypes.get_last_error())
        return int(handle)

    def read_bytes(path: Path) -> bytes:
        """
        Read the whole file at ``path`` without blocking a rename over it. A missing file raises
        ``FileNotFoundError``; a directory or a sharing violation raises ``PermissionError``, as ``open`` does.
        """
        handle = _open_handle(path, _GENERIC_READ)
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        except BaseException:
            _kernel32.CloseHandle(handle)
            raise
        with os.fdopen(fd, "rb") as f:
            return f.read()

    def replace(src: Path, dst: Path) -> None:
        """Rename ``src`` onto ``dst``, replacing it even while readers have it open."""
        handle = _open_handle(src, _DELETE)
        try:
            name = str(Path(dst).absolute())

            class _RenameInfo(ctypes.Structure):
                _fields_ = (
                    ("Flags", wintypes.DWORD),
                    ("RootDirectory", wintypes.HANDLE),
                    ("FileNameLength", wintypes.DWORD),
                    ("FileName", wintypes.WCHAR * (len(name) + 1)),
                )

            info = _RenameInfo(_RENAME_REPLACE_POSIX, None, len(name) * ctypes.sizeof(wintypes.WCHAR), name)
            if _kernel32.SetFileInformationByHandle(
                handle, _FILE_RENAME_INFO_EX, ctypes.byref(info), ctypes.sizeof(info)
            ):
                return
            error = ctypes.get_last_error()
        finally:
            _kernel32.CloseHandle(handle)
        if error not in _NO_POSIX_RENAME:
            raise ctypes.WinError(error)
        os.replace(src, dst)

else:

    def read_bytes(path: Path) -> bytes:
        """Read the whole file at ``path`` (POSIX renames never conflict with readers)."""
        return Path(path).read_bytes()

    def replace(src: Path, dst: Path) -> None:
        """Rename ``src`` onto ``dst``."""
        os.replace(src, dst)


__all__ = ["read_bytes", "replace"]
