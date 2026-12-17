"""Validate the local application before creating an isolated load-test database."""
import ast
import hashlib
import json
from pathlib import Path


def verify(project, suite):
    root = Path(project).resolve()
    app = root/'backend/app'
    if not app.is_dir() or app.resolve() != app:
        raise ValueError('Không tìm thấy thư mục nguồn backend hợp lệ.')
    required = {
        'main.py': {'lifespan'}, 'daily_api.py': {'list_inventory_days'},
        'auth/auth_store.py': {'AuthStore'}, 'auth/auth_settings.py': {'load_settings'},
        'core/warehouse_scope.py': {'warehouse_scope'}, 'core/database.py': {'initialize_database'},
        'tasks/image_tasks.py': {'ImageTasks'}, 'storage/storage_quota.py': {'usage'},
    }
    for name in required:
        if not (app/name).is_file():
            raise ValueError('Thiếu mô-đun kiểm thử: '+name)
    for source in app.rglob('*.py'):
        if source.is_symlink() or source.resolve() != source:
            raise ValueError('Đường dẫn mã nguồn không hợp lệ: '+source.name)
        tree = ast.parse(source.read_bytes(), filename=str(source))
        names = {getattr(node, 'name', None) for node in tree.body}
        if not required.get(source.relative_to(app).as_posix(), set()) <= names:
            raise ValueError('Thiếu điểm vào kiểm thử: '+source.name)
    # Preserve the model-specific comparison contract for the GPU suites.
    if suite.name != 'api_100':
        manifest = json.loads((suite.parents[1]/'vision/source_manifest.json').read_bytes())
        for name, accepted in manifest['files'].items():
            path = root/name
            if not path.resolve().is_relative_to(app) or not path.is_file():
                raise ValueError('Thiếu mã nguồn đối chiếu: '+name)
            if hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest() not in accepted:
                raise ValueError('Nguồn xử lý ảnh đã thay đổi: '+name)
