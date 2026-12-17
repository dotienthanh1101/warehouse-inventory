from pathlib import Path
import sys
import unittest
from unittest.mock import patch, Mock

import numpy as np
import cv2
import torch

VISION = Path(__file__).resolve().parents[1]
with patch.object(sys,'path',[str(VISION),str(VISION/'qualification'),*sys.path]):
    from backbone import CachedFeatures
    from overlap_audit import guarded
    import gallery
    import warehouse
    from edge_preview import outline


class Toy(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.calls = 0

    def forward(self,x):
        self.calls += 1
        return [x+1,x*2]


class QualificationTests(unittest.TestCase):
    def test_pixels_ignore_container(self):
        frame = np.full((90,110,3),123,np.uint8)
        png,bmp = [cv2.imencode(ext,frame)[1].tobytes() for ext in ['.png','.bmp']]
        with self.assertRaises(ValueError):
            warehouse.reject_reuse([png],[bmp])
        with self.assertRaises(ValueError):
            warehouse.reject_reuse([png,bmp],[])

    def test_no_outline_when_image_has_no_context(self):
        frame = np.full((90,110,3),123,np.uint8)
        self.assertIsNone(outline(frame,[0,0,110,90]))
        self.assertIsNone(outline(frame,[10,10,100,80]))

    @torch.inference_mode()
    def test_pair_order_and_invalidation(self):
        base = Toy().eval()
        layer = CachedFeatures(base)
        x = torch.arange(12,dtype=torch.float32).view(2,1,2,3)
        a,b = layer(x)
        c,d = layer(x.flip(0))
        self.assertTrue(torch.equal(a.flip(0),c) and torch.equal(b.flip(0),d))
        self.assertEqual(base.calls,1)
        x[1,0,1,2] = 21
        self.assertEqual(layer(x)[1][1,0,1,2],42)
        self.assertEqual(base.calls,2)
        layer.clear()
        self.assertEqual((len(layer.entries),layer.used),(0,0))

    @torch.inference_mode()
    def test_memory_limit_and_training_bypass(self):
        base = Toy().eval()
        layer = CachedFeatures(base,budget=48)
        x = torch.arange(12,dtype=torch.float32).view(2,1,2,3)
        layer(x)
        self.assertEqual(len(layer.entries),1)
        self.assertEqual(layer.used,48)
        base.train()
        layer(x)
        layer(x)
        self.assertEqual(base.calls,3)

    def test_never_subtract_entire_neighbor(self):
        target = dict(bounds=[0,0,100,100],polygon=[[[0,0],[99,0],[99,99],[0,99]]])
        for neighbor in [target,dict(bounds=target['bounds'])]:
            self.assertEqual(guarded(target,[neighbor],(100,100)).sum(),10000)

    def test_trim_only_small_confirmed_overlap(self):
        target = dict(bounds=[0,0,100,100],polygon=[[[0,0],[99,0],[99,99],[0,99]]])
        neighbor = dict(bounds=[95,0,155,100],polygon=[[[95,0],[154,0],[154,99],[95,99]]])
        view = guarded(target,[neighbor],(100,160))
        self.assertLess(view.sum(),10000)
        self.assertGreaterEqual(view.sum(),9500)

    def test_empty_gallery(self):
        engine = Mock()
        self.assertEqual(gallery.evaluate([],{}, {},Mock(),engine,lambda _:[]),[])
        engine.embed.assert_not_called()
