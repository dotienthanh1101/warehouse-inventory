from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import unittest
from unittest.mock import patch, Mock

import cv2
import numpy as np

VISION = Path(__file__).resolve().parents[1]
with patch.object(sys,'path',[str(VISION),str(VISION/'qualification'),*sys.path]):
    import combined_candidate as combined
    import surface
    import identity
    import warehouse
    import check


class CombinedTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((120,120,3),np.uint8)
        self.region = dict(bounds=[1,1,110,110],status='unresolved',box_id='a',marker_ids=[],
                           suggested_marker_id=None,warnings=[])
        self.original = dict(boxes=[self.region],markers=[],warnings=[],summary={},
                             width=120,height=120,requires_attention=False)
        self.detector = Mock()
        self.detector.analyze_frame.return_value = self.original

    def run_frame(self,**mock_args):
        model = Mock()
        with patch.object(combined.parallel_codes,'read_extra',**mock_args),ThreadPoolExecutor(1) as pool:
            result = combined.Candidate(self.detector,model,pool).analyze_frame(self.frame)
        model.predict.assert_not_called()
        return result

    def test_no_overlap_skips_segmentation(self):
        self.assertEqual(combined.overlapping([self.region,dict(bounds=[110,1,115,50])]),[])
        self.assertEqual(combined.overlapping([self.region,dict(bounds=[109,1,115,50])]),[0,1])

    def test_code_failure_keeps_existing_result(self):
        out = self.run_frame(side_effect=cv2.error('optional scan'))
        self.assertEqual(out['optional_fallback'],['codes'])
        self.assertEqual(out['boxes'],self.original['boxes'])

    def test_extra_id_does_not_mutate_original_or_mask(self):
        pts=np.float32([[15,15],[25,15],[25,25],[15,25]])
        result = self.run_frame(return_value=[(4,pts)])
        self.assertEqual(result['markers'][0]['marker_id'],4)
        self.assertEqual(result['comparison_markers'],[])
        self.assertEqual(result['boxes'][0]['status'],'proposed_with_warning')
        self.assertIsNone(self.region['suggested_marker_id'])

    def test_optional_segmentation_fails_closed(self):
        self.original['boxes'].append(dict(self.region,box_id='b'))
        model = Mock()
        model.predict.side_effect = RuntimeError('optional model')
        with patch.object(combined.parallel_codes,'read_extra',return_value=[]),ThreadPoolExecutor(1) as pool:
            result = combined.Candidate(self.detector,model,pool).analyze_frame(self.frame)
        self.assertEqual(result['optional_fallback'],['polygon'])
        self.assertEqual(result['review_polygons'],{})
        self.assertEqual(result['boxes'],self.original['boxes'])

    def test_planar_surface_must_not_extend_out_of_bounds(self):
        frame = np.full((180,180,3),40,np.uint8)
        shape = np.int32([[30,30],[150,30],[150,150],[85,150]])
        cv2.fillConvexPoly(frame,shape,(42,90,170))
        self.assertIsNotNone(surface.planar(frame,[30,30,151,151]))
        self.assertIsNone(surface.planar(frame,[30,30,130,151]))
        self.assertIsNone(surface.planar(np.zeros_like(frame),[20,20,160,160]))

    def test_hybrid_only_sends_unresolved_boxes_to_cnn(self):
        frame = np.full((180,180,3),40,np.uint8)
        cv2.fillConvexPoly(frame,np.int32([[30,30],[150,30],[150,150],[85,150]]),(42,90,170))
        model = Mock()
        fallback = dict(bounds=[0,0,15,15],polygon=[])
        model.predict.return_value = [fallback]
        outputs = surface.Hybrid(model).predict(frame,[fallback['bounds'],[30,30,151,151]])
        self.assertEqual(model.predict.call_args.args[1],[fallback['bounds']])
        self.assertEqual(outputs[0],fallback)
        self.assertEqual(outputs[1]['score_kind'],'geometric_checks')

    def test_rank_swap_cannot_hide_lost_reference(self):
        hit = dict(truth='repeat',correct=True,manual=True,false_auto_new=False)
        miss = dict(hit,correct=False)
        counts = identity.compare({'a':hit,'b':miss},{'a':miss,'b':hit})
        self.assertEqual((counts['lost'],counts['gained']),(1,1))
        with self.assertRaises(ValueError):
            identity.compare({'a':hit},{})

    def test_candidate_clear_unmatched_is_rejected(self):
        out = dict(predicted=[[0,0,30,30]],matches=[],assigned=[7],marker_ids=[7],
                   states=['proposed'],masks=[],optional_fallback=[],ms=9)
        row = dict(original=dict(out,ms=10),trial=out,expected=[],expected_codes=[7])
        self.assertIn('clear_unmatched_box',check.regression(row))

    def test_release_rejects_changed_masks(self):
        out = dict(predicted=[],matches=[],assigned=[],marker_ids=[],states=[],
                   masks=[],optional_fallback=[],ms=9)
        row = dict(original=dict(out,ms=10),trial=dict(out,masks=[[[1,1]]]),expected=[],expected_codes=[])
        self.assertIn('changed_comparison_masks',check.regression(row))

    def test_improved_assignment_does_not_override_lost_identity(self):
        out = dict(predicted=[[0,0,30,30]],matches=[[0,0]],assigned=[7],marker_ids=[7],
                   states=['proposed_with_warning'],masks=[],optional_fallback=[],ms=9,peak_extra_bytes=1)
        rows = [dict(original=dict(out,assigned=[None],ms=10),trial=out,
                     expected=[dict(bounds=[0,0,30,30],marker_id=7)],expected_codes=[7])]
        hit = dict(truth='repeat',correct=True,manual=True,false_auto_new=False)
        answers = dict(original=dict(queries={'a':hit},pairs=[],combined_ms=20),
                       trial=dict(queries={'a':dict(hit)},pairs=[],combined_ms=19))
        self.assertEqual(warehouse.assess(rows,answers)['status'],'eligible_for_release_review')
        answers['trial']['queries']['a']['correct'] = False
        self.assertEqual(warehouse.assess(rows,answers)['status'],'hold')
        self.assertEqual(warehouse.assess(rows,{})['status'],'hold')

    def test_reject_synthetic_as_warehouse_holdout(self):
        with self.assertRaises(ValueError):
            warehouse.validate(VISION/'datasets/synthetic_20261113.json')
