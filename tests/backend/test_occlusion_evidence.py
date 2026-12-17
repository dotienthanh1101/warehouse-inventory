import unittest
import numpy as np
from backend.app.comparison.occlusion_evidence import estimate_order, prepare_evidence, apply_foreground

class OcclusionTests(unittest.TestCase):
    def setUp(self):
        self.a=(20,40,120,140);self.b=(70,10,170,110)
        self.image=np.full((180,200,3),230,np.uint8)
        self.valid=np.full(self.image.shape[:2],255,np.uint8)

    def test_different_front_orders(self):
        for first,second,target in [(self.b,self.a,'a_front'),(self.a,self.b,'b_front')]:
            with self.subTest(target=target):
                self.image[:]=230
                for rect,color in [(first,[80,150,80]),(second,[20,20,180])]:
                    x,y,r,b=rect;self.image[y:b,x:r]=color
                self.assertEqual(estimate_order(self.image,self.a,self.b,self.valid),target)

    def test_identical_colors_unknown_and_nested_unknown(self):
        self.assertEqual(estimate_order(self.image,self.a,self.b,self.valid),'unknown')
        self.assertEqual(estimate_order(self.image,self.a,(30,50,90,100),self.valid),'unknown')

    def test_no_overlap_fast_path(self):
        self.assertEqual(prepare_evidence(self.image,self.valid,[
            {'box_id':'a','bounds':self.a},{'box_id':'b','bounds':[150,145,180,175]}]),{})

    def test_fg_filter_never_adds_pixels(self):
        mask=np.full((80,90),255,np.uint8);mask[20:40,20:40]=0
        coarse=np.ones((8,9),bool);coarse[:2,:]=False
        result=apply_foreground(mask.copy(),{'foreground':coarse})
        self.assertTrue(np.all(result<=mask))
        self.assertTrue(np.all(result[20:40,20:40]==0))
        self.assertGreater(np.count_nonzero(mask),np.count_nonzero(result))

    def test_profiles_are_mutual_and_do_not_assign_shared_pixels(self):
        # The two solid foregrounds have smaller actual silhouettes than their boxes.
        self.image[12:108,75:165]=[80,150,80]
        self.image[42:138,25:115]=[20,20,180]
        profiles=prepare_evidence(self.image,self.valid,[
            {'box_id':'a','bounds':self.a},{'box_id':'b','bounds':self.b}])
        self.assertEqual(set(profiles),{self.a,self.b})
        for rect,p in profiles.items():
            self.assertEqual(len(p['relations']),1)
            f=p['foreground']
            if f is not None:
                x,y,r,b=rect
                yy,xx=np.meshgrid(np.linspace(y,b-1,f.shape[0]).round().astype(int),
                                  np.linspace(x,r-1,f.shape[1]).round().astype(int),indexing='ij')
                shared=(xx>=70)&(xx<120)&(yy>=40)&(yy<110)
                self.assertFalse(f[shared].any())

    def test_invalid_or_masked_edges_never_infer_order(self):
        self.image[10:110,70:170]=[80,150,80]
        self.image[40:140,20:120]=[20,20,180]
        self.valid[:]=0
        self.assertEqual(estimate_order(self.image,self.a,self.b,self.valid),'unknown')
