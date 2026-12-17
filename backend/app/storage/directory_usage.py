"""Incremental accounting for flat local Windows evidence directories.

Only ordinary files are eligible. Unsupported filesystems, subdirectories,
notification overflow or an expired watch return None for a normal full scan.
"""
from collections import OrderedDict
from pathlib import Path
import atexit
import ctypes
import os
import stat
import struct
import threading
import time
from contextlib import contextmanager


if os.name == 'nt':
    from ctypes import wintypes as win

    class Overlapped(ctypes.Structure):
        _fields_ = [('internal', ctypes.c_size_t), ('count', ctypes.c_size_t),
                    ('offset', win.DWORD), ('high', win.DWORD), ('event', win.HANDLE)]

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = [win.LPCWSTR, win.DWORD, win.DWORD, win.LPVOID,
                                   win.DWORD, win.DWORD, win.HANDLE]
    kernel.CreateFileW.restype = win.HANDLE
    kernel.ReadDirectoryChangesW.argtypes = [win.HANDLE, win.LPVOID, win.DWORD, win.BOOL,
                                             win.DWORD, win.LPDWORD, win.LPVOID, win.LPVOID]
    kernel.GetOverlappedResult.argtypes = [win.HANDLE, win.LPVOID, win.LPDWORD, win.BOOL]
    kernel.CancelIoEx.argtypes = [win.HANDLE, win.LPVOID]
    kernel.CloseHandle.argtypes = [win.HANDLE]


class _Watch:
    def __init__(self, folder):
        self.buffer = ctypes.create_string_buffer(32768)
        self.io = Overlapped()
        # FILE_LIST_DIRECTORY, share read/write/delete, OPEN_EXISTING,
        # FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OVERLAPPED.
        self.handle = kernel.CreateFileW(str(folder), 1, 7, None, 3, 0x42000000, None)
        if self.handle == win.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        self.pending = False

    def arm(self):
        self.io = Overlapped()
        if not kernel.ReadDirectoryChangesW(self.handle, self.buffer, len(self.buffer),
                                            False, 0x1f, None, ctypes.byref(self.io), None):
            raise ctypes.WinError(ctypes.get_last_error())
        self.pending = True

    def changes(self):
        names = {}
        for _ in range(32):
            count = win.DWORD()
            if not kernel.GetOverlappedResult(self.handle, ctypes.byref(self.io),
                                              ctypes.byref(count), False):
                if ctypes.get_last_error() == 996:  # ERROR_IO_INCOMPLETE
                    return names
                raise ctypes.WinError(ctypes.get_last_error())
            self.pending = False
            if not count.value:
                raise OSError('Directory notification overflow')
            data = self.buffer[:count.value]
            self.arm()
            pos = 0
            while True:
                step, action, length = struct.unpack_from('<III', data, pos)
                end = pos + 12 + length
                if end > len(data) or (step and step < 12 + length):
                    raise OSError('Invalid directory notification')
                name = data[pos+12:end].decode('utf-16-le')
                if not name or name in ('.','..') or Path(name).name != name:
                    raise OSError('Unexpected directory entry')
                if action not in (1, 2, 3, 4, 5):
                    raise OSError('Unexpected directory action')
                names[name] = action
                if not step:
                    break
                pos += step
        raise OSError('Directory is changing continuously')

    def close(self):
        if self.pending:
            kernel.CancelIoEx(self.handle, ctypes.byref(self.io))
            kernel.GetOverlappedResult(self.handle, ctypes.byref(self.io),
                                       ctypes.byref(win.DWORD()), True)
        kernel.CloseHandle(self.handle)


_cache = OrderedDict()
_guard = threading.Lock()
_MIN_FILES = 128
_MAX_FILES = 50000


def _drop(folder):
    item = _cache.pop(folder, None)
    if item:
        item.close()


@atexit.register
def close_all():
    with _guard:
        for key in list(_cache):
            _drop(key)


def _metadata(info):
    if not stat.S_ISREG(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
        raise OSError('Full traversal required')
    return info.st_size, info.st_mtime_ns


def _start(folder, identity):
    watch = _Watch(folder)
    try:
        watch.arm()
        watch.identity = identity
        watch.started = time.monotonic()
        watch.sizes = {}
        with os.scandir(folder) as entries:
            for entry in entries:
                if len(watch.sizes) >= _MAX_FILES:
                    raise OSError('Directory too large to cache')
                watch.sizes[entry.name] = _metadata(entry.stat(follow_symlinks=False))
        watch.total = sum(size for size, _ in watch.sizes.values())
        watch.entries = None
        return watch
    except BaseException:
        watch.close()
        raise


@contextmanager
def _borrow(folder):
    # No filesystem reads under the cache lock. Simultaneous first readers
    # may build separate snapshots, only one of which will be retained.
    with _guard:
        item = _cache.pop(folder, None)
    keep = False
    try:
        info = folder.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_file_attributes & 0x400 or not info.st_ino:
            raise OSError('Unsupported directory')
        identity = (info.st_dev, info.st_ino)
        if item and (item.identity != identity or time.monotonic()-item.started >= 300):
            item.close()
            item = None
        if not item:
            item = _start(folder, identity)
        yield item
        keep = _MIN_FILES <= len(item.sizes) <= _MAX_FILES
    finally:
        if keep:
            with _guard:
                _drop(folder)
                _cache[folder] = item
                while len(_cache) > 32:
                    _drop(next(iter(_cache)))
        elif item:
            item.close()


def usage(folder, *, include_entries=False):
    """Return size, count and optional immutable metadata, or None for fallback."""
    if os.name != 'nt' or not folder.is_absolute() or len(folder.drive) != 2:
        return None
    try:
        with _borrow(folder) as item:
            for name, action in item.changes().items():
                item.entries = None
                item.total -= item.sizes.pop(name, (0, 0))[0]
                try:
                    meta = _metadata((folder/name).lstat())
                except FileNotFoundError:
                    continue
                # On case-insensitive volumes a former name can resolve to
                # the renamed file. Never count both spellings.
                if action in (2, 4):
                    raise OSError('Ambiguous removal or rename')
                item.sizes[name] = meta
                item.total += meta[0]
            if include_entries and item.entries is None:
                item.entries = tuple(item.sizes.items())
            return item.total, len(item.sizes), item.entries if include_entries else None
    except (OSError, ValueError, struct.error):
        return None
