import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import torch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1]), *sys.path]):
    import parcel_filter as quality


class QualityFilterTests(unittest.TestCase):
    def test_empty_frame(self):
        boxes, features = quality.proposals(torch.zeros(384,28,28), torch.full((5,28,28),-10.), .35)
        self.assertFalse(boxes)
        self.assertEqual(tuple(features.shape), (0,392))

    def test_one_box_has_one_vector(self):
        out = torch.full((5,28,28), -10.)
        out[:,4,4] = torch.tensor([1.,0,0,1,1])
        boxes, x = quality.proposals(torch.zeros(384,28,28), out, .35)
        self.assertEqual(len(boxes), 1)
        self.assertEqual(x[0,-4:].tolist(), boxes[0]['bounds'])

    def test_select_only_removes(self):
        boxes = [dict(bounds=[0,0,1,1]),dict(bounds=[0,0,.2,.2])]
        kept = quality.select(boxes,[.3,.7],.7)
        self.assertEqual(kept,[boxes[1]])
        with self.assertRaises(ValueError):
            quality.select(boxes,[.3],.7)

    def test_validation_respects_false_positive_budget(self):
        labels = [[0,0,1,1]]
        boxes = [dict(bounds=labels[0]),dict(bounds=[0,0,.2,.2])]
        samples = [(labels,boxes,torch.tensor([[2.],[-1.]]))]
        best, sweep = quality.calibrate(samples,torch.nn.Identity())
        self.assertEqual(sweep[0]['extra'],1)
        self.assertEqual((best['matched'], best['extra']), (1,0))

    def test_validation_rejects_empty_solution(self):
        samples = [([],[],torch.empty(0,1))]
        with self.assertRaisesRegex(ValueError, 'No useful'):
            quality.calibrate(samples,torch.nn.Identity())
