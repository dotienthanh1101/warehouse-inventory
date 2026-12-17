"""Independent image acceptance for the installed local pipeline; never writes inventory."""
from __future__ import annotations
import argparse,base64,collections,contextlib,hashlib,html,importlib,io,json,math,os,re,shutil,socket,sys,time
from datetime import datetime,timezone
from pathlib import Path
from uuid import uuid4

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
FORMAT='warehouse-cv-holdout-v1'
MAX_DATASET=160*1024**2
MAX_IMAGE=12*1024**2
MAX_PIXELS=16_000_000
MAX_IMAGES=24

def sha(raw):return hashlib.sha256(raw).hexdigest()
def normalized(raw):return sha(raw.replace(b'\r\n',b'\n'))
def stamp():return datetime.now(timezone.utc).isoformat()
def rectangle(value,w,h):
 if not isinstance(value,list) or len(value)!=4 or not all(type(v) in (int,float) and math.isfinite(v) for v in value):raise ValueError('Toa do vung khong hop le.')
 a,b,c,d=value
 if not 0<=a<c<=w or not 0<=b<d<=h:raise ValueError('Vung nam ngoai anh.')
 return value

def validate_dataset(path,require_protocol=True):
 from PIL import Image
 path=Path(path)
 if path.stat().st_size>MAX_DATASET:raise ValueError('Dataset vuot 160 MiB.')
 dataset=json.loads(path.read_text(encoding='utf-8-sig'))
 if dataset.get('format')!=FORMAT:raise ValueError('Sai dinh dang dataset.')
 if dataset.get('independent_confirmed') is not True:raise ValueError('Chua xac nhan anh/vat moi, khong dung de chinh nguong.')
 images=dataset.get('images')
 if not isinstance(images,list) or not 1<=len(images)<=MAX_IMAGES:raise ValueError('Can 1-24 anh da gan nhan.')
 ids=set();hashes=set();objects={};views=collections.defaultdict(set);conditions=set();coverage=set();raws={}
 for image in images:
  image_id=image.get('image_id');name=image.get('file_name')
  if not isinstance(image_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,60}',image_id) or image_id in ids:raise ValueError('Ma anh bi trung hoac khong hop le.')
  ids.add(image_id)
  if not isinstance(name,str) or len(name)>200 or '/' in name or '\\' in name or any(ord(c)<32 for c in name):raise ValueError('Ten anh khong hop le.')
  encoded=image.get('data_base64')
  if not isinstance(encoded,str) or len(encoded)>MAX_IMAGE*4//3+4:raise ValueError('Anh vuot 12 MiB.')
  try:raw=base64.b64decode(encoded,validate=True)
  except Exception:raise ValueError('Du lieu anh base64 khong hop le.') from None
  if not raw or len(raw)>MAX_IMAGE:raise ValueError('Anh rong hoac qua lon.')
  fingerprint=sha(raw)
  if fingerprint in hashes:raise ValueError('Co hai anh giong het byte; khong tinh thanh hai luot chup.')
  hashes.add(fingerprint)
  try:
   with Image.open(io.BytesIO(raw)) as im:
    w,h=im.size
    if im.format not in ('JPEG','PNG') or w*h>MAX_PIXELS or min(w,h)<80:raise ValueError('Chi dung JPEG/PNG 80px tro len, toi da 16 megapixel.')
    im.verify()
  except (OSError,SyntaxError):raise ValueError('Khong doc duoc anh da gan nhan.') from None
  if image.get('width')!=w or image.get('height')!=h:raise ValueError('Kich thuoc anh khong khop nhan; xoay anh va gan nhan lai neu can.')
  boxes=image.get('boxes');expected=image.get('expected_markers');exclusions=image.get('exclusions',[])
  if not isinstance(boxes,list) or len(boxes)>50 or not isinstance(expected,list) or len(expected)>100 or not all(type(v) is int and 0<=v<=249 for v in expected):raise ValueError('Vung vat/ID marker mong doi khong hop le.')
  if not isinstance(exclusions,list) or len(exclusions)>100:raise ValueError('Vung che khong hop le.')
  seen=set();local_ids=set()
  for box in boxes:
   oid=box.get('physical_id');bid=box.get('box_id');mid=box.get('marker_id')
   if not isinstance(oid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,32}',oid) or oid in seen:raise ValueError('Moi vat vat ly chi khoanh mot vung trong moi anh; dat ma A, B, C...')
   if not isinstance(bid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,60}',bid) or bid in local_ids:raise ValueError('Ma vung bi trung hoac khong hop le.')
   seen.add(oid);local_ids.add(bid)
   if type(mid) is not int or not 0<=mid<=249:raise ValueError('ID loai hang phai la so nguyen 0-249.')
   if oid in objects and objects[oid]!=mid:raise ValueError('Cung mot vat vat ly phai giu nguyen ID loai hang.')
   objects[oid]=mid;views[oid].add(image_id);rectangle(box.get('bounds'),w,h)
  for rect in exclusions:rectangle(rect,w,h)
  condition=image.get('condition','normal')
  if condition not in ('normal','angle','low_light','blur','occluded','empty','marker_only'):raise ValueError('Dieu kien anh khong hop le.')
  conditions.add(condition)
  if len(boxes)>=2:coverage.add('multi_object')
  if not boxes and not expected:coverage.add('empty')
  if not boxes and expected:coverage.add('marker_only')
  if len(boxes)==1 and collections.Counter(expected)[boxes[0]['marker_id']]>=2:coverage.add('multi_label')
  raws[image_id]=raw
  image['sha256']=fingerprint
 missing=[]
 if dataset.get('similar_pair_confirmed') is not True:missing.append('xac nhan co hai vat khac nhau giong bao bi, cung ID loai hang')
 if len(objects)<4:missing.append('it nhat 4 vat vat ly khac nhau')
 if sum(len(v)>=3 for v in views.values())<4:missing.append('4 vat, moi vat xuat hien trong it nhat 3 anh khac nhau')
 if max(collections.Counter(objects.values()).values(),default=0)<2:missing.append('2 vat khac nhau mang cung ID loai hang (uu tien cung bao bi)')
 for flag,title in [('multi_object','anh co nhieu vat'),('multi_label','mot vat hai nhan cung ID'),('empty','anh chi co nen'),('marker_only','anh chi co nen va marker roi')]:
  if flag not in coverage:missing.append(title)
 if 'angle' not in conditions:missing.append('anh thay doi goc chup')
 if not conditions.intersection({'low_light','blur','occluded'}):missing.append('anh kho: toi/mo/che mot phan')
 if len(objects)>8 or sum(len(im['boxes']) for im in images)>80:raise ValueError('Bo nho nay toi da 8 vat vat ly va 80 vung trong tat ca anh.')
 generated=make_queries(images)
 if sum(q['truth']=='new' for q in generated)<4:missing.append('4 luot vat moi co anh tham chieu cua vat khac; chup rieng moi vat o luot dau')
 if sum(q['truth']=='repeat' for q in generated)<8:missing.append('it nhat 8 luot chup lai co tham chieu cung vat')
 if require_protocol and missing:raise ValueError('Chua du bo anh: '+'; '.join(missing)+'.')
 return dataset,raws,{'physical_objects':len(objects),'images':len(images),'missing_coverage':missing,'views_by_object':{k:len(v) for k,v in views.items()},'independence':'user-declared; exact byte duplicates rejected, not proof of unseen training data'}

def iou(a,b):
 x=max(0,min(a[2],b[2])-max(a[0],b[0]));y=max(0,min(a[3],b[3])-max(a[1],b[1]));inter=x*y
 union=(a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-inter
 return inter/union if union else 0

def maximum_matches(truth,predicted,threshold=.5):
 # Maximum-cardinality bipartite match. Repeated marker IDs do not collapse units.
 edges=[[j for j,p in enumerate(predicted) if iou(t['bounds'],p['bounds'])>=threshold] for t in truth]
 owners={}
 def add(i,seen):
  for j in edges[i]:
   if j in seen:continue
   seen.add(j)
   if j not in owners or add(owners[j],seen):owners[j]=i;return True
  return False
 for i in range(len(truth)):add(i,set())
 return sorted((i,j) for j,i in owners.items())

def detection_score(image,analysis):
 truth=image['boxes'];pred=analysis.get('boxes',[]);matches=maximum_matches(truth,pred)
 expected=collections.Counter(image['expected_markers']);read=collections.Counter(m['marker_id'] for m in analysis.get('markers',[]))
 correct=sum(pred[j].get('suggested_marker_id')==truth[i]['marker_id'] for i,j in matches)
 return {'image_id':image['image_id'],'condition':image.get('condition','normal'),'expected_boxes':len(truth),'predicted_boxes':len(pred),'matched_boxes_iou_0_5':len(matches),'missed_boxes':len(truth)-len(matches),'extra_boxes':len(pred)-len(matches),'matched_with_correct_type':correct,'count_absolute_error':abs(len(truth)-len(pred)),'expected_markers':sum(expected.values()),'read_markers':sum(read.values()),'correct_marker_occurrences':sum((expected&read).values()),'missing_marker_occurrences':sum((expected-read).values()),'extra_marker_occurrences':sum((read-expected).values()),'auto_clear_proposals':sum(b.get('status')=='proposed' for b in pred),'negative_control':not truth,'detection_error':bool(analysis.get('detection_error'))}

def make_queries(images):
 gallery={}
 for im in images:
  for box in im['boxes']:gallery.setdefault(box['physical_id'],(im,box))
 queries=[]
 for im in images:
  for box in im['boxes']:
   first=gallery[box['physical_id']]
   novel=(first[0]['image_id'],first[1]['box_id'])==(im['image_id'],box['box_id'])
   refs=[(old,b) for oid,(old,b) in gallery.items() if old['image_id']!=im['image_id'] and (not novel or oid!=box['physical_id'])]
   if refs:queries.append({'query_id':im['image_id']+':'+box['box_id'],'image':im,'box':box,'references':refs,'truth':'new' if novel else 'repeat'})
 return queries

def query_result(query,pairs):
 measured=[pairs[(query['image']['image_id'],query['box']['box_id'],old['image_id'],b['box_id'])] for old,b in query['references']]
 runtime_error=any(p.get('runtime_error') for p in measured)
 # Match V7: same type and ambiguous overlapping regions require human review.
 box=query['box']; b=box.get('bounds')
 overlap=bool(b and any(other.get('box_id')!=box['box_id'] and min(b[2],other['bounds'][2])>max(b[0],other['bounds'][0]) and min(b[3],other['bounds'][3])>max(b[1],other['bounds'][1]) for other in query['image'].get('boxes',[])))
 same_type=any(box.get('marker_id') is not None and box['marker_id']==ref.get('marker_id') for _,ref in query['references'])
 auto_new=bool(measured) and not runtime_error and not overlap and not same_type and all(p.get('outcome')=='new_candidate' for p in measured)
 return {'query_id':query['query_id'],'physical_id':query['box']['physical_id'],'truth':query['truth'],'reference_count':len(measured),'auto_new':auto_new,'runtime_error':runtime_error,'manual_review':not auto_new and not runtime_error,'suspected_duplicate':any(p.get('outcome')=='suspected_duplicate' for p in measured),'false_auto_new':auto_new and query['truth']=='repeat'}

def summaries(detections,queries,pairs):
 totals={k:sum(r[k] for r in detections) for k in ['expected_boxes','predicted_boxes','matched_boxes_iou_0_5','missed_boxes','extra_boxes','matched_with_correct_type','count_absolute_error','expected_markers','read_markers','correct_marker_occurrences','missing_marker_occurrences','extra_marker_occurrences','auto_clear_proposals']}
 totals['images']=len(detections);totals['detection_errors']=sum(r['detection_error'] for r in detections)
 totals['negative_images_with_false_proposals']=sum(r['negative_control'] and r['predicted_boxes']>0 for r in detections)
 return {'detection':totals,'queries':{'total':len(queries),'novel':sum(q['truth']=='new' for q in queries),'repeat':sum(q['truth']=='repeat' for q in queries),'novel_auto_new':sum(q['truth']=='new' and q['auto_new'] for q in queries),'repeat_false_auto_new':sum(q['false_auto_new'] for q in queries),'manual_review':sum(q['manual_review'] for q in queries),'runtime_errors':sum(q['runtime_error'] for q in queries)},'pairs':{'total':len(pairs),'same_physical':sum(p['same_physical'] for p in pairs),'different_physical':sum(not p['same_physical'] for p in pairs),'different_suspected_duplicate':sum(not p['same_physical'] and p.get('outcome')=='suspected_duplicate' for p in pairs),'runtime_errors':sum(p.get('runtime_error',False) for p in pairs)}}

def source_guard(root):
 manifest=json.loads((HERE/'source_manifest.json').read_text(encoding='utf-8'))
 result={}
 for rel,expected in manifest['files'].items():
  p=root/rel
  if not p.is_file() or p.is_symlink():raise ValueError('Thieu file nguon hoac file la lien ket: '+rel)
  value=normalized(p.read_bytes())
  if value not in expected:raise ValueError('Nguon xu ly anh da khac ban doi chieu: '+rel+'. Khong sua file; can doi chieu lai truoc khi do.')
  result[rel]=value
 return result

@contextlib.contextmanager
def offline_models():
 from unittest.mock import patch
 old={k:os.environ.get(k) for k in ('HF_HUB_OFFLINE','TRANSFORMERS_OFFLINE')}
 os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
 def blocked(*args,**kwargs):raise OSError('Offline acceptance: model must already exist in local cache')
 try:
  with patch('socket.socket.connect',blocked),patch('socket.create_connection',blocked):yield
 finally:
  for k,v in old.items():
   if v is None:os.environ.pop(k,None)
   else:os.environ[k]=v

def ensure_backend_stopped():
 with socket.socket() as s:
  s.settimeout(.25)
  if s.connect_ex(('127.0.0.1',8000))==0:raise ValueError('Dung backend bang Ctrl+C truoc khi do GPU. Khoi dong lai: .\\.venv\\Scripts\\python.exe -m uvicorn backend.app.daily_api:app --host 127.0.0.1 --port 8000 --no-access-log')

def percentile(values,p):
 if not values:return None
 values=sorted(values);return round(values[max(0,math.ceil(len(values)*p)-1)],2)

def write_report(folder,report):
 folder.mkdir(parents=True,exist_ok=True)
 (folder/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
 esc=lambda x:html.escape(str(x))
 sums=report.get('summary',{});rows=[]
 for group,values in sums.items():
  rows.append('<h2>'+esc(group)+'</h2><table>'+''.join('<tr><td>'+esc(k)+'</td><td>'+esc(v)+'</td></tr>' for k,v in values.items())+'</table>')
 text='''<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Nghiệm thu CV local</title><style>body{font:16px system-ui;max-width:1000px;margin:35px auto;padding:0 20px;color:#17344e}table{border-collapse:collapse;width:100%}td{border-bottom:1px solid #dce5ef;padding:9px}pre{white-space:pre-wrap;overflow-wrap:anywhere}h1{font-size:27px}</style><h1>Kiểm định chất lượng ảnh local</h1>'''
 text+='<p>Trạng thái: <b>'+esc(report['status'])+'</b></p><p>Không ghi dữ liệu kiểm kê, không sửa mô hình/ngưỡng. Điểm tương tự không phải phần trăm chính xác.</p>'+''.join(rows)
 text+='<h2>Giới hạn</h2><ul>'+''.join('<li>'+esc(x)+'</li>' for x in report.get('limits',[]))+'</ul><p>Chi tiết từng ảnh, cặp và truy vấn nằm trong results.json cùng thư mục.</p>'
 if report.get('error'):text+='<p>Chưa hoàn tất: '+esc(report['error'])+'</p>'
 (folder/'report.html').write_text(text,encoding='utf-8')

def evaluate(root,dataset_path,output=None):
 # No imports of auth, database, review routes or camera; only the two vision modules.
 ensure_backend_stopped();guard=source_guard(root)
 dataset,raws,coverage=validate_dataset(dataset_path)
 folder=output or root/'docs'/('cv_acceptance_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid4().hex[:8])
 report={'format':'warehouse-cv-acceptance-result-v1','status':'running','created_at':stamp(),'dataset_sha256':sha(Path(dataset_path).read_bytes()),'source_sha256':guard,'coverage':coverage,'independence_confirmed_by_user':True,'images':[{'image_id':im['image_id'],'sha256':im['sha256'],'condition':im.get('condition','normal')} for im in dataset['images']],'inventory_modified':False,'thresholds_changed':False,'network_used':False,'limits':['Mẫu nhỏ trên các vật vừa gán nhãn; không suy rộng sang mọi kho hoặc bao bì.','Độc lập do người thu thập xác nhận; công cụ không chứng minh ảnh/vật chưa có trong tập huấn luyện của mô hình.','Đọc marker đánh giá theo số lần xuất hiện từng ID trong ảnh; không chứng nhận định vị góc marker.','Đối chiếu dùng vùng vật gán tay đúng như vùng đã hiệu chỉnh; chất lượng tự đề xuất vùng được báo riêng.','Gallery kiểm định cố định có tham chiếu đầy đủ; không thay thế kiểm tra lịch sử/SQLite/ghi nhận/chốt phiên.','Nhãn marker rời và nền trống được đánh giá ở tự đề xuất vùng; không coi ảnh không có vật là truy vấn hàng mới.','Không phải kiểm tải, độ mượt camera hoặc nghiệm thu HTTPS.'],'detections':[],'queries':[],'pairs':[]}
 folder.mkdir(parents=True,exist_ok=False)
 old_bytecode=sys.dont_write_bytecode;sys.dont_write_bytecode=True
 try:
  sys.path.insert(0,str(root))
  import cv2,numpy as np,torch
  report['environment']={'python':sys.version.split()[0],'opencv':cv2.__version__,'torch':torch.__version__,'cuda_available':torch.cuda.is_available(),'gpu':torch.cuda.get_device_name(0) if torch.cuda.is_available() else None}
  with offline_models():
   ba=importlib.import_module('backend.app.vision.box_analysis');vs=importlib.import_module('backend.app.comparison.visual_similarity')
   if (vs.LOW_SIM,vs.HIGH_SIM)!=(.4,.75):raise ValueError('Nguong dang dung khac 0.40/0.75; can doi chieu lai, khong tu doi nguong.')
   report['models']={'detector':ba.MODEL_ID,'appearance':vs.MODEL_ID,'engine_version':vs.ENGINE_VERSION,'low':vs.LOW_SIM,'high':vs.HIGH_SIM,'edge':vs.EDGE}
   if torch.cuda.is_available():torch.cuda.reset_peak_memory_stats()
   images=dataset['images'];analyses={}
   def decode(im):
    data=cv2.imdecode(np.frombuffer(raws[im['image_id']],dtype=np.uint8),cv2.IMREAD_COLOR)
    if data is None or data.shape[:2]!=(im['height'],im['width']):raise ValueError('Anh giai ma khong khop toa do: '+im['image_id'])
    return data
   for i,im in enumerate(images,1):
    print(f'1/2 · Phan tich anh {i}/{len(images)}: {im["image_id"]}',flush=True)
    started=time.perf_counter();analysis=ba.analyze_frame(decode(im));analyses[im['image_id']]=analysis
    row=detection_score(im,analysis);row['elapsed_ms']=round((time.perf_counter()-started)*1000,2);report['detections'].append(row)
   if getattr(ba,'_model',None) is not None:ba._model.to('cpu')
   if torch.cuda.is_available():torch.cuda.empty_cache()
   scenes=collections.OrderedDict();features={};wanted=collections.defaultdict(list);queries=make_queries(images)
   for q in queries:
    for old,b in q['references']:
     key=(q['image']['image_id'],q['box']['box_id'],old['image_id'],b['box_id'])
     if key not in wanted[(q['image']['image_id'],old['image_id'])]:wanted[(q['image']['image_id'],old['image_id'])].append(key)
   by_image={im['image_id']:im for im in images};pairs={}
   def scene(iid):
    if iid not in scenes:
     im=by_image[iid];scenes[iid]=vs.prepare_scene(decode(im),analyses[iid]['markers'],im.get('exclusions',[]))
     vs.prepare_comparison_boxes(scenes[iid],im['boxes'])
    scenes.move_to_end(iid)
    while len(scenes)>2:scenes.popitem(last=False)
    return scenes[iid]
   with vs.comparison_engine() as engine:
    for i,((newid,oldid),keys) in enumerate(wanted.items(),1):
     print(f'2/2 · Doi chieu canh {i}/{len(wanted)}; {len(keys)} cap vung',flush=True)
     started=time.perf_counter();new=scene(newid);old=scene(oldid)
     try:
      for iid,sc in [(newid,new),(oldid,old)]:
       if iid not in features:features[iid]=engine.embed(sc,by_image[iid]['boxes'])
      matches=engine.match_scenes(new,old)
      for key in keys:
       a=next(b for b in by_image[newid]['boxes'] if b['box_id']==key[1]);b=next(b for b in by_image[oldid]['boxes'] if b['box_id']==key[3])
       value=vs.compare_regions(new,old,a,b,features[newid][key[1]],features[oldid][key[3]],matches)
       if value['outcome']=='new_candidate' and a['marker_id']==b['marker_id']:
        value['outcome']='not_evaluable'
       json.dumps(value,allow_nan=False)
       pairs[key]={'pair':list(key),'same_physical':a['physical_id']==b['physical_id'],'outcome':value['outcome'],'appearance':value.get('appearance'),'inliers':value.get('inliers'),'quality':value.get('quality'),'evaluation_status':value.get('evaluation_status'),'mask_warning':value.get('mask_warning'),'runtime_error':False}
     except (ValueError,RuntimeError,OSError) as e:
      for key in keys:
       a=next(b for b in by_image[newid]['boxes'] if b['box_id']==key[1]);b=next(b for b in by_image[oldid]['boxes'] if b['box_id']==key[3])
       pairs[key]={'pair':list(key),'same_physical':a['physical_id']==b['physical_id'],'outcome':'not_evaluable','runtime_error':True,'error_type':type(e).__name__}
     report.setdefault('scene_times_ms',[]).append(round((time.perf_counter()-started)*1000,2))
    report['devices_used']=sorted(engine.devices)
   report['pairs']=list(pairs.values());report['queries']=[query_result(q,pairs) for q in queries]
   report['summary']=summaries(report['detections'],report['queries'],report['pairs'])
   if torch.cuda.is_available():report['peak_vram_allocated_mib']=round(torch.cuda.max_memory_allocated()/1024**2,2)
   report['timing']={'analysis_first_ms':report['detections'][0]['elapsed_ms'],'analysis_later_p95_ms':percentile([x['elapsed_ms'] for x in report['detections'][1:]],.95),'scene_comparison_p95_ms':percentile(report.get('scene_times_ms',[]),.95)}
   if source_guard(root)!=guard:raise ValueError('Nguon thay doi trong khi do; ket qua khong dung de nghiem thu.')
   failed=report['summary']['detection']['detection_errors'] or report['summary']['pairs']['runtime_errors']
   report['status']='incomplete_runtime_errors' if failed else 'measured_not_general_certification'
   report['repeat_auto_new_safety_on_this_dataset']=not failed and report['summary']['queries']['repeat']>0 and report['summary']['queries']['repeat_false_auto_new']==0
 except BaseException as e:
  report['status']='incomplete';report['error']=type(e).__name__+(': '+str(e) if isinstance(e,ValueError) else '')
  write_report(folder,report);print('CHUA HOAN TAT. BAO CAO:',folder/'results.json',flush=True);raise
 finally:
  sys.dont_write_bytecode=old_bytecode
 write_report(folder,report)
 print(json.dumps(report['summary'],ensure_ascii=False,indent=2));print('BAO CAO:',folder/'report.html');print('GUI LAI:',folder/'results.json')
 return report

def prepare(root):
 folder=root/'docs'/('cv_dataset_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid4().hex[:8]);folder.mkdir(parents=True,exist_ok=False)
 shutil.copyfile(HERE/'label.html',folder/'label.html')
 print('DA TAO CONG CU GAN NHAN NGOAI TUYEN:',folder/'label.html')
 print('Mo file tren. Chon 16 anh MOI, gan ma VAT VAT LY va khoanh toan bo tung vat. Luu dataset.json.')
 print('Khong sua React/backend, khong doc database, khong chup camera, khong ghi kiem ke.')
 return folder

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project',type=Path,default=ROOT)
 g=p.add_mutually_exclusive_group(required=True);g.add_argument('--prepare',action='store_true');g.add_argument('--validate',type=Path);g.add_argument('--evaluate',type=Path);g.add_argument('--self-test',action='store_true')
 a=p.parse_args();root=a.project.resolve()
 try:
  if not (root/'backend/app/comparison/visual_similarity.py').is_file():raise ValueError('Khong tim thay ma du an. Giai nen goi vao thu muc warehouse_inventory.')
  if a.self_test:
   import unittest
   suite=unittest.defaultTestLoader.discover(str(HERE/'tests'),pattern='test_*.py')
   result=unittest.TextTestRunner(verbosity=2).run(suite)
   if not result.wasSuccessful():raise SystemExit(1)
  elif a.prepare:prepare(root)
  elif a.validate:
   _,_,coverage=validate_dataset(a.validate);print('DU NHAN VA PHAM VI TOI THIEU. Chua chay mo hinh.');print(json.dumps(coverage,ensure_ascii=False,indent=2))
  else:
   result=evaluate(root,a.evaluate)
   if result['status']!='measured_not_general_certification':raise SystemExit(2)
 except (Exception,KeyboardInterrupt) as e:
  print('CHUA HOAN TAT:',str(e) if isinstance(e,ValueError) else type(e).__name__);raise SystemExit(1)
if __name__=='__main__':main()
