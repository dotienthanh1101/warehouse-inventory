import ast,contextlib,copy,hashlib,importlib.util,json,os,shutil,sys,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
import cv2
from PIL import Image
HERE=Path(__file__).resolve().parents[3]
spec=importlib.util.spec_from_file_location('fix_surface',HERE/'backend/app/vision/package_surface.py');surface=importlib.util.module_from_spec(spec);spec.loader.exec_module(surface)

def candidate(box=(10,10,90,90),score=.4,family='container'):return {'bounds':list(box),'score':score,'family':family}
def keep(rows,markers=()):return surface.filter_prompt_proposals(rows,markers,[])
def marker(x=40,y=40,mid=7):return {'marker_id':mid,'corners':[[x,y],[x+10,y],[x+10,y+10],[x,y+10]]}
def digest(raw):return hashlib.sha256(raw.replace(b'\r\n',b'\n')).hexdigest()

class PolicyTests(unittest.TestCase):
    def test_primary_proposal_is_retained_without_other_prompt_support(self):self.assertEqual(len(keep([candidate(family='primary')])),1)
    def test_expansion_single_family_is_not_confident_goods_evidence(self):self.assertEqual(keep([candidate()]),[])
    def test_duplicate_same_family_does_not_create_independent_votes(self):self.assertEqual(keep([candidate(),candidate(score=.6)]),[])
    def test_two_families_support_same_region(self):self.assertEqual(len(keep([candidate(),candidate(family='box')])),2)
    def test_weak_second_family_does_not_supply_vote(self):self.assertEqual(keep([candidate(),candidate(family='bag',score=.29)]),[])
    def test_nonoverlapping_families_do_not_support_each_other(self):self.assertEqual(keep([candidate(),candidate(box=(110,10,190,90),family='box')]),[])
    def test_marker_protects_uncertain_single_family(self):self.assertEqual(len(keep([candidate(score=.25)],[marker()])),1)
    def test_marker_core_at_proposal_edge_is_still_protected(self):self.assertEqual(len(keep([candidate(box=(40,40,50,50),score=.25)],[marker()])),1)
    def test_same_marker_id_on_two_units_does_not_merge_units(self):self.assertEqual(len(keep([candidate(),candidate(box=(110,10,190,90))],[marker(),marker(140,40)])),2)
    def test_no_marker_id_value_affects_geometric_support(self):self.assertEqual(keep([candidate()],[marker(mid=1)]),keep([candidate()],[marker(mid=249)]))
    def test_marker_outside_proposal_does_not_protect_background(self):self.assertEqual(keep([candidate()],[marker(150,150)]),[])
    def test_prompt_policy_keeps_original_rows_without_rewriting_bounds(self):
        row=candidate(family='primary');result=keep([row]);self.assertIs(result[0],row)
    def test_invalid_family_rejected(self):
        with self.assertRaises(ValueError):keep([candidate(family='physical_A')])
    def test_invalid_score_rejected(self):
        with self.assertRaises(ValueError):keep([candidate(score=float('nan'))])
    def test_smooth_gradient_full_frame_is_background(self):
        y,x=np.mgrid[0:180,0:240];a=(80+.15*x+.10*y).astype(np.uint8);frame=np.repeat(a[:,:,None],3,axis=2);self.assertTrue(surface.smooth_full_frame_background(frame,[0,0,240,180])['empty'])
    def test_marker_prevents_full_frame_background_rejection(self):
        frame=np.full((180,240,3),150,np.uint8);self.assertIsNone(surface.smooth_full_frame_background(frame,[0,0,240,180],[marker()]))
    def test_plain_smaller_package_is_not_full_scene_background(self):
        frame=np.full((180,240,3),150,np.uint8);self.assertIsNone(surface.smooth_full_frame_background(frame,[30,30,200,150]))
    def test_structured_foreground_not_smooth_background(self):
        frame=np.full((180,240,3),150,np.uint8);frame[30:150,70:180]=(5,10,200);self.assertFalse(surface.smooth_full_frame_background(frame,[0,0,240,180])['empty'])
    def test_foreground_marker_only_rules_remain_present(self):
        text=(HERE/'backend/app/vision/package_surface.py').read_text();self.assertIn("reason='foreground_is_label_only'",text)

class Tensor:
    def __init__(self,a):self.a=np.asarray(a,dtype=float)
    def detach(self):return self
    def float(self):return self
    def cpu(self):return self
    def clamp(self,low,high):return Tensor(np.clip(self.a,low,high))
    def tolist(self):return self.a.tolist()
    def __len__(self):return len(self.a)
    def __getitem__(self,key):return Tensor(self.a[key.a.astype(bool) if isinstance(key,Tensor) else key])
    def __setitem__(self,key,value):self.a[key]=value.a if isinstance(value,Tensor) else value
    def __gt__(self,other):return Tensor(self.a>(other.a if isinstance(other,Tensor) else other))
    def __and__(self,other):return Tensor(self.a.astype(bool)&other.a.astype(bool))
    def __float__(self):return float(self.a)

class ProposalFlowTests(unittest.TestCase):
    def test_specialized_passes_continue_after_first_object_and_find_second(self):
        source=ast.parse((HERE/'backend/app/vision/box_analysis.py').read_text());fn=next(n for n in source.body if isinstance(n,ast.FunctionDef) and n.name=='_propose');prompts=[]
        class Inputs(dict):
            def __init__(self):super().__init__(input_ids=types.SimpleNamespace(to=lambda *a:None))
        class Processor:
            def __call__(self,**kw):prompts.append(kw['text']);return Inputs()
            def post_process_grounded_object_detection(self,*a,**kw):
                # D is in broad pass; C needs specialized box and container agreement.
                choices=[([10,10,70,90],.4)] if len(prompts)==1 else [([110,10,170,90],.4)] if len(prompts) in (2,4) else []
                return [{'boxes':Tensor(np.array([x[0] for x in choices]).reshape(-1,4)),'scores':Tensor([x[1] for x in choices])}]
        v=types.SimpleNamespace(sigmoid=lambda:types.SimpleNamespace(max=lambda:types.SimpleNamespace(item=lambda:.8)))
        class Model:
            def parameters(self):return iter([types.SimpleNamespace(device='test')])
            def __call__(self,**kw):return types.SimpleNamespace(logits=v)
        namespace={'Image':Image,'cv2':cv2,'np':np,'PROMPT':'generic','_model':Model(),'_processor':Processor(),'torch':types.SimpleNamespace(inference_mode=contextlib.nullcontext,tensor=lambda a,**k:Tensor(a),float32=None),'filter_prompt_proposals':surface.filter_prompt_proposals,'nms':lambda boxes,scores,iou:list(range(len(scores)))}
        namespace['_split_processor_verified']=False
        namespace['_prompt_inputs']=lambda image,attempts:(namespace['_processor'](images=image,text=prompt,return_tensors='pt') for prompt,_ in attempts)
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'<proposal-flow-test>','exec'),namespace)
        result=namespace['_propose'](np.zeros((100,200,3),np.uint8),[],[])
        self.assertEqual(len(prompts),4);self.assertTrue(any(v[0][0]==110 for v in result));self.assertTrue(any(v[0][0]==10 for v in result))

