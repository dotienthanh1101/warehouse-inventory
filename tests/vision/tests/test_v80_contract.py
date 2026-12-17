"""Run actual policy bodies without learned models; complements SQLite integration."""
import ast
import sys
import contextlib
from collections import defaultdict, Counter
from datetime import datetime,timezone
from uuid import uuid4
import hashlib
import json
import math
import os
import subprocess
import unittest
import tempfile
import logging
from types import SimpleNamespace
from collections import OrderedDict
from pathlib import Path
from unittest.mock import patch
import numpy as np

ROOT=Path(__file__).resolve().parents[3]
def functions(path, names, namespace):
    source=ROOT/path
    nodes=[n for n in ast.parse(source.read_text(encoding='utf-8')).body
           if isinstance(n,ast.FunctionDef) and n.name in names]
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(source),'exec'),namespace)
    return namespace

class V80Contract(unittest.TestCase):
    def setUp(self):
        paths = patch.object(sys, 'path', [str(ROOT/'tests/vision'), *sys.path])
        paths.start()
        self.addCleanup(paths.stop)

    def test_scene_envelope_is_recoverable_and_evidence_protects_closeups(self):
        from experimental_detector import _defer_scene_envelope
        wide = [1, 1, 98, 98]
        small = [20, 15, 55, 61]
        rows = [(wide, .6), (small, .7)]
        for markers, family, observations, count in [
                ([], 'bag', [], 1), ([{}], 'bag', [], 2),
                ([], 'primary', [], 2), ([], 'box', [(wide, .45)], 2)]:
            review = [{'region_id':'scene-review-1'}]
            evidence = [dict(family=family, bounds=wide, prompt_consensus='kept'),
                        dict(family='primary', bounds=small, prompt_consensus='kept')]
            kept = _defer_scene_envelope(rows, markers, 100, 100, observations, evidence, review)
            self.assertEqual(len(kept), count)
            if count == 1:
                self.assertEqual(kept, rows[1:])
                self.assertEqual(review[-1], dict(region_id='scene-review-2',
                                                   reason='near_full_frame', bounds=wide))
            else:
                self.assertEqual(len(review), 1)
        self.assertEqual(_defer_scene_envelope(rows[:1], [], 100, 100, [], evidence, []), rows[:1])
        self.assertEqual(_defer_scene_envelope(rows, [], 100, 100, [], evidence[:1], []), rows)

    def test_recovery_needs_disjoint_independent_evidence(self):
        from experimental_detector import _corroborated_regions
        rows = [([5,5,20,20],.6), ([30,30,50,50],.4)]
        box = [55,55,90,90]
        evidence = [dict(prompt_consensus='rejected', bounds=box, score=.4)] * 2
        def recover(anchors=rows, markers=None, observations=((box,.45),)):
            return _corroborated_regions(anchors, markers or [], 100, 100, observations, evidence)
        self.assertEqual(recover(), [(box,.4)])
        self.assertFalse(recover(markers=[{}]))
        self.assertFalse(recover(observations=[]))
        self.assertFalse(recover(anchors=rows+[(box,.7)]))
        self.assertFalse(recover(anchors=rows[:1]))
        edge = [1,55,30,90]
        evidence[0]['bounds'] = edge
        self.assertFalse(recover(observations=[(edge,.5)]))

    def test_pyramid_sampling_matches_reference_including_padding(self):
        import torch
        import experimental_detector as detector
        rng = torch.Generator().manual_seed(701)
        sizes = [(4, 5), (2, 3), (1, 2), (1, 1)]
        value = torch.randn(1, 29, 2, 8, generator=rng)
        points = torch.rand(1, 29, 2, 4, 4, 2, generator=rng) * 2 - .5
        weights = torch.rand(1, 29, 2, 4, 4, generator=rng)
        old = [x.clone() for x in (value, points, weights)]
        levels = []
        for i, (part, (h, w)) in enumerate(zip(value.split([20, 6, 2, 1], dim=1), sizes)):
            grid = 2 * points[0, :, :, i].transpose(0, 1) - 1
            plane = part.flatten(2).transpose(1, 2).reshape(2, 8, h, w)
            levels.append(torch.nn.functional.grid_sample(plane, grid, align_corners=False))
        values = torch.stack(levels, dim=-2).flatten(-2)
        expected = (values * weights.transpose(1, 2).reshape(2, 1, 29, 16)).sum(-1)
        actual = detector._sample_pyramid(value, sizes, points, weights)
        self.assertTrue(torch.equal(expected.reshape(1, 16, 29).transpose(1, 2), actual))
        for saved, current in zip(old, (value, points, weights)):
            self.assertTrue(torch.equal(saved, current))

    def test_sampling_falls_back_on_mismatch_or_unavailable_kernel(self):
        import torch
        import experimental_detector as detector
        def tensor(*shape):
            return SimpleNamespace(shape=shape, ndim=len(shape), dtype=torch.float32, is_cuda=True)
        args = (tensor(1, 9, 2, 8), None, [(3, 3)], None, tensor(1, 9, 2, 1, 4, 2),
                tensor(1, 9, 2, 1, 4), 64)
        original = torch.zeros(1)
        for outcome in (torch.ones(1), RuntimeError('unavailable')):
            state = {'enabled': None}
            forward = detector._verified_sampling(lambda *a: original, state)
            with torch.inference_mode(), patch.object(detector, '_sample_pyramid', side_effect=[outcome]) as kernel:
                self.assertIs(forward(*args), original)
                self.assertIs(state['enabled'], False)
                self.assertIs(forward(*args), original)
                kernel.assert_called_once()

    def test_backbone_reuses_only_equal_inputs_and_isolates_position_lists(self):
        import torch
        import experimental_detector as detector
        calls = []
        @detector._reuse_backbone
        def forward(pixels, mask):
            calls.append(True)
            return [pixels.sum()], [mask.sum()]
        pixels = torch.ones(2, 2)
        mask = torch.ones_like(pixels)
        token = detector._frame_features.set([])
        try:
            with torch.inference_mode():
                forward(pixels, mask)[1].append('extra')
                self.assertEqual(len(forward(pixels.clone(), mask.clone())[1]), 1)
                self.assertEqual(len(calls), 1)
                forward(pixels, mask + 1)
                forward(pixels + 1, mask + 1)
                forward(pixels.double() + 1, mask + 1)
                self.assertEqual(len(calls), 4)
        finally:
            detector._frame_features.reset(token)
        with torch.inference_mode():
            forward(pixels, mask)
            forward(pixels, mask)
        self.assertEqual(len(calls), 6)

    def test_frame_cache_released_after_failure(self):
        import experimental_detector as detector
        with patch.object(detector, '_analyze_frame', side_effect=RuntimeError('failure')):
            with self.assertRaises(RuntimeError):
                detector.analyze_frame(None)
        self.assertIsNone(detector._frame_features.get())

    def test_persistent_features_are_scoped_and_corruption_is_a_cache_miss(self):
        from backend.app.core import database, warehouse_scope
        from backend.app.comparison import visual_similarity as vs
        raw = np.asarray([0,1],dtype='<f4').tobytes()
        digest = hashlib.sha256(b'key'+raw).digest()
        with tempfile.TemporaryDirectory() as tmp, patch.object(warehouse_scope,'STORAGE_ROOT',Path(tmp)):
            with warehouse_scope.warehouse_scope('a'*32):
                database.initialize_database()
                with contextlib.closing(vs._feature_store()) as store:
                    vs._save_vectors(store,[('key',raw,digest)])
                with contextlib.closing(vs._feature_store()) as store:
                    np.testing.assert_array_equal(vs._cached_vector(store,'key',2),[0,1])
                    self.assertIsNone(vs._cached_vector(store,'key',3))
                    store.execute("UPDATE vectors SET vector=zeroblob(8)")
                    self.assertIsNone(vs._cached_vector(store,'key',2))
            with warehouse_scope.warehouse_scope('b'*32):
                database.initialize_database()
                with contextlib.closing(vs._feature_store()) as store:
                    self.assertIsNone(vs._cached_vector(store,'key',2))

    def test_exact_inputs_and_bounded_cache(self):
        ns=functions('backend/app/comparison/visual_similarity.py',{'_input_key','_remember'},
                     {'hashlib':hashlib,'np':np})
        key=ns['_input_key'];memo=ns['_remember'];a=np.zeros((3,4),np.uint8)
        self.assertEqual(key(a),key(a.copy()))
        self.assertNotEqual(key(a),key(a.reshape(4,3)))
        b=a.copy();b[0,0]=1
        self.assertNotEqual(key(a),key(b))
        self.assertNotEqual(key(a,b),key(b,a))
        cache=OrderedDict();calls=[]
        def calc():calls.append(1);return 'v'
        memo(cache,('warehouse-a','cuda',key(a)),calc,2)
        memo(cache,('warehouse-a','cuda',key(a)),calc,2)
        self.assertEqual(len(calls),1)
        memo(cache,('warehouse-b','cuda',key(a)),calc,2)
        memo(cache,('warehouse-a','cpu',key(a)),calc,2)
        self.assertEqual(len(calls),3);self.assertEqual(len(cache),2)
        with self.assertRaises(ValueError):
            memo(cache,'failed',lambda:(_ for _ in ()).throw(ValueError()),2)
        self.assertNotIn('failed',cache)

    def test_match_cache_capacity_for_100_images_and_byte_limit(self):
        ns=functions('backend/app/comparison/visual_similarity.py',{'_remember'},{})
        memo=ns['_remember'];cache=OrderedDict();calls=[]
        def calculate():
            calls.append(1)
            return np.zeros((100,2),np.float32),np.zeros((100,2),np.float32)
        for _ in range(2):
            for i in range(200):
                memo(cache,i,calculate,256,32*1024**2)
        self.assertEqual(len(calls),200)  # 100 images, two branches, one cold pass
        cache.clear()
        for i in range(3):memo(cache,i,calculate,256,3200)
        self.assertEqual(list(cache),[1,2])
        memo(cache,'oversized',lambda:(np.zeros(1000),np.zeros(1000)),256,3200)
        self.assertNotIn('oversized',cache)

    def test_cached_inference_skips_model_transfer_and_cpu_fallback(self):
        path=ROOT/'backend/app/comparison/visual_similarity.py'
        cls=next(n for n in ast.parse(path.read_text()).body if isinstance(n,ast.ClassDef) and n.name=='SimilarityEngine')
        calls=[]
        class OOM(Exception):pass
        model=SimpleNamespace(to=lambda device:calls.append(device))
        cuda=SimpleNamespace(is_available=lambda:True,mem_get_info=lambda:(2*1024**3,4*1024**3),OutOfMemoryError=OOM,empty_cache=lambda:None)
        torch=SimpleNamespace(cuda=cuda,inference_mode=contextlib.nullcontext)
        ns={'_model':lambda _:model,'_dependencies':lambda:torch,'LOG':logging.getLogger('v80-test')}
        exec(compile(ast.Module(body=[cls],type_ignores=[]),str(path),'exec'),ns)
        engine=ns['SimilarityEngine']()
        self.assertEqual(engine._infer('dino',lambda m,d,activate:'cached'),'cached')
        self.assertEqual(calls,[])
        def cold(m,d,activate):
            activate();activate();return 'computed'
        self.assertEqual(engine._infer('dino',cold),'computed')
        self.assertEqual(calls,['cuda','cpu'])
        calls.clear()
        def retry(m,d,activate):
            activate()
            if d=='cuda':raise OOM()
            return 'cpu result'
        self.assertEqual(engine._infer('dino',retry),'cpu result')
        self.assertEqual(calls,['cuda','cpu','cpu','cpu'])
        calls.clear()
        engine=ns['SimilarityEngine'](retain=True)
        for _ in range(10):
            engine._infer('dino',cold)
        self.assertEqual(calls,['cuda'])
        engine.release()
        self.assertEqual(calls,['cuda','cpu'])

    def test_scoped_evidence_rejects_links_and_outside_paths(self):
        from backend.app.core.warehouse_scope import checked_file
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'warehouse';root.mkdir()
            folder=root/'captures';folder.mkdir()
            good=folder/'good.jpg';good.write_bytes(b'fixture')
            self.assertEqual(checked_file(good,root),good)
            outside=Path(tmp)/'foreign.jpg';outside.write_bytes(b'foreign')
            with self.assertRaises(ValueError):checked_file(outside,root)
            with self.assertRaises(ValueError):checked_file(folder,root)
            try:
                (folder/'link.jpg').symlink_to(outside)
                (root/'linked').symlink_to(Path(tmp),target_is_directory=True)
            except OSError:
                self.skipTest('OS does not allow temporary symlinks')
            with self.assertRaises(ValueError):checked_file(folder/'link.jpg',root)
            with self.assertRaises(ValueError):checked_file(root/'linked'/'foreign.jpg',root)
            with self.assertRaises(ValueError):checked_file(folder/'..'/'captures'/'good.jpg',root)

    def test_authoritative_receipt_and_draft_snapshot_real_sqlite(self):
        from backend.app.core import database, warehouse_scope
        from backend.app.comparison import duplicate_repository as repo
        from backend.app.inventory.daily_inventory_service import create_day
        from backend.app.inventory.daily_session_service import create_daily_session
        with tempfile.TemporaryDirectory() as tmp, patch.object(warehouse_scope,'STORAGE_ROOT',Path(tmp)), warehouse_scope.warehouse_scope('a'*32):
            database.initialize_database()
            day=create_day({i:0 for i in range(1,31)})['day_id']
            sid=create_daily_session(day,'fixture')['session_id']
            def doc(rid):
                return dict(review_id=rid,session_id=sid,created_at='2026-01-01',image_url='/api/captures/a.jpg',
                    width=100,height=100,analysis={'markers':[]},
                    human_review={'boxes':[dict(box_id='b',marker_id=23,bounds=[0,0,90,90])],'excluded_regions':[]})
            recorded=doc('recorded')
            draft=doc('draft')
            # A forged reference in a draft must never create an apparent recorded instance.
            draft['duplicate_resolution']={'decisions':[{'box_id':'b','reference_instance_id':'inst'}]}
            with database.get_connection() as c:
                c.execute("INSERT INTO inventory_review_receipts VALUES (?,?,?,?,?,?,?,?,?)",
                          ('recorded',sid,1,'2026-01-01',1,recorded['image_url'],100,100,json.dumps(recorded)))
                c.execute("INSERT INTO inventory_box_instances VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          ('inst','recorded','b',23,0,0,90,90,'SP-023','fixture',''))
                c.commit()
            folder=Path(os.fspath(repo.REVIEW_DIR));folder.mkdir(parents=True,exist_ok=True)
            (folder/'recorded.json').write_text('{invalid cache',encoding='utf-8')
            (folder/'draft.json').write_text(json.dumps(draft),encoding='utf-8')
            current=doc('current')
            report=repo.load_session_history(sid,current)
            self.assertEqual(report['reference_receipts'],[{'review_id':'recorded','revision':1}])
            refs={r['review_id']:r for r in report['references']}
            self.assertEqual(refs['recorded']['instance_id'],'inst')
            self.assertIsNone(refs['draft']['instance_id'])
            self.assertEqual(refs['draft']['reference_state'],'draft')
            self.assertEqual([h['review_id'] for h in report['history_heads']],['draft'])
            self.assertEqual(repo.draft_history(sid,current,['recorded'])[1],report['history_heads'])
            (folder/'draft.json').write_text('[]',encoding='utf-8')
            with self.assertRaises(ValueError):repo.load_session_history(sid,current)

    def test_review_processor_reuses_only_verified_same_crop(self):
        class Tensor:
            def __init__(self,v):
                self.data=np.asarray(v);self.dtype=self.data.dtype;self.shape=self.data.shape
        class Processor:
            def __init__(self,mismatch=False):self.combined=0;self.mismatch=mismatch
            def __call__(self,images=None,text=None,**kw):
                out={'input_ids':Tensor([len(text) if images is not None or not self.mismatch else 0])}
                if images is not None:
                    self.combined+=1;out['pixel_values']=Tensor(images)
                return out
        for mismatch in (False,True):
            p=Processor(mismatch)
            ns=functions('backend/app/vision/box_analysis.py',{'_review_inputs','_same_processor_inputs'},
                dict(_processor=p,_review_processor_verified={},PROMPTS=('a','bb'),GENERAL_PROMPTS=('ccc','dddd'),
                     torch=SimpleNamespace(Tensor=Tensor,equal=lambda a,b:np.array_equal(a.data,b.data))))
            fn=ns['_review_inputs'];view=(0,0,100,100)
            for frame in ([1],[2]):
                cache={}
                first=fn(frame,view,2,cache);second=fn(frame,view,3,cache)
                self.assertEqual(first['pixel_values'].data.tolist(),frame)
                self.assertEqual(second['pixel_values'].data.tolist(),frame)
                self.assertEqual(second['input_ids'].data.tolist(),[4])
            self.assertEqual(p.combined,4 if mismatch else 3)
            # A different crop must not use the first crop's pixels.
            self.assertEqual(fn([9],(0,0,50,50),3,cache)['pixel_values'].data.tolist(),[9])

    def test_empty_first_recovery_view_skips_second_but_keeps_nested_fallback(self):
        from backend.app.vision.proposal_review_policy import recover
        anchor=(300,250,690,790);inner=(355,365,650,750)
        rows=[dict(prompt_consensus='kept',bounds=anchor,score=.7,family='box')]+[
            dict(prompt_consensus='kept',bounds=inner,score=.5,family=f) for f in ('primary','bag','container')]
        calls=[]
        def predict(view,variant):
            calls.append(variant)
            if variant!=0:self.fail('Second view cannot help an empty first view')
            return []
        result,trace=recover([anchor],1000,1000,predict,lambda b:True,lambda b:True,
            diagnostics=rows,nested_boundary=lambda b,a:True)
        self.assertEqual(calls,[0])
        self.assertEqual(result,[inner])
        self.assertEqual(len(trace['views']),1)

    def test_scene_fingerprint_reuses_only_readonly_arrays(self):
        ns=functions('backend/app/comparison/visual_similarity.py',{'_input_key','_scene_key'},
            {'np':np,'hashlib':hashlib})
        fn=ns['_scene_key'];gray=np.zeros((4,5),np.uint8);valid=np.ones_like(gray)
        branch={'gray':gray,'valid':valid}
        first=fn(branch);gray[0,0]=1
        self.assertNotEqual(first,fn(branch))
        gray.setflags(write=False);valid.setflags(write=False)
        key=fn(branch)
        self.assertEqual(fn(branch),key)
        self.assertIn('_fingerprint',branch)
        branch['gray']=np.zeros_like(gray);branch['gray'].setflags(write=False)
        self.assertNotEqual(fn(branch),key)

    def test_image_fingerprint_rejects_stale_or_missing_evidence(self):
        import re
        from backend.app.core.warehouse_scope import checked_file
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);image=root/'a.jpg';other=root/'b.jpg'
            image.write_bytes(b'current');other.write_bytes(b'history')
            ns=functions('backend/app/comparison/duplicate_check.py',{'verify_image_fingerprints'},
                {'hashlib':hashlib,'re':re,'checked_file':lambda p:checked_file(p,root),
                 '_image_path':lambda url:root/url.rsplit('/',1)[-1]})
            verify=ns['verify_image_fingerprints']
            report={'image_url':'/api/captures/a.jpg','results':[{'comparisons':[{'reference_image_url':'/api/captures/b.jpg'}]}],
                    'image_fingerprints':{'/api/captures/a.jpg':hashlib.sha256(b'current').hexdigest(),
                                          '/api/captures/b.jpg':hashlib.sha256(b'history').hexdigest()}}
            verify(report)
            other.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'đã thay đổi'):verify(report)
            other.write_bytes(b'history');image.unlink()
            with self.assertRaisesRegex(ValueError,'không còn sẵn có'):verify(report)
            image.write_bytes(b'current')
            del report['image_fingerprints']['/api/captures/b.jpg']
            with self.assertRaisesRegex(ValueError,'Thiếu dấu'):verify(report)

    def test_public_report_preserves_scalar_evidence_and_local_points(self):
        fn=functions('backend/app/comparison/duplicate_check.py',{'public_check_report'}, {})['public_check_report']
        c={'reference_image_url':'a','appearance':{'original':.8,'masked':.9},
           'matched_points_new':[[1,2]],'matched_points_recorded':[[3,4]],
           'branches':{'masked':{'inliers':12,'matched_points_new':[[1,2]]}},
           'original_nonlabel_geometry':{'inliers':13,'matched_points_recorded':[[3,4]]}}
        report={'results':[{'comparisons':[c],'automatic_reference':c,'box_id':'b'}]}
        compact=fn(report);row=compact['results'][0]
        self.assertEqual(row['comparisons'][0]['appearance'],c['appearance'])
        self.assertEqual(row['automatic_reference']['branches']['masked'],{'inliers':12})
        self.assertEqual(row['automatic_reference']['original_nonlabel_geometry'],{'inliers':13})
        self.assertNotIn('matched_points_new',row['automatic_reference'])
        self.assertEqual(c['matched_points_new'],[[1,2]])
        self.assertEqual(c['branches']['masked']['matched_points_new'],[[1,2]])

    def test_osd_configuration(self):
        fn=functions('backend/app/comparison/visual_similarity.py',{'osd_region'},{'os':os,'json':json,'math':math})['osd_region']
        with patch.dict(os.environ,{},clear=True):self.assertEqual(fn(),(0,0,330/1920,70/1080))
        for raw,expected in [('null',None),('[0.8,0,1,0.1]',(.8,0,1,.1))]:
            with patch.dict(os.environ,{'WAREHOUSE_OSD_REGION':raw}):self.assertEqual(fn(),expected)
        for raw in ['bad','[0,0,2,1]','[1,0,0,1]','[0,0,NaN,1]']:
            with patch.dict(os.environ,{'WAREHOUSE_OSD_REGION':raw}),self.assertRaises(ValueError):fn()

    def test_actual_report_blocks_unrecorded_reference_and_errors(self):
        class Engine:
            devices={'mock'}
            def embed(self,scene,boxes):return {b['box_id']:{} for b in boxes}
            def match_scenes(self,a,b):return {}
        @contextlib.contextmanager
        def engine():yield Engine()
        for state,instance,error,expected,allowed in [
            ('draft',None,False,'suspected',False),
            ('recorded','a',False,'suspected',True),
            ('recorded','a',True,'error',False)]:
            ref=dict(comparison_id='c',instance_id=instance,review_id='before',source_box_id='b',marker_id=23,
                     reference_state=state,recorded_at='2026-12-08',image_url='old',width=100,height=100,
                     bounds=[0,0,90,90],image_markers=[],excluded_regions=[])
            history=dict(references=[ref],history_issues=[],reference_receipts=[],history_heads=[],capture_count=1,receipt_count=1)
            result=dict(outcome='not_evaluable' if error else 'suspected_duplicate',note='fixture',inliers=0,
                        appearance={'original':.9,'masked':.9},quality={'new':{'quality_ok':True},'recorded':{'quality_ok':True}},
                        evaluation_status='comparison_error' if error else 'usable')
            ns=functions('backend/app/comparison/duplicate_check.py',{'_base','_comparison_rank','_failed','visual_candidate','automatic_reference','create_check'},
                dict(defaultdict=defaultdict,datetime=datetime,timezone=timezone,uuid4=uuid4,math=math,
                ENGINE_VERSION='fixture',LOW_SIM=.4,HIGH_SIM=.75,MODEL_ID='fixture',validate_review=lambda d:None,
                review_fingerprint=lambda d:'f',load_session_history=lambda *a:history,_load=lambda *a:None,
                prepare_scene=lambda *a:{},prepare_comparison_boxes=lambda *a:None,surface_metadata=lambda *a:{},
                comparison_engine=engine,save_check=lambda d:None,compare_regions=lambda *a:result.copy()))
            doc=dict(review_id='current',revision=1,width=100,height=100,image_url='new',analysis={'markers':[]},
                     human_review={'boxes':[dict(box_id='b',bounds=[0,0,90,90],marker_id=23)]})
            row=ns['create_check']('s',doc)['results'][0]
            self.assertEqual((row['decision_state'],row['manual_zero_allowed']),(expected,allowed))

    def test_overlap_rectangle_cache_matches_uncached_geometry(self):
        fn=functions('backend/app/comparison/visual_similarity.py',{'bounds','shared_regions'},
                     {'math':math})['shared_regions']
        boxes=[{'bounds':[0,0,50,50]},{'bounds':[20,20,70,70]},{'bounds':[50,50,90,90]}]
        scene={'image':np.zeros((100,100,3)),'comparison_boxes':boxes}
        before=[list(fn(scene,b)) for b in boxes]
        scene['_comparison_rectangles']=tuple(tuple(b['bounds']) for b in boxes)
        scene['_shared_rectangles']={}
        for _ in range(2):self.assertEqual([list(fn(scene,b)) for b in boxes],before)
        self.assertEqual(len(scene['_shared_rectangles']),3)
        self.assertEqual(before[0],[(20,20,50,50)])
        # An external, non-prepared diagnostic scene may change its boxes.
        scene.pop('_comparison_rectangles');scene.pop('_shared_rectangles')
        scene['comparison_boxes']=boxes[:1]
        self.assertEqual(list(fn(scene,boxes[0])),[])

    def test_duplicate_cap_rejects_more_exclusions_than_recorded(self):
        version='dinov2-loftr-exclusive-regions-v6'
        rows=[{'box_id':b,'decision_state':'suspected','manual_zero_allowed':True,
               'requires_human_decision':True,'automatic_reference':None} for b in ('a','b')]
        doc={'review_id':'r','revision':1,'human_review':{'boxes':rows}}
        report=dict(session_id='s',review_id='r',review_revision=1,review_fingerprint='f',
            reference_receipts=[],history_heads=[],comparison_version=version+':appearance-first-v5',
            recorded_instance_count=1,results=rows)
        fn=functions('backend/app/comparison/duplicate_check.py',{'validate_decisions'},
            dict(load_check=lambda _:report,review_fingerprint=lambda _:'f',current_reference_heads=lambda *_:[],
                 draft_history=lambda *_:(None,[]),verify_image_fingerprints=lambda _:None,ENGINE_VERSION=version))['validate_decisions']
        ds=[dict(box_id=b['box_id'],decision='duplicate',reference_instance_id=None,note='confirmed') for b in rows]
        with self.assertRaisesRegex(ValueError,'vượt số kiện'):fn(None,'s',doc,'c',ds)
        report['recorded_instance_count']=2
        self.assertEqual(len(fn(None,'s',doc,'c',ds)[1]),2)
        # Check the actual React confirmation gate against the same excess.
        source=(ROOT/'frontend/src/features/inventory/InventoryWorkspace.jsx').read_text()
        frag=source[source.index('  const checkCurrent ='):source.index('  const canConfirm =')]
        js='const {review,duplicateCheck,sessionId,editor,boxDecisions}=JSON.parse(process.argv[1]);'+frag+'console.log(JSON.stringify({decisionsComplete}));'
        for limit,expected in [(1,False),(2,True)]:
            report['recorded_instance_count']=limit
            data=dict(review=doc,duplicateCheck=report,sessionId='s',editor={'boxes':rows},boxDecisions={d['box_id']:d for d in ds})
            self.assertEqual(json.loads(subprocess.check_output(['node','-e',js,json.dumps(data)],text=True))['decisionsComplete'],expected)

    def test_frontend_and_backend_agree_on_manual_zero_and_error(self):
        version='dinov2-loftr-exclusive-regions-v6'
        report={'session_id':'s','review_id':'r','review_revision':1,'review_fingerprint':'f','reference_receipts':[],
                'history_heads':[],'recorded_instance_count':1,'comparison_version':version+':appearance-first-v5'}
        ns=functions('backend/app/comparison/duplicate_check.py',{'validate_decisions'},
             dict(load_check=lambda _:report,review_fingerprint=lambda _:'f',current_reference_heads=lambda *_:[],
                  draft_history=lambda *_:(None,[]),verify_image_fingerprints=lambda _:None,ENGINE_VERSION=version))
        source=(ROOT/'frontend/src/features/inventory/InventoryWorkspace.jsx').read_text(encoding='utf-8')
        frag=source[source.index('  const checkCurrent ='):source.index('  const canConfirm =')]
        js='const {review,duplicateCheck,sessionId,editor,boxDecisions}=JSON.parse(process.argv[1]);'+frag+'console.log(JSON.stringify({checkCurrent,decisionsComplete}));'
        for state,allowed,selected,decision,ref,expected in [
            ('new',False,None,'new',None,True),
            ('new',False,None,'duplicate',None,False),
            ('suspected',False,None,'duplicate',None,False),
            ('suspected',True,None,'duplicate',None,True),
            ('suspected',True,None,'new',None,True),
            ('error',True,None,'new',None,False),
            ('error',True,None,'duplicate',None,False),
            ('suspected',False,{'can_mark_duplicate':False},'duplicate',None,False),
            ('suspected',True,{'can_mark_duplicate':True,'reference_instance_id':'a'},'duplicate','a',True),
            ('suspected',True,{'can_mark_duplicate':True,'reference_instance_id':'a'},'duplicate',None,False)]:
            row={'box_id':'b','decision_state':state,'manual_zero_allowed':allowed,'requires_human_decision':state!='new','automatic_reference':selected}
            report['results']=[row]
            doc={'review_id':'r','revision':1,'human_review':{'boxes':[row]}}
            ds={'box_id':'b','decision':decision,'reference_instance_id':ref,'note':'confirmed'}
            with self.subTest(state=state,decision=decision,ref=ref,allowed=allowed):
                try:
                    _,result=ns['validate_decisions'](None,'s',doc,'c',[ds]);actual=True
                    if decision=='duplicate' and ref is None:self.assertTrue(result[0]['manual_unlinked'])
                except ValueError:actual=False
                self.assertEqual(actual,expected)
                data=dict(review=doc,duplicateCheck=report,sessionId='s',editor={'boxes':[row]},boxDecisions={'b':ds})
                result=json.loads(subprocess.check_output(['node','-e',js,json.dumps(data)],text=True))
                self.assertEqual(result['decisionsComplete'],expected)

    def test_best_reference_for_weak_evidence_and_cross_id(self):
        ns=functions('backend/app/comparison/duplicate_check.py',{'visual_candidate','automatic_reference'},dict(math=math,HIGH_SIM=.75))
        def candidate(cid,score,quality=False):
            return dict(comparison_id=cid,reference_instance_id=cid,can_mark_duplicate=True,
                evaluation_status='insufficient_surface',appearance={'original':score,'masked':score},
                quality={'new':{'quality_ok':quality},'recorded':{'quality_ok':quality}},inliers=0)
        best=ns['automatic_reference']([candidate('a',.2),candidate('b',.55),candidate('c',.3)])
        self.assertEqual(best['comparison_id'],'b')
        self.assertTrue(best['weak_evidence'])
        self.assertTrue(best['can_mark_duplicate'])
        self.assertIsNone(ns['automatic_reference']([dict(candidate('a',.9),evaluation_status='comparison_error')]))
        self.assertFalse(ns['automatic_reference']([candidate('a',.7),candidate('b',.71)])['can_mark_duplicate'])

    def test_first_picture_overlap_and_weak_history_policy(self):
        calls=[]
        class Engine:
            devices={'mock'}
            def embed(self,scene,boxes):return {b['box_id']:{'quality':{'quality_ok':False}} for b in boxes}
            def match_scenes(self,a,b):calls.append('geometry');return {}
        @contextlib.contextmanager
        def engine():yield Engine()
        ref=dict(comparison_id='c',instance_id='a',review_id='before',source_box_id='b',marker_id=23,
                 reference_state='recorded',recorded_at='2026-12-08',image_url='old',width=100,height=100,
                 bounds=[0,0,90,90],image_markers=[],excluded_regions=[])
        history=dict(references=[],history_issues=[],reference_receipts=[],history_heads=[],capture_count=0,receipt_count=0)
        result=dict(outcome='not_evaluable',note='fixture',inliers=0,appearance={'original':.3,'masked':.4},
                    quality={'new':{'quality_ok':False},'recorded':{'quality_ok':False}},evaluation_status='insufficient_surface')
        ns=functions('backend/app/comparison/duplicate_check.py',{'_base','_comparison_rank','_failed','visual_candidate','automatic_reference','create_check'},
            dict(defaultdict=defaultdict,datetime=datetime,timezone=timezone,uuid4=uuid4,math=math,
            ENGINE_VERSION='fixture',LOW_SIM=.4,HIGH_SIM=.75,MODEL_ID='fixture',validate_review=lambda d:None,
            review_fingerprint=lambda d:'f',load_session_history=lambda *a:history,_load=lambda *a:None,
            prepare_scene=lambda *a:{},prepare_comparison_boxes=lambda *a:None,surface_metadata=lambda *a:{},
            comparison_engine=engine,save_check=lambda d:None,compare_regions=lambda *a:result.copy()))
        doc=dict(review_id='current',revision=1,width=100,height=100,image_url='new',analysis={'markers':[]},
                 human_review={'boxes':[dict(box_id='b',bounds=[0,0,90,90],marker_id=23),
                                        dict(box_id='c',bounds=[20,20,60,60],marker_id=24)]})
        rows=ns['create_check']('s',doc)['results']
        self.assertEqual([r['decision_state'] for r in rows],['new','new'])
        self.assertEqual(calls,[])
        history.update(references=[ref],capture_count=1,receipt_count=1)
        rows=ns['create_check']('s',doc)['results']
        self.assertEqual([r['decision_state'] for r in rows],['suspected','suspected'])
        self.assertEqual(calls,['geometry'])
        self.assertTrue(all(r['automatic_reference']['weak_evidence'] for r in rows))
        history['history_issues']=['broken']
        self.assertEqual([r['decision_state'] for r in ns['create_check']('s',doc)['results']],['error','error'])


    def test_saved_box_list_overrides_detector_suggestions(self):
        import copy
        ns=functions('backend/app/inventory/box_inventory_service.py',{'validate_review','marker_inside_box'},
                     dict(Counter=Counter,math=math))
        validate=ns['validate_review']
        box=dict(box_id='manual-1',bounds=[10,10,70,70],marker_id=23,reviewed=True,note='')
        doc=dict(review_id='r',revision=2,width=100,height=100,image_url='/api/captures/r.jpg',
                 analysis={'markers':[],'scene_review':[{'region_id':'ignored'},{'region_id':'included'}]},
                 human_review={'revision':2,'boxes':[box],'assignments':{},'dismissed_scene_regions':[]})
        self.assertEqual(validate(doc)['box_count'],1)
        second=dict(box,box_id='included',bounds=[75,75,95,95])
        doc['human_review']['boxes'].append(second)
        self.assertEqual(validate(doc)['box_count'],2)
        dismissed=functions('backend/app/inventory/review_api.py',{'dismissed_scene_regions_for_save'}, {})['dismissed_scene_regions_for_save']
        self.assertEqual(dismissed(doc,[SimpleNamespace(**b) for b in doc['human_review']['boxes']]),['ignored'])
        for change in ('unreviewed','missing_id','duplicate_bounds','unsaved_revision'):
            bad=copy.deepcopy(doc)
            if change=='unreviewed':bad['human_review']['boxes'][0]['reviewed']=False
            elif change=='missing_id':bad['human_review']['boxes'][0]['marker_id']=None
            elif change=='duplicate_bounds':bad['human_review']['boxes'][1]['bounds']=box['bounds']
            else:bad['human_review']['revision']=1
            with self.subTest(change=change),self.assertRaises(ValueError):validate(bad)

    def test_save_correction_persists_only_selected_box_list(self):
        import copy
        document=dict(review_id='r',revision=1,width=100,height=100,image_url='/api/captures/r.jpg',
                     analysis={'markers':[],'scene_review':[{'region_id':'unused'},{'region_id':'selected'}]},
                     human_review={'excluded_regions':[{'region_id':'mask','bounds':[1,1,2,2]}]})
        selected=dict(box_id='selected',bounds=[10,10,70,70],marker_id=23,reviewed=True,note='')
        class Box(SimpleNamespace):
            def model_dump(self,mode='json'):return vars(self).copy()
        correction=SimpleNamespace(revision=1,boxes=[Box(**selected)],assignments={},note='',
                                   excluded_regions=None,dismissed_scene_regions=[])
        writes=[]
        ns=dict(Counter=Counter,datetime=datetime,timezone=timezone,
                review_lock=contextlib.nullcontext(),read_review=lambda rid:copy.deepcopy(document),
                get_review_receipt=lambda rid:None,validate_correction=lambda doc,request:None,
                actor_snapshot=lambda identity:identity,save_review=lambda doc:writes.append(copy.deepcopy(doc)),
                CorrectionRequest=object,Response=object,Request=object)
        source=ROOT/'backend/app/inventory/review_api.py'
        nodes=[n for n in ast.parse(source.read_text(encoding='utf-8')).body
               if isinstance(n,ast.FunctionDef) and n.name in ('dismissed_scene_regions_for_save','save_correction')]
        for n in nodes:n.decorator_list=[]
        exec(compile(ast.Module(body=nodes,type_ignores=[]),str(source),'exec'),ns)
        response=SimpleNamespace(headers={});request=SimpleNamespace(state=SimpleNamespace(identity={'user_id':'u'}))
        saved=ns['save_correction']('r',correction,response,request)
        self.assertEqual(saved['revision'],2)
        self.assertEqual(saved['human_review']['boxes'],[selected])
        self.assertEqual(saved['human_review']['dismissed_scene_regions'],['unused'])
        self.assertEqual(saved['human_review']['excluded_regions'],document['human_review']['excluded_regions'])
        self.assertEqual(saved['human_review']['summary']['box_count'],1)
        self.assertEqual(saved['correction_history'][-1],saved['human_review'])
        self.assertEqual(writes,[saved])
        self.assertFalse(saved['inventory_recorded'])
        self.assertEqual(response.headers['Cache-Control'],'no-store')
        validate=functions('backend/app/inventory/box_inventory_service.py',{'validate_review','marker_inside_box'},
                           dict(Counter=Counter,math=math))['validate_review']
        self.assertEqual(validate(saved)['box_count'],1)
