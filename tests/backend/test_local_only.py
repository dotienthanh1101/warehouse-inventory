"""Local-only removal regression. No live camera/GPU/PostgreSQL is opened."""
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from backend.app.camera.warehouse_camera import WarehouseCamera
from backend.app.core.warehouse_scope import warehouse_scope

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('backup_core_local_only',ROOT/'tools/backup_core.py')
backup=importlib.util.module_from_spec(spec);spec.loader.exec_module(backup)

class LayoutConnection:
    def __init__(self,names):self.names=names
    def execute(self,*args):return self
    def fetchall(self):
        return [{'table_name':n,'column_name':'fixture','udt_name':'text','is_nullable':'NO'} for n in self.names]

class LocalOnlyTests(unittest.TestCase):
    def test_retired_app_modules_are_absent(self):
        for n in ['backend/app/camera_gateway.py','backend/app/camera_gateway_api.py','backend/app/camera_video.py',
                  'frontend/src/GatewayCameraPanel.jsx','frontend/src/GatewayVideoPreview.jsx','frontend/src/gatewayCamera.css',
                  ]:
            self.assertFalse((ROOT/n).exists(),n)
    def test_routes_have_lan_camera_but_no_gateway(self):
        stub=types.ModuleType('backend.app.vision.box_analysis');stub.analyze_frame=lambda frame: {}
        previous=sys.modules.get(stub.__name__);sys.modules[stub.__name__]=stub
        try:from backend.app.daily_api import app
        finally:
            if previous is None:sys.modules.pop(stub.__name__,None)
            else:sys.modules[stub.__name__]=previous
        paths=set(app.openapi()['paths'])
        self.assertTrue({'/api/camera/status', '/api/camera/connect', '/api/camera/disconnect',
                         '/api/camera/preview', '/api/camera/preview.jpg'} <= paths)
        self.assertFalse(any('/gateway' in path for path in paths))
    def test_frontend_only_uses_lan_preview(self):
        base=ROOT/'frontend/src/features/inventory'
        workspace=(base/'InventoryWorkspace.jsx').read_text(encoding='utf8')
        self.assertIn('<CameraPanel ',workspace)
        text=workspace+(base/'CameraPanel.jsx').read_text(encoding='utf8')
        self.assertIn('<CameraPreview ',text)
        for v in ['remoteCameraMode','GatewayVideoPreview','GatewayCameraPanel','/gateway/']:
            self.assertNotIn(v,text)
    def test_per_warehouse_camera_state_still_isolated(self):
        class Reader:
            private_url=''
            def start(self):pass
            def configure(self,public,private):self.private_url=private
            def status(self):return {'ready':bool(self.private_url)}
            def disconnect(self):self.private_url=''
            def close(self):pass
        camera=WarehouseCamera(Reader)
        camera.settings=SimpleNamespace(origins=('http://127.0.0.1:5173',),camera_ports=(8081,),max_cameras=4)
        with warehouse_scope('a'*32):camera.configure('http://192.168.1.24:8081/live.flv','fixture');self.assertTrue(camera.status()['ready'])
        with warehouse_scope('b'*32):self.assertFalse(camera.status()['ready']);self.assertEqual(camera.status()['source'],'lan')
        camera.disconnect_warehouse('a'*32)
        with warehouse_scope('a'*32):self.assertFalse(camera.status()['ready'])
    def test_backup_accepts_nine_table_database(self):
        self.assertEqual(set(backup.columns(LayoutConnection(backup.TABLES),'public')),set(backup.TABLES))
    def test_backup_accepts_only_the_known_legacy_extension(self):
        names=(*backup.TABLES,backup.LEGACY_GATEWAY)
        self.assertEqual(set(backup.columns(LayoutConnection(names),'public')),set(names))
        with self.assertRaises(ValueError):backup.columns(LayoutConnection((*names,'unrecognized_table')),'public')
    def test_backup_still_rejects_missing_required_table(self):
        with self.assertRaises(ValueError):backup.columns(LayoutConnection(backup.TABLES[1:]),'public')
    def test_snapshot_never_restores_old_gateway_credentials(self):
        names=(*backup.TABLES,backup.LEGACY_GATEWAY)
        snap={'tables':{n:[] for n in names},'columns':{n:[] for n in names}}
        self.assertEqual(backup.snapshot_tables(snap),names)
        snap['tables'][backup.LEGACY_GATEWAY]=[{'token_hash':'fixture'}]
        with self.assertRaises(ValueError):backup.snapshot_tables(snap)
    def test_backup_schema_has_no_gateway_dependency(self):
        self.assertNotIn('camera_gateway',backup.schemas())
        names=(*backup.TABLES,backup.LEGACY_GATEWAY)
        snap={'tables':{n:[] for n in names},'columns':{n:[] for n in names}}
        self.assertIn('CREATE TABLE IF NOT EXISTS auth_camera_gateways',backup.schemas(snap))

if __name__=='__main__':unittest.main(verbosity=2)
