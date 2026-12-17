"""V5 vs candidate integration with controlled model/ArUco inputs."""
import importlib
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np

A=[300,250,690,790]
N=[355,365,650,750]
FULL=[1,1,999,999]


class Candidate(unittest.TestCase):
    def setUp(self):
        self.marker=False
        self.img=np.zeros((1000,1000,3),dtype=np.uint8)
        self.img[N[1]:N[3],N[0]:N[2]]=230
        self.rows=[]
        self.proposals=[]
        def markers(_):
            return ([np.array([[[25,25],[40,25],[40,40],[25,40]]])],np.array([[7]]),[]) if self.marker else ([],None,[])
        aruco=types.SimpleNamespace(DetectorParameters=types.SimpleNamespace,DICT_4X4_250=0,
            ArucoDetector=lambda *a:types.SimpleNamespace(detectMarkers=markers),
            getPredefinedDictionary=lambda d:d)
        cv=types.SimpleNamespace(error=type('FakeCVError',(Exception,),{}),aruco=aruco,cvtColor=lambda f,_:f,COLOR_BGR2GRAY=0,
            intersectConvexConvex=lambda *args:(1,None),convexHull=lambda p:p)
        tr=types.SimpleNamespace(AutoConfig=None,AutoModelForZeroShotObjectDetection=None,AutoProcessor=None)
        # Use the installed source's explicit legacy path, not a sibling update tree.
        spec=importlib.util.spec_from_file_location('backend.app.vision._detector_test_fixture',Path(__file__).resolve().parents[2]/'backend/app/vision/box_analysis.py')
        self.new=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'cv2':cv,'torch':types.ModuleType('torch'),
                      'torchvision.ops':types.SimpleNamespace(nms=None),'transformers':tr}):
            spec.loader.exec_module(self.new)
        self.old=types.SimpleNamespace(analyze_frame=lambda frame:self.new.analyze_frame(frame,refine_review=False))
        def propose(frame,diagnostic,markers):
            diagnostic.extend(self.rows)
            return list(self.proposals)
        self.new._propose=propose
        self.new.refine_proposals=lambda frame,proposals,markers,diagnostics:proposals
        self.new.surface_evidence=lambda *args:dict(reliable=True,empty=False,marker_only=False)
        self.model_calls=[]
        def predict(frame,view,variant,cache=None):
            self.model_calls.append(variant)
            if variant>=2:return []
            l,t=view[:2]
            return [([N[0]-l,N[1]-t,N[2]-l,N[3]-t],.7)]
        self.new._predict_review_region=predict

    def normalize(self,analysis):
        return {k:v for k,v in analysis.items() if k not in ('analysis_version','detection_diagnostics')}

    def comparison_suppressed_input(self):
        self.proposals=[(A,.6)]
        self.rows=[dict(prompt_consensus='kept',bounds=b,score=s,family=f)
            for b,s,f in [(A,.6,'box'),(N,.4,'primary'),(N,.4,'bag')]]

    def test_marker_protects_closeup_and_existing_count(self):
        self.marker=True
        self.proposals=[(FULL,.7)]
        self.assertEqual(self.normalize(self.old.analyze_frame(self.img)),self.normalize(self.new.analyze_frame(self.img)))
        self.assertEqual(self.new.analyze_frame(self.img)['summary']['proposed_counts_by_marker_id'],{7:1})
        self.assertTrue(all(v>=2 for v in self.model_calls))

    def test_consistent_empty_texture_is_discarded_without_review_button(self):
        self.proposals=[(FULL,.7)]
        x,y=np.meshgrid(np.arange(1000),np.arange(1000))
        tile=(125+58*np.sin(2*np.pi*x/20)+20*np.sin(2*np.pi*y/20)).astype(np.uint8)
        frame=np.repeat(tile[:,:,None],3,axis=2)
        new=self.new.analyze_frame(frame)
        self.assertEqual(new['boxes'],[])
        self.assertNotIn('scene_review',new)
        self.assertTrue(new['empty_background_detected'])
        self.assertIn('Không phát hiện kiện trong ảnh.',new['warnings'])
        self.assertTrue(any(d.get('proposal_review')=='discarded_empty_full_frame'
                            for d in new['detection_diagnostics']))
        frame[300:700,260:740]=20
        self.assertEqual(len(self.new.analyze_frame(frame)['scene_review']),1)

    def test_full_frame_is_retained_for_manual_restoration_without_count(self):
        self.proposals=[(FULL,.7)]
        old=self.old.analyze_frame(self.img)
        new=self.new.analyze_frame(self.img)
        self.assertEqual(old['boxes'][0]['bounds'],new['scene_review'][0]['bounds'])
        self.assertEqual((new['boxes'],new['summary']['proposed_counts_by_marker_id']),([],{}))
        self.assertTrue(all(v>=2 for v in self.model_calls))

    def test_suppressed_unit_returns_pending(self):
        self.comparison_suppressed_input()
        old=self.old.analyze_frame(self.img)
        new=self.new.analyze_frame(self.img)
        self.assertEqual(len(old['boxes']),1)
        self.assertEqual(len(new['boxes']),2)
        self.assertEqual(new['boxes'][1]['bounds'],N)
        self.assertEqual(new['boxes'][1]['status'],'unresolved')
        self.assertEqual(new['summary']['proposed_counts_by_marker_id'],{})
        self.assertIn('bị che',new['boxes'][1]['warnings'][0])
        self.assertEqual([v for v in self.model_calls if v<2],[0,1])

    def test_fast_path_skips_model_without_v5_witness(self):
        self.proposals=[(A,.7)]
        self.new.analyze_frame(self.img)
        self.assertTrue(all(v>=2 for v in self.model_calls))
        self.assertEqual(self.normalize(self.old.analyze_frame(self.img)),self.normalize(self.new.analyze_frame(self.img,refine_review=False)))

    def test_extra_model_failure_leaves_v5_boxes(self):
        self.comparison_suppressed_input()
        with patch.object(self.new,'_predict_review_region',side_effect=RuntimeError('mock')):
            new=self.new.analyze_frame(self.img)
        self.assertEqual(new['boxes'],self.old.analyze_frame(self.img)['boxes'])
        self.assertTrue(any(d.get('proposal_review')=='v5_fallback' for d in new['detection_diagnostics']))
        self.assertFalse(new['inventory_recorded'])

    def test_wide_box_sharing_marker_defers_only_wide_box(self):
        self.marker=True
        small=[20,20,420,820]
        self.proposals=[(small,.55),(FULL,.28)]
        self.rows=[dict(surface_filter='kept',bounds=b,reliable=r)
                   for b,r in [(small,True),(FULL,False)]]
        old=self.old.analyze_frame(self.img)
        new=self.new.analyze_frame(self.img)
        self.assertEqual(len(old['boxes']),2)
        self.assertEqual([b['bounds'] for b in new['boxes']],[small])
        self.assertEqual(new['scene_review'][0]['reason'],'covered_marker_frame')
        self.assertEqual(new['boxes'][0]['status'],'proposed_with_warning')
        self.assertEqual(new['markers'][0]['status'],'assigned_with_warning')
        self.assertTrue(all(v>=2 for v in self.model_calls))

    def test_two_markers_or_uncorroborated_wide_box_are_preserved(self):
        from backend.app.vision.proposal_review_candidate import refine_for_review
        tight=[20,20,420,820]
        proposals=[(tight,.55),(FULL,.28)]
        markers=[{'corners':[[25,25],[40,25],[40,40],[25,40]]}]
        for detections,rows in [
            (markers*2,[dict(surface_filter='kept',bounds=b,reliable=r)
                        for b,r in [(tight,True),(FULL,False)]]),
            (markers,[])
        ]:
            self.assertEqual(refine_for_review(self.img,proposals,detections,rows,None,None),
                             (proposals,[],set()))

    def test_complementary_strips_need_seam_and_surface_pattern(self):
        from backend.app.vision.proposal_review_candidate import refine_for_review
        upper,lower=[1,1,999,510],[1,490,999,999]
        proposals=[(upper,.4),(lower,.36)]
        rows=[dict(surface_filter='kept',bounds=upper,reliable=False,foreground_fraction=0),
              dict(surface_filter='kept',bounds=lower,reliable=True,interior_spread=18)]
        frame=np.full_like(self.img,100)
        frame[:500,:]=160
        out,review,_=refine_for_review(frame,proposals,[],rows[:],None,None)
        self.assertEqual(out,[])
        self.assertEqual([r['reason'] for r in review],['background_strips']*2)
        self.assertEqual(refine_for_review(frame,[proposals[0]],[],rows[:],None,None)[0],
                         [proposals[0]])
        frame[:,500:]=120  # a seam only across half the width
        self.assertEqual(refine_for_review(frame,proposals,[],rows[:],None,None)[0],proposals)
        rows[1]['interior_spread']=45  # stronger evidence of a separate textured unit
        frame[:500,:]=160
        frame[500:,:]=100
        self.assertEqual(refine_for_review(frame,proposals,[],rows,None,None)[0],proposals)

    def test_recording_guard_requires_manual_mark_and_product(self):
        from backend.app.inventory.box_inventory_service import validate_review
        human={'revision':1,'assignments':{},'boxes':[
            {'box_id':'scene-review-1','bounds':FULL,'marker_id':None,'reviewed':False}]}
        d={'review_id':'guard','revision':1,'analysis':{'markers':[]},'human_review':human,
           'width':1000,'height':1000,'image_url':'/api/captures/mock.jpg'}
        with self.assertRaisesRegex(ValueError,'chưa được đánh dấu'):
            validate_review(d)
        human['boxes'][0]['reviewed']=True
        with self.assertRaisesRegex(ValueError,'chưa có ID'):
            validate_review(d)
        human['boxes'][0]['marker_id']=7
        self.assertEqual(validate_review(d)['counts_by_marker_id'],{7:1})


if __name__=='__main__':
    unittest.main()
