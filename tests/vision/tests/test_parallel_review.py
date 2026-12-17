import sys
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import unittest

import numpy as np

with patch.object(sys,'path',[str(Path(__file__).resolve().parents[1]),*sys.path]):
    import parallel_codes as candidate
    import reference_order as rank
    import predicted_comparison
    import parcel_gaps


class FlatLabelReview(unittest.TestCase):
    def setUp(self):
        self.frame = np.full((500,500,3),85,np.uint8)
        self.frame[150:350,150:350] = 230
        self.result = dict(markers=[dict(marker_id=4,corners=[[245,245],[255,245],[255,255],[245,255]],
                                         suggested_box_id=None,warnings=[])],
                           boxes=[dict(bounds=b,status='unresolved',warnings=[],marker_ids=[],
                                       suggested_marker_id=None,box_id=str(i))
                                  for i,b in enumerate([[0,0,490,490],[150,150,350,350]])],
                           warnings=[],summary={})

    def test_keeps_reviewable_box_and_never_auto_approves(self):
        before = deepcopy(self.result)
        out = candidate.review_labels(self.frame,self.result)
        self.assertEqual(self.result,before)
        self.assertEqual(out['scene_review'][0]['bounds'],before['boxes'][1]['bounds'])
        self.assertEqual(out['boxes'][0]['status'],'proposed_with_warning')
        self.assertEqual(out['summary']['clear_proposals'],0)
        self.assertTrue(out['requires_attention'])

    def test_keeps_single_region(self):
        self.result['boxes'].pop(0)
        self.assertIs(candidate.review_labels(self.frame,self.result),self.result)

    def test_keeps_textured_inner_box(self):
        self.frame[200:230,200:300] = 80
        self.assertIs(candidate.review_labels(self.frame,self.result),self.result)

    def test_other_markers_block_reassignment(self):
        self.result['markers'] *= 2
        self.assertIs(candidate.review_labels(self.frame,self.result),self.result)

    def test_keep_previously_assigned_marker(self):
        self.result['markers'][0]['suggested_box_id']='1'
        self.assertIs(candidate.review_labels(self.frame,self.result),self.result)

    def test_uncertain_scene_not_modified(self):
        self.result['scene_review'] = [dict(bounds=[0,0,490,490])]
        self.assertIs(candidate.review_labels(self.frame,self.result),self.result)


class ReviewOrder(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(appearance=dict(original=s,masked=s),inliers=n,
                          evaluation_status='usable',outcome='suspected_duplicate')
                     for s,n in [(.90,30),(.86,55),(.51,500)]]

    def test_close_candidates_only(self):
        before = deepcopy(self.rows)
        self.assertEqual(rank.order(self.rows),(0,1))
        self.assertEqual(self.rows,before)

    def test_weak_geometry(self):
        self.rows[0]['inliers']=2
        self.assertEqual(rank.order(self.rows),(0,0))

    def test_overlap_blocks_change(self):
        self.rows[1]['evaluation_status']='overlap_uncertain'
        self.assertEqual(rank.order(self.rows),(0,0))

    def test_old_and_new_outcomes_unchanged(self):
        self.rows[1]['outcome']='new_candidate'
        self.assertEqual(rank.order(self.rows),(0,0))

    def test_error_or_nan_disables_ranking(self):
        self.rows[1]['appearance']['original']=float('nan')
        self.assertEqual(rank.order(self.rows),(None,None))
        self.assertEqual(rank.order([]),(None,None))


class AuxiliaryTests(unittest.TestCase):
    def test_gap_requires_visible_anchor_and_no_overlap(self):
        first = [10,10,30,30]
        second = [50,10,70,30]
        self.assertEqual(parcel_gaps.gaps([first],[second]),[])
        self.assertEqual(parcel_gaps.gaps([first],[first,second,[51,10,71,30]]),[second])
        self.assertEqual(parcel_gaps.gaps([first],[first,[12,12,18,18]]),[])

    def test_predicted_crops_do_not_take_reference_bounds_or_codes(self):
        original = dict(boxes=[dict(box_id='q',bounds=[0,0,40,40],marker_id=8)])
        out = dict(matches=[[0,1]],predicted=[[1,1,5,5],[2,2,42,42]],assigned=[8,None])
        replacement = predicted_comparison.replace_boxes(original,out)
        self.assertEqual(replacement['boxes'][0]['bounds'],out['predicted'][1])
        self.assertIsNone(replacement['boxes'][0]['marker_id'])
        self.assertEqual(replacement['unmatched'][0]['bounds'],out['predicted'][0])
        self.assertEqual(original['boxes'][0]['marker_id'],8)

    def test_missing_queries_are_not_silently_skipped(self):
        with self.assertRaises(ValueError):
            predicted_comparison.replace_boxes(dict(boxes=[{}]),dict(matches=[]))
