from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import cv2
import numpy as np

with patch.object(sys,'path',[str(Path(__file__).resolve().parents[1]/'qualification'),*sys.path]):
    import nested


class NestedTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((320,320,3),np.uint8)
        cv2.rectangle(self.frame,(81,81),(238,238),(180,180,180),-1)
        self.boxes = [dict(box_id=str(i),bounds=b,status='unresolved',marker_ids=[])
                      for i,b in enumerate([[20,20,300,300],[80,80,240,240]])]
        self.result = dict(boxes=self.boxes,summary=dict(unresolved_boxes=2,detected_boxes=2),
                           markers=[],warnings=[],review_polygons={'0':[], '1':[]})

    def test_review_reversible_without_mutation(self):
        result = nested.defer(self.frame,self.result)
        self.assertEqual(result['boxes'],self.boxes[1:])
        self.assertEqual(result['scene_review'][0]['bounds'],self.boxes[0]['bounds'])
        self.assertEqual(result['summary']['detected_boxes'],1)
        self.assertEqual(self.result['summary']['detected_boxes'],2)
        self.assertTrue(result['requires_attention'])
        self.assertNotIn('0',result['review_polygons'])

    def test_keep_outer_when_edge_supported(self):
        cv2.rectangle(self.frame,(22,22),(298,298),(200,200,200),3)
        self.assertIs(nested.defer(self.frame,self.result),self.result)

    def test_flat_frame_not_evidence(self):
        self.assertIsNone(nested.envelope(self.frame*0,self.boxes))

    def test_keep_marked_or_ambiguous_regions(self):
        for field in ('markers','scene_review','detection_error'):
            item = dict(self.result,**{field:['unknown']})
            self.assertIs(nested.defer(self.frame,item),item)

    def test_existing_ids_preserved(self):
        rows = [{'region_id':k} for k in ('frame-box-1','scene-review-1','flat-box-5')]
        actual = nested.canonical_regions(dict(scene_review=rows))
        self.assertEqual([r['region_id'] for r in actual['scene_review']],
                         ['scene-review-2','scene-review-1','scene-review-3'])

    def test_shared_type_cannot_choose_between_items(self):
        self.assertEqual(nested.review_reference(0,7,[5,7,7]),0)
        self.assertEqual(nested.review_reference(0,None,[5,None]),0)
        self.assertEqual(nested.review_reference(0,7,[5,7]),1)
