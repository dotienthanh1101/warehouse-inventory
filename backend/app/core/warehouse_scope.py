"""Request-scoped storage; no user-supplied path is ever a warehouse key."""
import os
import re
import stat
from contextvars import ContextVar
from contextlib import contextmanager
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
STORAGE_ROOT = Path(os.environ.get('WAREHOUSE_STORAGE_ROOT', PROJECT_ROOT / 'data' / 'warehouses'))
_warehouse = ContextVar('warehouse_id', default=None)

def current_warehouse_id():
    value = _warehouse.get()
    if value is None:
        raise RuntimeError('Không có ngữ cảnh kho đã xác thực.')
    return value

@contextmanager
def warehouse_scope(warehouse_id):
    if not isinstance(warehouse_id, str) or not re.fullmatch('[0-9a-f]{32}', warehouse_id):
        raise ValueError('Mã kho không hợp lệ.')
    token = _warehouse.set(warehouse_id)
    try:
        yield
    finally:
        _warehouse.reset(token)

class ScopedPath(os.PathLike):
    """Keep imported path references dynamic across async/threadpool requests.

    Without a request scope, existing offline database CLI tools use legacy data.
    All HTTP inventory routes are behind the authentication middleware.
    """
    def __init__(self, *parts):
        self.parts = parts

    def path(self):
        tenant = _warehouse.get()
        root = STORAGE_ROOT / tenant if tenant else PROJECT_ROOT
        return root.joinpath(*self.parts)

    def __truediv__(self, other):
        return ScopedPath(*self.parts, other)

    def __fspath__(self):
        return str(self.path())

    def __str__(self):
        return str(self.path())

    def __repr__(self):
        return repr(self.path())

    def __getattr__(self, name):
        return getattr(self.path(), name)

def checked_file(path, root=None):
    """Read only regular files inside a trusted warehouse, rejecting reparse points.
    
    This is a local filesystem guard, not protection against an administrator
    concurrently replacing filesystem entries.
    """
    root=Path(os.fspath(root if root is not None else ScopedPath())).absolute()
    path=Path(os.fspath(path)).absolute()
    if not path.is_relative_to(root) or path==root or '..' in path.relative_to(root).parts:
        raise ValueError('Đường dẫn nằm ngoài kho.')
    for part in (root,*[root.joinpath(*path.relative_to(root).parts[:i]) for i in range(1,len(path.relative_to(root).parts))]):
        info=part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400 or not stat.S_ISDIR(info.st_mode):
            raise ValueError('Không đọc qua liên kết thư mục.')
    info=path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400 or not stat.S_ISREG(info.st_mode):
        raise ValueError('Không đọc qua liên kết hoặc file đặc biệt.')
    return path
