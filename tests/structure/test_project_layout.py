"""Contracts that prevent structural cleanup from altering the active pipeline or losing test resources."""
import ast,hashlib,importlib.util,json,subprocess,sys,tempfile,unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
def load(name,path):
    s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m

class LayoutTests(unittest.TestCase):
    def test_backend_packages_and_storage_roots(self):
        import os
        app=ROOT/'backend/app'
        self.assertEqual({p.name for p in app.glob('*.py')}, {'main.py','daily_api.py','__init__.py'})
        groups='core auth admin inventory catalog camera vision comparison tasks storage reports support legacy'
        for group in groups.split():
            self.assertTrue((app/group/'__init__.py').is_file(),group)
        code="""from pathlib import Path
from backend.app.auth import auth_settings
from backend.app.core import database, warehouse_scope
from backend.app.comparison import duplicate_check
for actual in (auth_settings.ROOT, database.ROOT, warehouse_scope.PROJECT_ROOT, duplicate_check.ROOT):
    assert Path(actual).resolve()==Path.cwd().resolve(),actual
assert warehouse_scope.STORAGE_ROOT == Path.cwd()/'data/warehouses'
"""
        env={k:v for k,v in os.environ.items() if not k.startswith('WAREHOUSE_')}
        subprocess.run([sys.executable,'-B','-c',code],cwd=ROOT,env=env,check=True)

    def test_single_backend_entry_and_no_route_list_rewrites(self):
        constructors = []
        for path in (ROOT/'backend/app').rglob('*.py'):
            for node in ast.walk(ast.parse(path.read_bytes())):
                if isinstance(node, ast.Call) and ast.unparse(node.func) in ('FastAPI', 'fastapi.FastAPI'):
                    constructors.append(path.name)
                if isinstance(node, (ast.Assign, ast.AugAssign, ast.Delete)):
                    targets = node.targets if hasattr(node, 'targets') else [node.target]
                    for target in targets:
                        self.assertNotIn('router.routes', ast.unparse(target), path.name)
        self.assertEqual(constructors, ['main.py'])
    def test_local_launcher_target_and_new_frontend_entry_exist(self):
        self.assertIn('backend.app.daily_api:app',(ROOT/'start_project.bat').read_text())
        self.assertTrue((ROOT/'frontend/src/app/AuthShell.jsx').is_file())
        self.assertTrue((ROOT/'frontend/src/features/camera/CameraPreview.jsx').is_file())
        self.assertTrue((ROOT/'frontend/src/styles/application.css').is_file())
    def test_every_relative_frontend_import_resolves(self):
        import re
        for path in (ROOT/'frontend/src').rglob('*'):
            if path.suffix not in {'.js','.jsx'}:continue
            for relative in re.findall(r'''(?:from\s*|import\s*)['"](\.[^'"\n]+)['"]''',path.read_text()):
                candidate=path.parent/relative
                self.assertTrue(any(Path(str(candidate)+suffix).is_file() for suffix in ('','.js','.jsx','.css')),str(path)+': '+relative)
    def test_vision_source_guard_and_ui_manifest_accept_current_tree(self):
        tool=load('layout_real_tool',ROOT/'tests/vision/run_real.py');conf=tool.manifest()
        self.assertEqual(tool.vision_guard(ROOT,conf['vision_sources']),conf['vision_sources'])
        self.assertTrue(tool.inspect_ui(ROOT,conf)['source_matches_spacing_update'])
        tool.load_harness(conf['harness'])
    def test_one_copy_of_each_cv_dataset_and_truth_bytes_are_preserved(self):
        files=list((ROOT/'tests/vision/datasets').glob('*.json'));self.assertEqual(len(files),2)
        raw=ROOT/'tests/vision/datasets/real_camera_20261117.json'
        self.assertEqual(hashlib.sha256(raw.read_bytes()).hexdigest(),'7551e961d3ed6c259f639e4142f763737f7778dfcfc36d2f07746e2c53a59f18')
        self.assertFalse((ROOT/'docs/cv_dataset_synthetic_20261113.json').exists())
        self.assertFalse((ROOT/'tools/detector_fix_20261117/fixtures/synthetic_20261113.json').exists())
    def test_load_suites_validate_entry_points_and_keep_historical_baselines(self):
        check=load('load_source_validation',ROOT/'tests/load/source_check.py')
        expected=json.loads((ROOT/'docs/project_layout.json').read_text())['backend_unchanged_sha256']
        for name in ['api_100','detection_gpu','duplicate_gpu']:
            p=ROOT/'tests/load'/name;self.assertEqual(json.loads((p/'baseline.json').read_text()),expected)
            check.verify(ROOT,p)
            with tempfile.TemporaryDirectory() as root, self.assertRaises(ValueError):
                check.verify(root,p)
            tree=ast.parse((p/'run.py').read_bytes());self.assertTrue(tree)
            self.assertIn('HERE.parents[2]',(p/'run.py').read_text())
    def test_local_camera_helper_validates_and_encodes_credentials(self):
        tool=load('layout_camera_helper',ROOT/'tools/camera_helpers.py')
        self.assertEqual(tool.camera_url('192.168.1.24:8081','admin','a:b@c'),'http://admin:a%3Ab%40c@192.168.1.24:8081/live.flv')
        for bad in ['http://127.0.0.1:8081','http://8.8.8.8','file:///tmp/private','http://host.invalid:8081','http://192.168.1.24:0']:
            with self.subTest(bad=bad),self.assertRaises(ValueError):tool.camera_url(bad)
    def test_camera_diagnostic_has_no_dependency_on_retired_gateway(self):
        p=ROOT/'tools'/'check_camera_1080.py';text=p.read_text()
        self.assertIn('tools/camera_helpers.py',text);self.assertNotIn('camera_bridge/',text)
        tool=load('layout_camera_probe',p);self.assertTrue(callable(tool.load_camera_helpers(ROOT).camera_url))
    def test_real_label_prepare_preserves_source_and_creates_page_in_temp_project(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);config=json.loads((ROOT/'tests/vision/real_camera_manifest_20261117.json').read_text())
            for name in config['vision_sources']:
                target=root/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes((ROOT/name).read_bytes())
            result=subprocess.run([sys.executable,'-B',str(ROOT/'tests/vision/run_real.py'),'--project',str(root),'--prepare','--without-markers'],text=True,capture_output=True)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertEqual(len(list((root/'docs').glob('real_camera_*/label_real.html'))),1)
            self.assertFalse((root/'data').exists())
    def test_role_catalog_has_notes_for_every_runtime_source_file(self):
        roles=json.loads((ROOT/'docs/file_roles.json').read_text())
        for root in [ROOT/'backend/app',ROOT/'frontend/src']:
            for p in root.rglob('*'):
                if p.suffix not in {'.py','.js','.jsx','.css'}:continue
                self.assertIn(p.relative_to(ROOT).as_posix(),roles)
        self.assertEqual(roles['backend/app/vision/box_analysis.py']['area'],'Xử lý ảnh/AI')

if __name__=='__main__':unittest.main(verbosity=2)
