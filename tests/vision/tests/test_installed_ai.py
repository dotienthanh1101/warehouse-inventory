"""Integration checks for the service entry points. No camera, model download or DB."""
import unittest
from unittest.mock import patch

import numpy as np
from backend.app.vision import box_analysis
from backend.app.vision.optimized import runtime, detector, preview
from backend.app.inventory import review_api
from backend.app.comparison import duplicate_check


class InstalledTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((160,160,3),np.uint8)
        box = dict(bounds=[10,10,140,140],box_id='box-1',status='unresolved',
                   marker_ids=[],suggested_marker_id=None,warnings=[])
        self.result = dict(boxes=[box],markers=[],width=160,height=160,summary={},
                           scene_review=[],warnings=[],inventory_recorded=False)
        self.enterContext(patch.object(runtime,'ENABLED',True))

    def test_routes_and_rollback(self):
        self.assertIs(review_api.analyze_frame,runtime.analyze_frame)
        self.assertIs(duplicate_check.comparison_engine,runtime.comparison_engine)
        with patch.object(runtime,'ENABLED',False),patch.object(box_analysis,'analyze_frame') as old:
            self.assertIs(review_api.analyze_frame(self.frame),old.return_value)
            old.assert_called_once_with(self.frame,refine_review=True)

    def test_supplemental_code_requires_review_and_does_not_mask(self):
        points = [[30,30],[48,30],[48,48],[30,48]]
        with patch.object(detector,'analyze_frame',return_value=self.result), \
                patch.object(runtime.markers,'read_extra',return_value=[(12,points)]):
            out = review_api.analyze_frame(self.frame)
        self.assertEqual(out['comparison_markers'],[])
        self.assertEqual(out['markers'][0]['marker_id'],12)
        self.assertEqual(out['boxes'][0]['status'],'proposed_with_warning')
        self.assertTrue(out['requires_attention'])
        self.assertFalse(out['inventory_recorded'])

    def test_optional_failures_preserve_boxes(self):
        self.result['boxes'].append(dict(self.result['boxes'][0],box_id='box-2'))
        with patch.object(detector,'analyze_frame',return_value=self.result), \
                patch.object(runtime.markers,'read_extra',side_effect=RuntimeError()), \
                patch.object(preview,'verified_model',side_effect=OSError()), \
                self.assertLogs(runtime.LOG,level='ERROR'):
            out = review_api.analyze_frame(self.frame)
        self.assertEqual(out['boxes'],self.result['boxes'])
        self.assertEqual(out['optional_fallback'],['codes','polygon'])
        self.assertEqual(out['review_polygons'],{})

    def test_real_preview_weights_are_available(self):
        self.assertFalse(preview.verified_model().net.training)

    def test_preload_uses_only_local_assets_and_clears_frame_cache(self):
        with patch.object(detector,'_model',None), patch.object(detector,'_load_model') as load, \
                patch.object(detector.torch.cuda,'is_available',return_value=True), \
                patch.object(detector,'_propose') as propose:
            detector.warm_capture()
            load.assert_called_once_with(local_only=True)
            self.assertFalse(propose.call_args.args[0].any())
            self.assertIsNone(detector._frame_features.get())

    def test_preload_does_not_repeat_or_override_baseline(self):
        with patch.object(detector,'_model',object()), patch.object(detector,'_load_model') as load:
            detector.warm_capture()
            load.assert_not_called()
        with patch.object(runtime,'ENABLED',False), patch.object(detector,'warm_capture') as warm:
            runtime.preload_capture()
            warm.assert_not_called()

    def test_preload_failure_does_not_disable_future_inference(self):
        with patch.dict(runtime.os.environ,{'WAREHOUSE_AI_PRELOAD':'1'}), \
                patch.object(detector,'warm_capture',side_effect=OSError()), \
                self.assertLogs(runtime.LOG,level='WARNING'):
            runtime.preload_capture()
        self.assertTrue(runtime.ENABLED)
