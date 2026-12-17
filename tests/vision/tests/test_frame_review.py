import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1]), *sys.path]):
    from frame_review import defer, envelope
    from frame_replay import rescore
    from marker_windows import count_hits


class FrameReviewTests(unittest.TestCase):
    def setUp(self):
        self.outer = [1, 0, 99, 99]
        self.inner = [25, 25, 45, 45]
        self.source = dict(width=100, height=100, markers=[], warnings=['inspect'],
                           boxes=[dict(status='unresolved', bounds=b, box_id=str(i))
                                  for i, b in enumerate([self.inner, self.outer])],
                           summary=dict(detected_boxes=2, unresolved_boxes=2),
                           scene_review=[dict(region_id='old')])

    def test_keep_only_proposal(self):
        self.assertIsNone(envelope([self.outer], [], 100, 100))

    def test_do_not_change_marker_or_assigned_results(self):
        self.source['markers'] = [dict(marker_id=23)]
        self.assertIs(defer(self.source), self.source)
        self.source['markers'] = []
        self.source['boxes'][0]['status'] = 'proposed'
        self.assertIs(defer(self.source), self.source)

    def test_retains_review_and_inner_id_without_mutating_input(self):
        before = copy.deepcopy(self.source)
        result = defer(self.source)
        self.assertEqual(self.source, before)
        self.assertEqual(result['boxes'], before['boxes'][:1])
        self.assertEqual(result['summary'], dict(detected_boxes=1, unresolved_boxes=1))
        self.assertEqual(result['scene_review'][0], before['scene_review'][0])
        self.assertEqual(result['scene_review'][1]['bounds'], self.outer)
        self.assertTrue(result['requires_attention'])
        self.assertIs(defer(result), result)

    def test_partial_containment_or_large_inner_protects_outer(self):
        for b in ([0,10,20,30], [4,1,10,9], [10,20,80,80], [8,9,8,10]):
            with self.subTest(b=b):
                self.assertIsNone(envelope([self.outer,self.inner,b], [], 100,100))

    def test_multiple_inner_objects(self):
        self.assertEqual(envelope([self.inner, self.outer, [60,60,85,85]], [], 100,100), 1)

    def test_partial_failure_keeps_all_proposals(self):
        self.source['detection_error'] = 'unavailable'
        self.assertIs(defer(self.source), self.source)

    def test_non_square_dimensions(self):
        self.assertEqual(envelope([[0,0,200,90],self.inner], [], 200,100), 0)
        self.assertIsNone(envelope([[0,0,200,90],self.inner], [], 300,100))

    def test_replay_remaps_inner_match_after_outer_removed(self):
        sample = dict(size=[100,100],expected=[dict(bounds=self.inner)],
                      trial=dict(marker_ids=[],predicted=[self.outer,self.inner],
                                 assigned=[None,None],matches=[[0,1]]))
        updated = rescore(sample)
        self.assertEqual(updated['trial']['matches'], [[0,0]])
        self.assertEqual(updated['deferred'], self.outer)
        self.assertEqual(sample['trial']['matches'], [[0,1]])

    def test_marker_occurrences_capped_by_labels(self):
        found = [(3,0,0), (3,2,2), (3,4,4), (6,5,5)]
        self.assertEqual(count_hits(None,[3,3,5],found), {3:2})
        self.assertEqual(count_hits([(3,0,0,1)], [3],found), {0:1})
