"""No GPU required: independent raw consensus and background evidence."""
import unittest
import numpy as np
from backend.app.vision.proposal_review_policy import recover_nested_raw
from backend.app.vision.proposal_review_candidate import (
    boundary_supported,nested_boundary_supported,_continuous_marker_background,
    _background_rows_match,_relative_boundary,_inset_background,refine_for_review,
)

class Candidate(unittest.TestCase):
    def test_raw_recovery_without_exact_parent_and_no_gpu(self):
        outer=(200,170,800,800);inner=(250,360,750,780)
        f=np.zeros((1000,1000,3),np.uint8);f[170:800,200:800]=220;f[360:780,250:750]=40
        rows=[dict(prompt_consensus='rejected',bounds=inner,score=.43,family='primary'),
              dict(prompt_consensus='kept',bounds=inner,score=.34,family='bag')]
        def run(rows,f,anchors=[outer]):
            return recover_nested_raw(anchors,1000,1000,rows,
                lambda b:boundary_supported(f,b),lambda b,a:nested_boundary_supported(f,b,a))
        self.assertEqual(run(rows,f),(inner,.43))
        self.assertIsNone(run(rows[:1],f))
        self.assertIsNone(run(rows,np.zeros_like(f)))
        self.assertIsNone(run(rows,f,[outer,(10,10,60,60)]))
        def no_gpu(*a):self.fail('No additional GPU call expected')
        props,_,added=refine_for_review(f,[(outer,.7)],[],rows[:],no_gpu,lambda b:False)
        self.assertEqual(added,{inner})
        self.assertEqual(len(props),2)

    def test_noisy_side_continuity_and_real_second_object(self):
        rng=np.random.default_rng(21)
        frame=np.full((800,1200,3),45,np.int16);frame[400:]=70
        wide=(110,50,1090,750);owner=(400,100,780,700)
        frame[100:700,400:780]=105
        frame=np.clip(frame+rng.integers(-4,5,size=frame.shape),0,255).astype(np.uint8)
        marker={'corners':[[500,350],[590,350],[590,440],[500,440]]}
        props=[(wide,.4),(owner,.5)]
        self.assertTrue(_relative_boundary(frame,owner))
        self.assertTrue(_background_rows_match(frame,wide,owner))
        self.assertEqual(_continuous_marker_background(frame,props,[marker],{}),[wide])
        frame[100:600,160:350]=180
        self.assertEqual(_continuous_marker_background(frame,props,[marker],{}),[])

    def test_rectangular_inset_requires_outer_matte_and_shared_transition(self):
        f=np.full((800,1200,3),150,np.uint8);wide=(360,240,840,560);owner=(490,250,710,550)
        f[240:440,360:840]=210;f[440:560,360:840]=80
        f[250:550,490:710]=40
        marker={'corners':[[550,350],[620,350],[620,420],[550,420]]}
        props=[(wide,.4),(owner,.5)]
        self.assertTrue(_inset_background(f,wide,owner))
        self.assertEqual(_continuous_marker_background(f,props,[marker],{}),[wide])
        f[240:560,360:840]=210;f[250:550,490:710]=40
        self.assertFalse(_inset_background(f,wide,owner))
        # Never defer a wide region with a second detected marker.
        self.assertEqual(_continuous_marker_background(f,props,[marker,{'corners':[[380,300],[410,300],[410,330],[380,330]]}],{}),[])
