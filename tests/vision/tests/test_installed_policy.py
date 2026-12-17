"""Cross-check the new harness against the existing create_check policy, without models or DB."""
import math,ast,contextlib,importlib.util,itertools,types,unittest
from pathlib import Path
from collections import defaultdict
from datetime import datetime,timezone
from uuid import uuid4
P=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('harness',P/'run.py');h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
SOURCE=P.parents[1]/'backend/app/comparison/duplicate_check.py'
tree=ast.parse(SOURCE.read_text());functions=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('_base','_comparison_rank','_failed','visual_candidate','automatic_reference','create_check')]
class PolicyTests(unittest.TestCase):
 def test_all_reference_outcomes_match_installed_default_decision(self):
  # Use the actual installed baseline function body rather than rewriting its rule.
  for count in (1,2,3):
   for outcomes in itertools.product(('new_candidate','suspected_duplicate','not_evaluable'),repeat=count):
    for same_type in (False,True):
     refs=[{'comparison_id':'c'+str(i),'instance_id':'inst'+str(i),'review_id':'r'+str(i),'source_box_id':'b'+str(i),'marker_id':23 if same_type else 24,'reference_state':'recorded','recorded_at':'2026-11-13','image_url':str(i),'width':100,'height':100,'bounds':[0,0,100,100],'image_markers':[],'excluded_regions':[]} for i in range(count)]
     history={'references':refs,'history_issues':[],'reference_receipts':[],'history_heads':[],'capture_count':count,'receipt_count':count}
     class Engine:
      devices={'fixture'}
      def embed(self,scene,boxes):return {b['box_id']:{} for b in boxes}
      def match_scenes(self,a,b):return {}
     @contextlib.contextmanager
     def engine():yield Engine()
     ns={'math':math,'defaultdict':defaultdict,'datetime':datetime,'timezone':timezone,'uuid4':uuid4,'ENGINE_VERSION':'fixture','LOW_SIM':.4,'HIGH_SIM':.75,'MODEL_ID':'fixture','validate_review':lambda d:None,'review_fingerprint':lambda d:'fixture','load_session_history':lambda *args:history,'_load':lambda *args:None,'prepare_scene':lambda *args:{},'prepare_comparison_boxes':lambda *args:None,'surface_metadata':lambda *args:{},'comparison_engine':engine,'save_check':lambda d:None,'compare_regions':lambda new,old,box,ref,*args:{'outcome':outcomes[int(ref['comparison_id'][1:])],'appearance':{'original':.5,'masked':.5},'inliers':0,'note':'fixture'}}
     exec(compile(ast.Module(body=functions,type_ignores=[]),str(SOURCE),'exec'),ns)
     document={'review_id':'current','revision':1,'width':100,'height':100,'image_url':'current','analysis':{'markers':[]},'human_review':{'boxes':[{'box_id':'box','bounds':[0,0,100,100],'marker_id':23}],'excluded_regions':[]}}
     report=ns['create_check']('session',document)
     q={'image':{'image_id':'query'},'box':{'box_id':'box','physical_id':'A','marker_id':23},'references':[({'image_id':r['review_id']},{'box_id':r['source_box_id'],'marker_id':r['marker_id']}) for r in refs],'query_id':'q','truth':'new'}
     pairs={('query','box',r['review_id'],r['source_box_id']):{'outcome':outcomes[i]} for i,r in enumerate(refs)}
     self.assertEqual(h.query_result(q,pairs)['auto_new'],report['results'][0]['default_decision']=='new',outcomes)
if __name__=='__main__':unittest.main(verbosity=2)
