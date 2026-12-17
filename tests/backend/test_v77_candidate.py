"""Skip secondary AI only when the existing geometry constraints prove infeasible."""
import unittest
from backend.app.vision.proposal_review_policy import recover

class Candidate(unittest.TestCase):
    def test_oversized_witness_cannot_pass_and_never_calls_ai(self):
        anchor=(300,300,600,700);wide=(250,250,660,750)
        # IoU is .585: qualifies as suppression witness, but no smaller valid
        # recovery can have IoU >= .80 with the oversized witness.
        rows=[dict(prompt_consensus='kept',bounds=anchor,score=.65,family='primary')]
        rows.extend(dict(prompt_consensus='kept',bounds=wide,score=.38,family=f) for f in ('box','bag'))
        def forbidden(*args):self.fail('AI called for mathematically impossible recovery')
        added,trace=recover([anchor],1000,1000,forbidden,lambda b:True,lambda b:True,diagnostics=rows)
        self.assertEqual(added,[])
        self.assertEqual(trace['skip_reason'],'infeasible_witness_area')
        self.assertEqual(trace['views'],[])

    def test_smaller_witness_keeps_recovery(self):
        anchor=(300,250,690,790);inner=(355,365,650,750)
        rows=[dict(prompt_consensus='kept',bounds=anchor,score=.7,family='box')]+[
            dict(prompt_consensus='kept',bounds=inner,score=.5,family=f) for f in ('primary','bag','container')]
        calls=[]
        def predict(view,variant):
            calls.append(variant);l,t=view[:2]
            return [([inner[0]-l,inner[1]-t,inner[2]-l,inner[3]-t],.7)]
        added,trace=recover([anchor],1000,1000,predict,lambda b:True,lambda b:True,diagnostics=rows)
        self.assertEqual(added,[inner])
        self.assertEqual(calls,[0,1])
