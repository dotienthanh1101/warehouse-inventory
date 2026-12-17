"""Policy and exact-input reuse checks; no model inference or database writes."""
import unittest
from unittest.mock import patch
import numpy as np
from backend.app.comparison import visual_similarity as vision
from backend.app.vision.proposal_review_candidate import nested_boundary_supported, _nested_background_regions
from backend.app.vision.proposal_review_policy import recover
from backend.app.comparison.duplicate_check import _comparison_rank

class Candidate(unittest.TestCase):
    def test_weak_geometry_preserves_warning_not_auto_new(self):
        weak={'outcome':'insufficient_evidence','inliers':0}
        self.assertEqual(vision.choose_outcome(.95,.96,weak)[0],'suspected_duplicate')
        self.assertEqual(vision.choose_outcome(.95,.96,weak,quality_ok=False)[0],'not_evaluable')
        self.assertEqual(vision.choose_outcome(.2,.2,weak)[0],'new_candidate')

    def test_identical_scene_requires_pixels_and_mask(self):
        a=np.zeros((16,16),np.uint8); b=np.full_like(a,255)
        s={'scenes':{'original':{'gray':a,'valid':b},'masked':{'gray':a.copy(),'valid':b.copy()}}}
        self.assertTrue(vision.same_scene_branches(s))
        s['scenes']['masked']['valid'][0,0]=0
        self.assertFalse(vision.same_scene_branches(s))
        s['scenes']['masked']['valid'][0,0]=255
        s['scenes']['masked']['gray'][0,0]=1
        self.assertFalse(vision.same_scene_branches(s))

    def test_same_matches_reuse_geometry_only_with_same_masks(self):
        image=np.zeros((100,100,3),np.uint8)
        scene={'image':image,'scale':np.ones(2),'auto_mask_count':0,'manual_mask_count':0}
        features={'original':np.array([1.]),'masked':np.array([1.]),'quality':{'quality_ok':True}}
        pts=(np.empty((0,2)),np.empty((0,2)))
        masks=np.ones((8,8),np.uint8)
        box={'bounds':[10,10,60,60]}
        geo={'outcome':'insufficient_evidence','inliers':0}
        for distinct,expected in [(False,1),(True,2)]:
            matches={'original':pts,'masked':(pts[0].copy(),pts[1].copy()) if distinct else pts}
            with patch.object(vision,'region_mask',return_value=masks),patch.object(vision,'geometric_evidence',return_value=geo) as fn:
                report=vision.compare_regions(scene,scene,box,box,features,features,matches)
                self.assertEqual(fn.call_count,expected)
                self.assertEqual(report['outcome'],'suspected_duplicate')
                self.assertEqual(report['evidence_strength'],'appearance_only')

    def test_geometry_rank_ahead_of_appearance_only(self):
        p={'outcome':'suspected_duplicate','can_mark_duplicate':True,'comparison_id':'r','quality':{'new':{'quality_ok':True}}}
        self.assertGreater(_comparison_rank({**p,'evidence_strength':'geometry','appearance':{'masked':.8}}),
                           _comparison_rank({**p,'evidence_strength':'appearance_only','appearance':{'masked':.99}}))

    def test_nested_recovery_needs_real_internal_edge_and_three_families(self):
        outer=(200,170,800,800);inner=(250,360,750,780)
        frame=np.zeros((1000,1000,3),np.uint8)
        frame[170:800,200:800]=220
        frame[360:780,250:750]=40
        def run(families,frame):
            rows=[dict(prompt_consensus='kept',bounds=outer,score=.7,family='box')]+[
                dict(prompt_consensus='kept',bounds=inner,score=.5,family=f) for f in families]
            return recover([outer],1000,1000,lambda *a:[],lambda b:True,lambda b:False,
                diagnostics=rows,nested_boundary=lambda b,a:nested_boundary_supported(frame,b,a))[0]
        self.assertEqual(run(['primary','bag','container'],frame),[inner])
        self.assertEqual(run(['primary','bag'],frame),[])
        self.assertEqual(run(['primary','bag','container'],np.zeros_like(frame)),[])

    def test_background_deferred_only_if_outer_matches_surroundings(self):
        wide=(200,200,800,800);owner=(420,300,600,650)
        frame=np.full((1000,1000,3),90,np.uint8)
        frame[300:650,420:600]=[200,50,40]
        marker={'corners':[[460,440],[500,440],[500,480],[460,480]]}
        proposals=[(wide,.4),(owner,.5)]
        evidence={owner:{'reliable':True}}
        self.assertEqual(_nested_background_regions(frame,proposals,[marker],evidence),[wide])
        self.assertEqual(_nested_background_regions(frame,proposals,[marker],{}),[])
        frame[200:800,200:800]=180
        frame[300:650,420:600]=[200,50,40]
        self.assertEqual(_nested_background_regions(frame,proposals,[marker],evidence),[])
