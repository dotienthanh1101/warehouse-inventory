from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np
import cv2

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1]),*sys.path]):
    import polygon_regions as poly
    import polygon_demo as demo
    import polygon_comparison as comparison
    from polygon_support import visible_region
    from polygon_occlusion import cover


class RegionTests(unittest.TestCase):
    def setUp(self):
        self.box = [10,10,110,110]
        self.frame = np.zeros((120,120,3),np.uint8)
        self.mask = np.zeros((120,120),np.uint8)
        self.mask[10:110,10:110] = 1
        self.mask[10:50,10:50] = 0
        self.marker = dict(corners=[[15,15],[20,15],[20,20],[15,20]])

    def test_non_rectangular_contour_preserves_original_bounds(self):
        r = poly.region_from_mask(self.box,self.mask,.97)
        self.assertEqual(r['bounds'],self.box)
        self.assertTrue(r['polygon'])
        self.assertLess(np.sum(poly.raster(r,self.frame.shape)!=self.mask),50)

    def test_rectangle_fallbacks(self):
        for score in [.2,float('nan')]:
            r = poly.region_from_mask(self.box,self.mask,score)
            self.assertEqual(r['fallback'],'confidence')
            self.assertEqual(poly.raster(r,self.mask.shape).sum(),10000)
        self.assertEqual(poly.region_from_mask(self.box,self.mask*0,.98)['fallback'],'insufficient_area')

    def test_never_trim_existing_marker(self):
        r = poly.region_from_mask(self.box,self.mask,.99,[self.marker])
        self.assertEqual(r['fallback'],'marker')
        self.assertTrue(poly.covers(poly.raster(r,self.frame.shape),self.marker['corners']))

    def test_holes_and_separate_components(self):
        self.mask[60:87,60:87] = 0
        self.mask[12:37,12:37] = 1
        r = poly.region_from_mask(self.box,self.mask,.95)
        self.assertEqual(len(r['polygon']),3)
        m = poly.raster(r,self.mask.shape)
        self.assertEqual([m[20,20],m[70,70],m[92,92]],[1,0,1])

    def test_invalid_bounds_and_points_rejected(self):
        for bounds in [[1,2,1,8],[-1,2,5,6],[1,2,120,121]]:
            with self.assertRaises(ValueError):
                poly.rect(bounds,self.mask.shape)
        with self.assertRaises(ValueError):
            poly.raster(dict(bounds=self.box,polygon=[[[0,0],[10,20],[30,40]]]),self.mask.shape)

    def test_polygon_of_occluder_kept_if_target_fell_back(self):
        other = dict(bounds=[10,10,90,90],polygon=[[[10,10],[89,10],[10,89]]])
        target = dict(bounds=self.box)
        visible = visible_region(target,[other],self.mask.shape)
        self.assertEqual([visible[20,20],visible[80,80],visible[100,100]],[0,1,1])
        old = visible_region(target,[dict(bounds=other['bounds'])],self.mask.shape)
        self.assertEqual(old[80,80],0)

    def test_crop_and_full_geometry_use_same_support(self):
        region = poly.region_from_mask(self.box,self.mask,.99)
        region['box_id'] = 'id'
        scene = dict(image=self.frame,comparison_boxes=[region])
        fn = comparison.mask_filter(None)
        full = fn(np.full(self.mask.shape,255,np.uint8),scene,region)
        local = fn(np.full((100,100),255,np.uint8),scene,region,10,10)
        np.testing.assert_array_equal(local,full[10:110,10:110])

    def test_ambiguous_marker_no_auto_assignment(self):
        regions = [dict(bounds=self.box),dict(bounds=[10,10,40,40])]
        res = comparison.owners(self.frame,regions,[dict(self.marker,marker_id=7)],
            dict(matches=[(0,0)],assigned=[None,None]),[dict(marker_id=7)])
        self.assertEqual((res['pending'],res['polygon_wrong']),(1,0))

    def test_import_blocks_different_box(self):
        source = demo.package(self.frame,[dict(bounds=self.box,polygon=[])])
        changed = dict(source,regions=[dict(bounds=[20,20,80,80],polygon=[])])
        with self.assertRaises(ValueError):
            demo.validate_edit(source,changed)

    def test_crossing_edges_and_non_integer_points_rejected(self):
        for ring in ([[0,0],[12,10],[0,10],[10,0]], [[1,1],[8.5,3],[1,7]]):
            with self.assertRaises(ValueError):
                demo.validate_rings([ring])

    def test_image_substitution_rejected(self):
        source = demo.package(self.frame,[dict(bounds=self.box,polygon=[])])
        with self.assertRaises(ValueError):
            demo.validate_edit(source,dict(source,image='other'))

    def test_valid_edit_exports_changed_mask(self):
        source = demo.package(self.frame,[dict(bounds=self.box,polygon=[])])
        polygon = [[[15,15],[80,15],[15,80]]]
        edited = dict(source,regions=[dict(bounds=self.box,polygon=polygon)])
        mask, = demo.validate_edit(source,edited)
        self.assertEqual((mask[20,20],mask[78,78]),(1,0))

    def test_occlusion_levels(self):
        for level in range(0,100,10):
            _,_,full,other = cover(self.frame,self.mask,level,.47)
            self.assertLess(abs((full & other).sum()/full.sum()-level/100),.005)
