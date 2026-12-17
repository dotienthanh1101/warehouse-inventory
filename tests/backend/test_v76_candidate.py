"""Exact CPU seed selection and guarded processor reuse (mock processor)."""
import ast,types,unittest
from pathlib import Path
import numpy as np
from backend.app.vision.package_surface import _foreground_seeds

class Tensor:
    def __init__(self,values):
        self.data=np.asarray(values);self.shape=self.data.shape;self.dtype=self.data.dtype

class Processor:
    def __init__(self,mismatch=False):
        self.visual_calls=0;self.combined_calls=0;self.text_calls=0;self.mismatch=mismatch
    def image_processor(self,images,**kwargs):
        self.visual_calls+=1
        return {'pixel_values':Tensor(images),'pixel_mask':Tensor([1])}
    def __call__(self,images=None,text=None,**kwargs):
        result={'input_ids':Tensor([len(text)])}
        if images is not None:
            self.combined_calls+=1;result.update(self.image_processor(images,**kwargs))
        else:
            self.text_calls+=1
            if self.mismatch:result['input_ids']=Tensor([0])
        return result

def helper(processor):
    src=ast.parse((Path(__file__).resolve().parents[2]/'backend/app/vision/box_analysis.py').read_text(encoding='utf-8'))
    fns=[n for n in src.body if isinstance(n,ast.FunctionDef) and n.name in ('_prompt_inputs','_same_processor_inputs')]
    ns={'_processor':processor,'_split_processor_verified':None,'torch':types.SimpleNamespace(Tensor=Tensor,equal=lambda a,b:np.array_equal(a.data,b.data))}
    exec(compile(ast.Module(body=fns,type_ignores=[]),'<processor helper>','exec'),ns)
    return ns

class Candidate(unittest.TestCase):
    def test_seed_mask_exact_at_threshold_and_random(self):
        rng=np.random.default_rng(12)
        for lab in (rng.integers(0,256,(80,100,3)).astype(np.float32),
                    np.array([[[25,0,0],[24,0,0],[26,0,0],[15,20,0]]],np.float32)):
            palette=np.array([[0,0,0]],np.float32) if lab.shape[0]==1 else rng.integers(0,256,(48,3)).astype(np.float32)
            dist=np.full(lab.shape[:2],np.inf,np.float32)
            for color in palette:dist=np.minimum(dist,np.linalg.norm(lab-color,axis=2))
            np.testing.assert_array_equal(_foreground_seeds(lab,palette),dist>25)

    def test_processor_one_visual_pass_after_parity(self):
        p=Processor();ns=helper(p);attempts=[('first',.35),('second',.25),('third',.25),('fourth',.25)]
        first=list(ns['_prompt_inputs']([1,2],attempts));self.assertTrue(ns['_split_processor_verified'])
        self.assertEqual(p.combined_calls,4)
        count=p.visual_calls
        second=list(ns['_prompt_inputs']([3,4],attempts));self.assertEqual(p.visual_calls-count,1)
        self.assertEqual(p.combined_calls,4)
        self.assertTrue(all(x['pixel_values'] is second[0]['pixel_values'] for x in second))
        self.assertEqual(second[0]['pixel_values'].data.tolist(),[3,4])
        self.assertEqual([x['input_ids'].data.tolist() for x in first],[x['input_ids'].data.tolist() for x in second])

    def test_mismatch_falls_back_and_never_reuses_wrong_inputs(self):
        p=Processor(mismatch=True);ns=helper(p);attempts=[('first',.35),('second',.25)]
        first=list(ns['_prompt_inputs']([1],attempts));self.assertFalse(ns['_split_processor_verified'])
        self.assertEqual([x['input_ids'].data.tolist() for x in first],[[5],[6]])
        count=p.visual_calls
        second=list(ns['_prompt_inputs']([2],attempts));self.assertEqual(p.visual_calls-count,2)
        self.assertEqual(second[0]['pixel_values'].data.tolist(),[2])
