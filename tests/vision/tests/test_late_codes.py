from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cv2
import numpy as np

with patch.object(sys,'path',[str(Path(__file__).resolve().parents[1]),*sys.path]):
    import late_codes as late
    import small_code_trial as trial
    import marker_challenge


def proposal(n,bounds):
    return dict(box_id=str(n),bounds=bounds,status='unresolved',marker_ids=[],
                suggested_marker_id=None,warnings=[])


class SupplementalCodes(unittest.TestCase):
    def setUp(self):
        self.result = dict(markers=[],boxes=[proposal(1,[0,0,100,100])],warnings=[],
                           summary=dict(detected_boxes=1,clear_proposals=0),requires_attention=False)
        self.code = (7,late.rectangle([20,20,30,30]))

    def test_no_change_without_id(self):
        self.assertIs(late.supplement(self.result,[]),self.result)

    def test_only_warning_without_moving_box(self):
        before = deepcopy(self.result)
        out = late.supplement(self.result,[self.code])
        self.assertEqual(self.result,before)
        self.assertEqual(out['boxes'][0]['bounds'],before['boxes'][0]['bounds'])
        self.assertEqual(out['boxes'][0]['status'],'proposed_with_warning')
        self.assertEqual(out['markers'][0]['suggested_box_id'],'1')
        self.assertTrue(out['requires_attention'])
        self.assertEqual(out['summary']['clear_proposals'],0)
        self.assertEqual(out['summary']['proposed_counts_by_marker_id'],{7:1})

    def test_no_assignment_in_overlapping_boxes(self):
        self.result['boxes'].append(proposal(2,[25,25,80,80]))
        out = late.supplement(self.result,[self.code])
        self.assertEqual(out['boxes'],self.result['boxes'])
        self.assertIsNone(out['markers'][0]['suggested_box_id'])

    def test_duplicate_ids_in_distinct_boxes_remain_separate(self):
        self.result['boxes'].append(proposal(2,[110,0,210,100]))
        out = late.supplement(self.result,[self.code,(7,late.rectangle([120,20,130,30]))])
        self.assertEqual(out['summary']['proposed_counts_by_marker_id'],{7:2})
        self.assertEqual([m['suggested_box_id'] for m in out['markers']],['1','2'])

    def test_multiple_readings_in_same_box_stay_pending(self):
        out = late.supplement(self.result,[self.code,(8,late.rectangle([40,40,50,50]))])
        self.assertEqual(out['boxes'],self.result['boxes'])
        self.assertEqual(out['summary']['unresolved_boxes'],1)

    def test_original_reading_protected_even_if_id_differs(self):
        self.result['markers'] = [dict(marker_id=1,corners=self.code[1])]
        self.assertIs(late.supplement(self.result,[self.code]),self.result)

    def test_no_assignment_on_edge_or_outside(self):
        for bounds in [[0,5,20,25],[90,10,110,30],[130,50,145,65]]:
            out = late.supplement(self.result,[(1,late.rectangle(bounds))])
            self.assertEqual(out['boxes'],self.result['boxes'])

    def test_scene_review_blocks_suggestion(self):
        self.result['scene_review'] = [dict(bounds=[10,10,80,80])]
        self.assertEqual(late.supplement(self.result,[self.code])['boxes'],self.result['boxes'])

    def test_opencv_defaults_restored(self):
        module = SimpleNamespace(cv2=cv2)
        default = cv2.aruco.DetectorParameters()
        with trial.scoped_detector(module):
            candidate = module.cv2.aruco.DetectorParameters()
            self.assertEqual(candidate.minMarkerPerimeterRate,.02)
            self.assertEqual(candidate.adaptiveThreshWinSizeStep,default.adaptiveThreshWinSizeStep)
            self.assertEqual(cv2.aruco.DetectorParameters().minMarkerPerimeterRate,default.minMarkerPerimeterRate)
        self.assertIs(module.cv2,cv2)

    def test_fixture_not_modified(self):
        dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
        image = np.full((240,320,3),255,np.uint8)
        image[40:160,70:190] = cv2.aruco.generateImageMarker(dictionary,7,120)[:,:,None]
        before = image.copy()
        smaller,locations = trial.smaller_codes(image,[7],12)
        np.testing.assert_array_equal(image,before)
        self.assertEqual(locations[0][0],7)
        self.assertEqual([code for code,_ in late.read(smaller)],[7])
        with self.assertRaises(ValueError):
            trial.smaller_codes(image,[4],12)

    def test_challenge_reproducible(self):
        a,b = marker_challenge.challenge(),marker_challenge.challenge()
        for _ in range(2):
            group,frame,truth,ids = next(a)
            g,f,t,c = next(b)
            self.assertEqual((group,truth,ids),(g,t,c))
            np.testing.assert_array_equal(frame,f)
        self.assertEqual(len(ids),6)
        self.assertEqual(ids[0],ids[-1])
