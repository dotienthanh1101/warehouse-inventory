"""Export unchanged detector proposals and matched image overlays; never writes inventory."""
from __future__ import annotations
import argparse,contextlib,copy,html,importlib,json,math,sys,time,zipfile
from datetime import datetime,timezone
from pathlib import Path
from uuid import uuid4
_bytecode=sys.dont_write_bytecode;sys.dont_write_bytecode=True
try:import run_real as r
finally:sys.dont_write_bytecode=_bytecode

COUNT_KEYS=('expected_boxes','predicted_boxes','matched_boxes_iou_0_5','missed_boxes','extra_boxes','count_absolute_error')

def plain(value):
    if value is None or isinstance(value,(str,bool)):return value
    if isinstance(value,(int,float)):
        if not math.isfinite(value):raise ValueError('So lieu chan doan khong huu han.')
        return value
    if isinstance(value,dict):
        if not all(isinstance(k,str) for k in value):raise ValueError('Khoa so lieu khong hop le.')
        return {k:plain(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [plain(v) for v in value]
    if hasattr(value,'tolist'):return plain(value.tolist())
    if hasattr(value,'item'):return plain(value.item())
    raise ValueError('Kieu so lieu chan doan khong duoc ho tro.')

@contextlib.contextmanager
def capture_stages(detector,trace):
    propose=detector._propose;refine=detector.refine_proposals
    nms=getattr(detector,'nms',None)
    def proposed(*args,**kwargs):
        result=propose(*args,**kwargs)
        trace['model_after_nms']=plain(copy.deepcopy(result))
        return result
    def refined(frame,proposals,markers,diagnostics=None):
        trace['refine_input']=plain(copy.deepcopy(proposals))
        result=refine(frame,proposals,markers,diagnostics)
        trace['refine_output']=plain(copy.deepcopy(result))
        return result
    def traced_nms(boxes,scores,threshold):
        before={'bounds':plain(boxes),'scores':plain(scores),'iou_threshold':plain(threshold)}
        result=nms(boxes,scores,threshold)
        before['kept_indices']=plain(result);trace.setdefault('nms_calls',[]).append(before)
        return result
    detector._propose=proposed;detector.refine_proposals=refined
    if nms is not None:detector.nms=traced_nms
    try:yield
    finally:
        detector._propose=propose;detector.refine_proposals=refine
        if nms is not None:detector.nms=nms

def validate_baseline(path,fingerprint,sources,dataset,harness):
    baseline=r.read_json(path)
    if baseline.get('format')!='warehouse-cv-acceptance-result-v1' or baseline.get('status')!='measured_not_general_certification':raise ValueError('Ket qua moc truoc chua do xong.')
    if baseline.get('dataset_sha256')!=fingerprint or baseline.get('source_sha256')!=sources:raise ValueError('Ket qua moc truoc khong khop bo anh/nguon dang do.')
    rows=baseline.get('detections')
    if not isinstance(rows,list) or len(rows)!=len(dataset['images']):raise ValueError('Moc truoc thieu ket qua tung anh.')
    indexed={v.get('image_id'):v for v in rows}
    if len(indexed)!=len(rows) or set(indexed)!={im['image_id'] for im in dataset['images']}:raise ValueError('Danh sach anh moc truoc khong khop.')
    for im in dataset['images']:
        row=indexed[im['image_id']]
        if row.get('expected_boxes')!=len(im['boxes']) or any(type(row.get(k)) is not int or row[k]<0 for k in COUNT_KEYS):raise ValueError('So lieu moc truoc khong hop le.')
    summary=baseline.get('summary',{}).get('detection',{})
    if any(summary.get(k)!=sum(row[k] for row in rows) for k in COUNT_KEYS):raise ValueError('Tong moc truoc khong khop tung anh.')
    return indexed

def match_row(image,analysis,trace,harness,markerless,elapsed):
    width,height=image['width'],image['height'];pred=analysis.get('boxes')
    if not isinstance(pred,list):raise ValueError('Bo phat hien chua tra danh sach vung.')
    analysis=plain(analysis);trace=plain(trace);pred=analysis['boxes']
    for box in pred:
        harness.rectangle(box.get('bounds'),width,height)
        if type(box.get('score')) not in (int,float) or not 0<=box['score']<=1:raise ValueError('Diem vung khong hop le.')
    for key in ('model_after_nms','refine_input','refine_output'):
        for pair in trace.get(key,[]):
            if not isinstance(pair,list) or len(pair)!=2:raise ValueError('De xuat mo hinh khong hop le.')
            harness.rectangle(pair[0],width,height)
            if type(pair[1]) not in (int,float) or not 0<=pair[1]<=1:raise ValueError('Diem de xuat khong hop le.')
    pairs=harness.maximum_matches(image['boxes'],pred)
    score=markerless.score(image,analysis,harness)
    # Do not print zero as marker/type accuracy on a marker-free set.
    for key in markerless.MARKER_KEYS:score[key]=None
    return {'image_id':image['image_id'],'file_name':image['file_name'],'width':width,'height':height,'condition':image.get('condition','normal'),'ground_truth':plain(image['boxes']),'trace':trace,'analysis':analysis,'matches':[{'truth_index':i,'prediction_index':j,'iou':harness.iou(image['boxes'][i]['bounds'],pred[j]['bounds'])} for i,j in pairs],
            'missed_truth_indices':[i for i in range(len(image['boxes'])) if i not in {a for a,b in pairs}],
            'extra_prediction_indices':[i for i in range(len(pred)) if i not in {b for a,b in pairs}],
            'score':score,'elapsed_ms':round(elapsed,2)}

def compare_baseline(rows,baseline):
    differences=[]
    for row in rows:
        old=baseline[row['image_id']]
        changes={k:{'before':old[k],'now':row['score'][k]} for k in COUNT_KEYS if old[k]!=row['score'][k]}
        if changes:differences.append({'image_id':row['image_id'],'changes':changes})
    return {'status':'reproduced_counts' if not differences and len(rows)==len(baseline) else 'counts_differ','compared_images':len(rows),'expected_images':len(baseline),'differences':differences,'note':'Only counts can be compared: previous report did not store prediction coordinates.'}

def overlay(row):
    esc=lambda v:html.escape(str(v),quote=True)
    w,h=row['width'],row['height'];scale=max(w,h)/800
    def rect(bounds,label,group,color,dashed=False):
        x,y,x2,y2=bounds;label_y=max(y,23*scale);dash=f' stroke-dasharray="{8*scale:g} {5*scale:g}"' if dashed else ''
        return f'<g class="layer-{group}"><rect x="{x:g}" y="{y:g}" width="{x2-x:g}" height="{y2-y:g}" fill="none" stroke="{color}" stroke-width="{2.2*scale:g}"{dash}/><text x="{x+3*scale:g}" y="{label_y-5*scale:g}" font-size="{15*scale:g}" font-family="system-ui" fill="{color}" stroke="white" stroke-width="{2.5*scale:g}" paint-order="stroke">{esc(label)}</text></g>'
    value=f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{esc(row["image_id"])}: khung mo hinh, khung cuoi va dap an"><image href="{esc(row["image_path"])}" width="{w}" height="{h}"/>'
    raw=row['trace'].get('model_after_nms',[])
    if row['trace'].get('nms_calls'):
        call=row['trace']['nms_calls'][0];raw=list(zip(call['bounds'],call['scores']))
    for i,(box,score) in enumerate(raw):value+=rect(box,f'P{i+1} {score:.3f}','raw','#d97600',True)
    for i,box in enumerate(row['ground_truth']):value+=rect(box['bounds'],f'GT {box["physical_id"]}'+(' · bỏ sót' if i in row['missed_truth_indices'] else ''),'gt','#087c3d',True)
    for i,box in enumerate(row['analysis']['boxes']):value+=rect(box['bounds'],f'D{i+1} {box["score"]:.3f}'+(' · thừa' if i in row['extra_prediction_indices'] else ''),'final','#d22236' if i in row['extra_prediction_indices'] else '#145ec4')
    return value+'</svg>'

def write_outputs(folder,report):
    (folder/'diagnostics.json').write_text(json.dumps(plain(report),ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    esc=lambda v:html.escape(str(v),quote=True)
    parts=['''<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Chẩn đoán vùng vật</title><style>*{box-sizing:border-box}body{margin:0;background:#f4f7fb;color:#17364f;font:15px/1.5 system-ui}main{max-width:1300px;margin:auto;padding:20px}h1{font-size:26px;margin:0 0 8px}h2{font-size:18px;margin:0}section{background:white;border:1px solid #d7e2ed;border-radius:10px;padding:16px;margin:16px 0}.layers{display:flex;gap:16px;flex-wrap:wrap}.columns{display:grid;grid-template-columns:minmax(0,1fr) minmax(240px,0.6fr);gap:16px}svg{width:100%;height:auto;max-height:760px;display:block;background:#edf1f5}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px}.muted{color:#587089}.bad{color:#b51e32}body.hide-gt .layer-gt,body.hide-raw .layer-raw,body.hide-final .layer-final{display:none}a{color:#145ec4}label{display:inline-flex;gap:6px;align-items:center}input{width:17px;height:17px}details{margin-top:12px}p{margin:8px 0;overflow-wrap:anywhere}@media(max-width:720px){main{padding:12px}.columns{grid-template-columns:1fr}}</style><main><h1>Chẩn đoán vùng vật · mô hình hiện tại</h1><p>Không sửa thuật toán/ngưỡng, không ghi kiểm kê. Điểm tin cậy không phải phần trăm chính xác. Vùng gán tay chỉ dùng chấm điểm, không đưa vào hàm phát hiện.</p>''']
    compare=report.get('baseline_comparison',{}).get('status','chưa đủ dữ liệu')
    compare={'reproduced_counts':'Khớp số lượng từng ảnh ở lần đo trước','counts_differ':'Có khác biệt số lượng; cần đọc chi tiết JSON'}.get(compare,compare)
    parts.append('<p><b>Trạng thái:</b> '+esc(report['status'])+'</p><p>So với lần đo trước: '+esc(compare)+'</p>')
    totals={k:sum(row['score'][k] for row in report['images']) for k in COUNT_KEYS}
    parts.append('<p>Đã xử lý '+str(len(report['images']))+'/'+str(report['coverage']['images'])+' ảnh · Vùng đúng: '+str(totals['matched_boxes_iou_0_5'])+' · Thừa: '+str(totals['extra_boxes'])+' · Bỏ sót: '+str(totals['missed_boxes'])+'</p>')
    parts.append('<section><div class="layers"><label><input type="checkbox" data-layer="raw" checked> Cam nét đứt: mô hình trước NMS (nếu có dữ liệu)</label><label><input type="checkbox" data-layer="final" checked> Xanh/đỏ: khung cuối (đỏ là vùng thừa theo IoU)</label><label><input type="checkbox" data-layer="gt" checked> Xanh lá nét đứt: đáp án</label></div><p class="muted">Có thể tắt từng lớp để nhìn rõ. Không gộp vùng theo mã A/C/D. Giữ nguyên ảnh gốc, chưa áp dụng sửa lỗi. Nếu không có trace NMS, lớp cam dùng đầu ra ngay trước bước lọc bề mặt.</p></section>')
    for row in report['images']:
        score=row['score'];parts.append('<section id="'+esc(row['image_id'])+'"><h2>'+esc(row['image_id'])+' · '+esc(row['condition'])+'</h2><p>'+esc(row['file_name'])+'</p><p>Đáp án: '+str(score['expected_boxes'])+' · Dự đoán: '+str(score['predicted_boxes'])+' · Khớp: '+str(score['matched_boxes_iou_0_5'])+' · Thừa: '+str(score['extra_boxes'])+' · Bỏ sót: '+str(score['missed_boxes'])+'</p><div class="columns"><div>'+overlay(row)+'</div><div><h2>Khung cuối</h2>')
        for i,box in enumerate(row['analysis']['boxes']):parts.append('<p'+(' class="bad"' if i in row['extra_prediction_indices'] else '')+'><b>D'+str(i+1)+'</b> · điểm '+f'{box["score"]:.3f}'+' · '+esc(box['bounds'])+'</p>')
        if not row['analysis']['boxes']:parts.append('<p>Không đề xuất vùng nào.</p>')
        parts.append('<details><summary>Chi tiết khung trước/sau lọc và chẩn đoán</summary><pre>'+esc(json.dumps({'trace':row['trace'],'diagnostics':row['analysis'].get('detection_diagnostics',[]),'matches':row['matches'],'missed_truth_indices':row['missed_truth_indices'],'extra_prediction_indices':row['extra_prediction_indices']},ensure_ascii=False,indent=2))+'</pre></details></div></div></section>')
    for error in report.get('errors',[]):parts.append('<p class="bad">Chưa hoàn tất: '+esc(error)+'</p>')
    parts.append('''<p class="muted">Bộ ảnh này được dùng chẩn đoán sửa lỗi. Không coi phép đo lại cùng bộ là kiểm định độc lập hoặc nghiệm thu toàn hệ thống. Không có phép đọc marker/đúng loại.</p></main><script>document.querySelectorAll('input[data-layer]').forEach(input=>{input.addEventListener('change',()=>document.body.classList.toggle('hide-'+input.dataset.layer,!input.checked));});</script></html>''')
    (folder/'report.html').write_text(''.join(parts),encoding='utf-8')

def archive_outputs(folder):
    output=folder.with_suffix('.zip')
    with zipfile.ZipFile(output,'x',zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.rglob('*')):
            if path.is_file():archive.write(path,path.relative_to(folder))
    return output

def validated_input(root,dataset_path,baseline_path, historical_check=False):
    conf=r.manifest();sources=r.vision_guard(root,conf['vision_sources']);h=r.load_harness(conf['harness']);m=r.load_markerless()
    fingerprint=r.raw_hash(dataset_path)
    data,raws,coverage=r.validate_real(dataset_path,lambda p,require_protocol=True:m.validate(p,h,require_protocol),conf,False)
    if r.raw_hash(dataset_path)!=fingerprint:raise ValueError('Dataset thay doi trong luc kiem tra.')
    if historical_check:
        # Historical report is immutable evidence, not a measurement of the current source.
        # Current source and dataset have already been independently validated above.
        if r.raw_hash(baseline_path)!='8ff6092f03087da1c9f226b8f4b89913b8355dfaa6270ab5ba6b2f16a9a1772d':
            raise ValueError('Moc lich su khong khop bao cao goc.')
        historical_sources=r.read_json(baseline_path)['source_sha256']
        baseline=validate_baseline(baseline_path,fingerprint,historical_sources,data,h)
    else:
        baseline=validate_baseline(baseline_path,fingerprint,sources,data,h)
    return conf,sources,h,m,fingerprint,data,raws,coverage,baseline

def run(root,dataset_path,baseline_path):
    conf,sources,h,m,fingerprint,data,raws,coverage,baseline=validated_input(root,dataset_path,baseline_path)
    h.ensure_backend_stopped()
    folder=root/'docs'/('camera_detector_diagnostic_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid4().hex[:8]);folder.mkdir(parents=True,exist_ok=False)
    (folder/'images').mkdir()
    report={'format':'warehouse-detector-diagnostic-v1','created_at':datetime.now(timezone.utc).isoformat(),'status':'running','dataset_sha256':fingerprint,'baseline_sha256':r.raw_hash(baseline_path),'source_sha256':sources,'coverage':coverage,'images':[],'errors':[],'inventory_modified':False,'thresholds_changed':False,'runtime_source_modified':False,'network_used':False,'comparison_models_run':False,'timing_includes_trace_copy_overhead':True,'acceptance_scope':'diagnosis_on_existing_markerless_dataset','general_cv_acceptance':False}
    old_bytecode=sys.dont_write_bytecode;sys.dont_write_bytecode=True;detector=None
    try:
        sys.path.insert(0,str(root))
        import cv2,numpy as np,torch
        report['environment']={'python':sys.version.split()[0],'opencv':cv2.__version__,'torch':torch.__version__,'cuda_available':torch.cuda.is_available(),'gpu':torch.cuda.get_device_name(0) if torch.cuda.is_available() else None}
        if not torch.cuda.is_available():raise ValueError('Chua co CUDA; dung lai de kiem tra GPU, khong tu chuyen sang bai do CPU.')
        torch.cuda.reset_peak_memory_stats()
        with h.offline_models():
            detector=importlib.import_module('backend.app.vision.box_analysis')
            if Path(detector.__file__).resolve()!=r.safe_file(root,'backend/app/vision/box_analysis.py').resolve():raise ValueError('Module nhan dang duoc nap tu ngoai du an.')
            report['model_id']=detector.MODEL_ID
            for i,im in enumerate(data['images'],1):
                print(f'DO KHUNG {i}/{len(data["images"])}: {im["image_id"]}',flush=True)
                frame=cv2.imdecode(np.frombuffer(raws[im['image_id']],dtype=np.uint8),cv2.IMREAD_COLOR)
                if frame is None or frame.shape[:2]!=(im['height'],im['width']):raise ValueError('Kich thuoc anh giai ma khong khop nhan.')
                trace={};start=time.perf_counter()
                with capture_stages(detector,trace):analysis=detector.analyze_frame(frame)
                row=match_row(im,analysis,trace,h,m,(time.perf_counter()-start)*1000)
                image_path='images/'+im['image_id']+('.jpg' if raws[im['image_id']].startswith(b'\xff\xd8') else '.png')
                (folder/image_path).write_bytes(raws[im['image_id']]);row['image_path']=image_path;row['image_sha256']=im['sha256'];report['images'].append(row)
                if analysis.get('detection_error'):report['errors'].append(im['image_id']+': detector reported an error; see analysis diagnostics')
                write_outputs(folder,report)
            report['status']='incomplete' if report['errors'] else 'measured_diagnostic_only'
            report['baseline_comparison']=compare_baseline(report['images'],baseline)
            report['summary']={k:sum(row['score'][k] for row in report['images']) for k in COUNT_KEYS}
            report['peak_vram_allocated_mib']=round(torch.cuda.max_memory_allocated()/1024**2,2)
            report['gpu_device_used']=str(next(detector._model.parameters()).device) if getattr(detector,'_model',None) is not None else 'unknown'
    except (Exception,KeyboardInterrupt) as error:
        report['status']='incomplete';report['errors'].append(type(error).__name__+(': '+str(error) if isinstance(error,ValueError) else ''))
    finally:
        sys.dont_write_bytecode=old_bytecode
        try:
            if r.raw_hash(dataset_path)!=fingerprint or r.raw_hash(baseline_path)!=report['baseline_sha256'] or r.vision_guard(root,conf['vision_sources'])!=sources:
                raise ValueError('Nguon hoac dataset thay doi trong luc do.')
        except Exception as error:
            report['status']='incomplete';report['errors'].append('Input/source consistency check failed: '+type(error).__name__)
        write_outputs(folder,report)
    output=archive_outputs(folder)
    print('TRANG XEM KHUNG:',folder/'report.html',flush=True);print('TRANG THAI:',report['status'],flush=True);print('GUI LAI:',output,flush=True)
    return report

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--project',type=Path,default=r.ROOT)
    parser.add_argument('--dataset',type=Path);parser.add_argument('--baseline',type=Path);parser.add_argument('--check',action='store_true');parser.add_argument('--historical-check',action='store_true')
    args=parser.parse_args();root=args.project.resolve();dataset=args.dataset or root/'tests/vision/datasets/real_camera_20261117.json';baseline=args.baseline or root/'tests/vision/baselines/detector_real_20261117.json'
    try:
        if args.historical_check and not args.check:raise ValueError('--historical-check chi dung voi --check.')
        if args.check:
            result=validated_input(root,dataset,baseline,args.historical_check)
            if args.historical_check:print('MOC LICH SU: bao cao goc va du lieu hop le; khong gan ket qua cu cho ma nguon hien tai.')
            print('DU DU LIEU DE CHAN DOAN; chua chay AI/GPU.');print(json.dumps({'images':len(result[5]['images']),'physical_objects':result[7]['physical_objects'],'runtime_source_modified':False},ensure_ascii=False));return
        result=run(root,dataset,baseline)
        if result['status']!='measured_diagnostic_only':raise SystemExit(2)
    except (Exception,KeyboardInterrupt) as error:
        print('CHUA HOAN TAT:',str(error) if isinstance(error,ValueError) else type(error).__name__,flush=True);raise SystemExit(1)
if __name__=='__main__':main()
