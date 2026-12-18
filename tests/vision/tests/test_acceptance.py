import base64,contextlib,copy,hashlib,importlib.util,io,json,socket,sys,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import numpy as np
PACKAGE=Path(__file__).resolve().parents[1];BASE=PACKAGE
spec=importlib.util.spec_from_file_location('acceptance',PACKAGE/'run.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
def dataset():
 images=[];physical={'A':23,'B':23,'C':24,'D':25}
 def add(oids,expected,condition):
  n=len(images)+1;im=Image.new('RGB',(100,100),(n*7,n*5,n*3));raw=io.BytesIO();im.save(raw,format='PNG')
  boxes=[{'box_id':'box-'+str(i),'physical_id':o,'marker_id':physical[o],'bounds':[i*40,20,i*40+35,85]} for i,o in enumerate(oids)]
  images.append({'image_id':'im-'+str(n),'file_name':str(n)+'.png','mime':'image/png','data_base64':base64.b64encode(raw.getvalue()).decode(),'width':100,'height':100,'condition':condition,'boxes':boxes,'expected_markers':expected,'exclusions':[]})
 for condition in ['normal','angle','low_light']:
  for o,mid in physical.items():add([o],[mid],condition)
 add(['A','B'],[23,23],'normal');add(['A'],[23,23],'normal');add([],[],'empty');add([],[23],'marker_only')
 return {'format':m.FORMAT,'independent_confirmed':True,'similar_pair_confirmed':True,'images':images}
class Tests(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.data=dataset();self.path=self.root/'dataset.json';self.save()
 def tearDown(self):self.tmp.cleanup()
 def save(self):self.path.write_text(json.dumps(self.data))
 def validate(self):self.save();return m.validate_dataset(self.path)
 def test_independent_set_has_complete_coverage_and_physical_ids_not_marker_ids(self):
  _,_,c=self.validate();self.assertEqual(c['physical_objects'],4);self.assertEqual(c['images'],16);self.assertFalse(c['missing_coverage'])
 def test_independence_must_be_explicit(self):
  self.data['independent_confirmed']=False
  with self.assertRaisesRegex(ValueError,'xac nhan'):self.validate()
 def test_identical_bytes_cannot_inflate_samples(self):
  self.data['images'][1]['data_base64']=self.data['images'][0]['data_base64']
  with self.assertRaisesRegex(ValueError,'giong het byte'):self.validate()
 def test_two_markers_on_one_box_still_one_physical_box(self):
  im=self.data['images'][13];score=m.detection_score(im,{'boxes':[{'bounds':im['boxes'][0]['bounds'],'suggested_marker_id':23,'status':'proposed'}],'markers':[{'marker_id':23},{'marker_id':23}]})
  self.assertEqual(score['expected_boxes'],1);self.assertEqual(score['expected_markers'],2);self.assertEqual(score['count_absolute_error'],0)
 def test_distinct_same_product_boxes_do_not_collapse(self):
  im=self.data['images'][12];score=m.detection_score(im,{'boxes':[{'bounds':b['bounds'],'suggested_marker_id':23} for b in im['boxes']],'markers':[{'marker_id':23},{'marker_id':23}]})
  self.assertEqual(score['matched_boxes_iou_0_5'],2);self.assertEqual(score['matched_with_correct_type'],2)
 def test_one_prediction_cannot_match_two_boxes(self):
  truth=[{'bounds':[0,0,10,10]},{'bounds':[0,0,10,10]}];self.assertEqual(len(m.maximum_matches(truth,[{'bounds':[0,0,10,10]}])),1)
 def test_maximum_match_reassigns_greedy_conflict(self):
  truth=[{'bounds':[0,0,10,10]},{'bounds':[5,0,15,10]}];pred=[{'bounds':[2,0,12,10]},{'bounds':[0,0,8,10]}]
  self.assertEqual(len(m.maximum_matches(truth,pred,.5)),2)
 def test_marker_only_is_negative_control_not_a_new_box(self):
  row=m.detection_score(self.data['images'][-1],{'boxes':[{'bounds':[0,0,20,20],'status':'proposed'}],'markers':[{'marker_id':23}]})
  self.assertEqual(row['expected_boxes'],0);self.assertEqual(row['extra_boxes'],1);self.assertTrue(row['negative_control'])
  qs=m.make_queries(self.data['images']);self.assertTrue(all(q['image']['image_id']!='im-16' for q in qs))
 def test_bad_coordinates_boolean_ids_and_duplicate_physical_id_rejected(self):
  original=copy.deepcopy(self.data)
  for mutate in [lambda d:d['images'][0]['boxes'][0].update(bounds=[0,0,101,99]),lambda d:d['images'][0]['boxes'][0].update(marker_id=True),lambda d:d['images'][0]['boxes'].append(copy.deepcopy(d['images'][0]['boxes'][0]))]:
   self.data=copy.deepcopy(original);mutate(self.data)
   with self.assertRaises(ValueError):self.validate()
 def test_same_physical_unit_cannot_change_product_id(self):
  self.data['images'][4]['boxes'][0]['marker_id']=24
  with self.assertRaisesRegex(ValueError,'giu nguyen'):self.validate()
 def test_missing_controls_and_novel_gallery_cannot_pass_protocol(self):
  self.data['images']=self.data['images'][:12]
  with self.assertRaisesRegex(ValueError,'Chua du bo anh'):self.validate()
 def test_queries_use_full_gallery_and_have_no_same_image_leak(self):
  qs=m.make_queries(self.data['images']);self.assertEqual(sum(q['truth']=='new' for q in qs),4);self.assertEqual(sum(q['truth']=='repeat' for q in qs),11)
  for q in qs:
   self.assertTrue(all(old['image_id']!=q['image']['image_id'] for old,b in q['references']))
   self.assertEqual(q['truth']=='repeat',any(b['physical_id']==q['box']['physical_id'] for old,b in q['references']))
 def test_uncertain_defaults_new_but_suspect_or_error_blocks(self):
  q=copy.deepcopy(m.make_queries(self.data['images'])[0]);q['box']['marker_id']=249;keys=[(q['image']['image_id'],q['box']['box_id'],old['image_id'],b['box_id']) for old,b in q['references']];pairs={k:{'outcome':'new_candidate'} for k in keys}
  self.assertTrue(m.query_result(q,pairs)['auto_new']);pairs[keys[-1]]={'outcome':'not_evaluable'};self.assertTrue(m.query_result(q,pairs)['auto_new']);pairs[keys[-1]]={'outcome':'suspected_duplicate'};self.assertTrue(m.query_result(q,pairs)['manual_review']);pairs[keys[-1]]={'outcome':'new_candidate','runtime_error':True};r=m.query_result(q,pairs);self.assertFalse(r['auto_new']);self.assertTrue(r['runtime_error']);self.assertFalse(r['manual_review'])
 def test_same_type_missed_repeat_counts_as_false_auto_new(self):
  q=next(q for q in m.make_queries(self.data['images']) if q['truth']=='repeat');pairs={(q['image']['image_id'],q['box']['box_id'],old['image_id'],b['box_id']):{'outcome':'new_candidate'} for old,b in q['references']};self.assertTrue(m.query_result(q,pairs)['false_auto_new'])
 def test_missing_marker_count_is_not_hidden_by_different_id(self):
  im=self.data['images'][0];r=m.detection_score(im,{'boxes':[],'markers':[{'marker_id':24}]});self.assertEqual(r['missing_marker_occurrences'],1);self.assertEqual(r['extra_marker_occurrences'],1);self.assertEqual(r['correct_marker_occurrences'],0)
 def test_unknown_source_is_refused_without_writes(self):
  for rel in json.loads((PACKAGE/'source_manifest.json').read_text())['files']:
   p=self.root/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('user-custom')
  before={p.relative_to(self.root):p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
  with self.assertRaisesRegex(ValueError,'Nguon xu ly anh'):m.source_guard(self.root)
  self.assertEqual(before,{p.relative_to(self.root):p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
 def test_offline_scope_blocks_network_and_restores_socket(self):
  original=socket.socket.connect
  with m.offline_models():
   with self.assertRaisesRegex(OSError,'Offline acceptance'):socket.create_connection(('example.com',443))
  self.assertIs(socket.socket.connect,original)
 def test_prepare_only_adds_an_offline_label_tool(self):
  p=self.root/'backend/app/App.py';p.parent.mkdir(parents=True);p.write_text('keep');folder=m.prepare(self.root)
  self.assertEqual(p.read_text(),'keep');self.assertTrue((folder/'label.html').is_file());self.assertFalse((self.root/'data').exists())
 def fake_modules(self,fail=False):
  byraw={hashlib.sha256(base64.b64decode(im['data_base64'])).hexdigest():im for im in self.data['images']}
  def decode(a,flag):
   im=byraw[hashlib.sha256(a.tobytes()).hexdigest()];out=np.zeros((100,100,3),dtype=np.uint8);out[0,0,0]=int(im['image_id'].split('-')[1]);return out
  byid={int(im['image_id'].split('-')[1]):im for im in self.data['images']}
  def analyze(frame):
   im=byid[int(frame[0,0,0])];return {'boxes':[{'bounds':b['bounds'],'suggested_marker_id':b['marker_id'],'status':'proposed'} for b in im['boxes']],'markers':[{'marker_id':x} for x in im['expected_markers']]}
  class Engine:
   devices={'fixture-cpu'}
   def embed(self,scene,boxes):return {b['box_id']:b['physical_id'] for b in boxes}
   def match_scenes(self,new,old):
    if fail:raise RuntimeError('fixture failure')
    return {}
  @contextlib.contextmanager
  def engine():yield Engine()
  def compare(new,old,a,b,af,bf,matches):return {'outcome':'suspected_duplicate' if af==bf else 'new_candidate','inliers':0,'evaluation_status':'usable'}
  return {'cv2':types.SimpleNamespace(__version__='fixture',IMREAD_COLOR=1,imdecode=decode),'torch':types.SimpleNamespace(__version__='fixture',cuda=types.SimpleNamespace(is_available=lambda:False)),'backend.app.vision.box_analysis':types.SimpleNamespace(MODEL_ID='fixture-detector',analyze_frame=analyze),'backend.app.comparison.visual_similarity':types.SimpleNamespace(MODEL_ID='fixture-appearance',LOW_SIM=.4,HIGH_SIM=.75,EDGE=640,ENGINE_VERSION='fixture',prepare_scene=lambda frame,markers,exclusions:frame,prepare_comparison_boxes=lambda *args:None,comparison_engine=engine,compare_regions=compare)}
 def test_end_to_end_harness_preserves_source_data_and_reports_correct_denominators(self):
  p=self.root/'data/warehouse.db';p.parent.mkdir();p.write_bytes(b'private-data');guard={'fixture':'unchanged'}
  with patch.object(m,'ensure_backend_stopped'),patch.object(m,'source_guard',return_value=guard),patch.dict(sys.modules,self.fake_modules()),contextlib.redirect_stdout(io.StringIO()):report=m.evaluate(self.root,self.path,self.root/'report')
  self.assertEqual(p.read_bytes(),b'private-data');self.assertEqual(report['summary']['queries']['total'],15);self.assertEqual(report['summary']['queries']['novel_auto_new'],4);self.assertEqual(report['summary']['queries']['repeat_false_auto_new'],0);self.assertEqual(report['summary']['queries']['manual_review'],11);self.assertEqual(report['summary']['detection']['expected_boxes'],15);self.assertEqual(report['summary']['detection']['negative_images_with_false_proposals'],0);self.assertEqual(report['status'],'measured_not_general_certification');self.assertTrue((self.root/'report/report.html').is_file())
 def test_model_errors_are_incomplete_and_never_reported_as_new(self):
  with patch.object(m,'ensure_backend_stopped'),patch.object(m,'source_guard',return_value={}),patch.dict(sys.modules,self.fake_modules(fail=True)),contextlib.redirect_stdout(io.StringIO()):r=m.evaluate(self.root,self.path,self.root/'report')
  self.assertEqual(r['status'],'incomplete_runtime_errors');self.assertEqual(r['summary']['queries']['novel_auto_new'],0);self.assertEqual(r['summary']['queries']['runtime_errors'],15);self.assertFalse(r['repeat_auto_new_safety_on_this_dataset'])
 def test_html_report_escapes_untrusted_text(self):
  m.write_report(self.root/'report',{'status':'incomplete','limits':['<script>bad</script>'],'error':'<img src=x onerror=alert(1)>'})
  text=(self.root/'report/report.html').read_text();self.assertNotIn('<script>bad',text);self.assertIn('&lt;script&gt;',text)
if __name__=='__main__':unittest.main(verbosity=2)
