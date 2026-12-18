"""Measure a newly collected real-camera dataset with the already installed pipeline."""
from __future__ import annotations
import argparse,hashlib,importlib.util,json,re,shutil,sys,webbrowser
from datetime import datetime,timezone
from pathlib import Path,PurePosixPath
from uuid import uuid4

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
MANIFEST=HERE/'real_camera_manifest_20261117.json'
VISION={'backend/app/vision/box_analysis.py', 'backend/app/comparison/duplicate_check.py', 'backend/app/vision/package_surface.py', 'backend/app/inventory/box_inventory_service.py', 'backend/app/vision/proposal_review_candidate.py', 'backend/app/vision/proposal_review_policy.py', 'backend/app/comparison/duplicate_repository.py', 'backend/app/comparison/occlusion_evidence.py', 'backend/app/comparison/visual_similarity.py'}
UI={'frontend/src/main.jsx','frontend/src/features/dashboard/WarehouseDashboard.jsx','frontend/src/styles/application.css'}

def raw_hash(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def source_hash(path):return hashlib.sha256(Path(path).read_bytes().replace(b'\r\n',b'\n')).hexdigest()

def safe_file(root,relative):
    if not isinstance(relative,str) or not relative or '\\' in relative or ':' in relative:
        raise ValueError('Duong dan kiem tra khong hop le.')
    parts=PurePosixPath(relative).parts
    if PurePosixPath(relative).is_absolute() or any(p in ('','.','..') for p in relative.split('/')):
        raise ValueError('Duong dan kiem tra khong hop le.')
    root=Path(root).resolve();target=root.joinpath(*parts)
    if not target.resolve().is_relative_to(root):raise ValueError('Khong doc ngoai thu muc du an.')
    if any(node.is_symlink() for node in (target,*target.parents) if node!=root and root in node.parents):
        raise ValueError('Khong doc file thong qua lien ket.')
    return target

def read_json(path,limit=2*1024**2):
    path=Path(path)
    if path.stat().st_size>limit:raise ValueError('File kiem tra qua lon.')
    return json.loads(path.read_text(encoding='utf-8-sig'))

def manifest():
    value=read_json(MANIFEST)
    candidate=read_json(HERE.parent/'candidate_sources.json')
    value['harness']['run.py']=candidate['vision_runner_sha256']
    for name in candidate['backend'].keys() & VISION:
        value['vision_sources'][name]=candidate['backend'][name]
    for name, digest in candidate['ui'].items():
        target = 'ui_sources' if name in UI else 'ui_guard_sources'
        value[target][name] = digest
    # A previous native-browser receipt cannot certify the changed workspace.
    value['ui_manifest_sha256']=hashlib.sha256(json.dumps(
        {**value['ui_guard_sources'], **value['ui_sources']}, sort_keys=True
    ).encode()).hexdigest()
    if value.get('format')!='warehouse-real-camera-check-v1' or set(value.get('vision_sources',{}))!=VISION or set(value.get('ui_sources',{}))!=UI:
        raise ValueError('Manifest kiem tra khong hop le.')
    guards=value.get('ui_guard_sources',{})
    if not isinstance(guards,dict) or not guards or any(not (re.fullmatch(r'frontend/src/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_.-]+\.(jsx?|css)',p) or p in ('frontend/package.json','frontend/package-lock.json','frontend/index.html','frontend/vite.config.js')) for p in guards):raise ValueError('Pham vi nguon UI khong hop le.')
    expected=[*value['vision_sources'].values(),*value['ui_sources'].values(),*guards.values(),*value['harness'].values(),*value['excluded_image_sha256']]
    if not all(isinstance(h,str) and re.fullmatch('[a-f0-9]{64}',h) for h in expected):raise ValueError('Ma doi chieu khong hop le.')
    return value

def vision_guard(root,expected):
    result={}
    for relative,wanted in expected.items():
        path=safe_file(root,relative)
        if not path.is_file() or source_hash(path)!=wanted:
            raise ValueError('Nguon dang dung chua khop ban nhan dang da ghi trong manifest: '+relative+'. Giu nguyen ma; khong tu sua hash.')
        result[relative]=wanted
    return result

def load_harness(expected):
    for name,wanted in expected.items():
        path=safe_file(HERE,name)
        if not path.is_file() or source_hash(path)!=wanted:
            raise ValueError('Cong cu nghiem thu cu khong khop: '+name+'. Chua sua he thong; gui lai thong bao de doi chieu.')
    spec=importlib.util.spec_from_file_location('real_camera_original_acceptance',HERE/'run.py')
    module=importlib.util.module_from_spec(spec)
    old_bytecode=sys.dont_write_bytecode;sys.dont_write_bytecode=True
    try:spec.loader.exec_module(module)
    finally:sys.dont_write_bytecode=old_bytecode
    return module

def inspect_ui(root,configuration):
    root=Path(root).resolve();expected={**configuration['ui_guard_sources'],**configuration['ui_sources']}
    actual={p:source_hash(safe_file(root,p)) if safe_file(root,p).is_file() else None for p in expected}
    if actual!=expected:
        return {'status':'not_confirmed','source_matches_spacing_update':False,'native_browser_verified':False,'message':'Nguon giao dien chua khop ban local tong hop da chot.'}
    folder=root.parent/(root.name+'_backups')/'consolidated_validation'
    if folder.is_dir() and not folder.is_symlink():
        candidates=sorted((p for p in folder.iterdir() if p.is_dir() and not p.is_symlink()),key=lambda p:p.name,reverse=True)[:100]
        for parent in candidates:
            try:
                receipt=read_json(safe_file(parent,'check_receipt.json'))
                if receipt.get('format')!='warehouse-consolidated-check-v1' or receipt.get('status')!='passed' or receipt.get('project')!=str(root):continue
                if receipt.get('ui_snapshot_sha256')!=configuration['ui_manifest_sha256'] or not receipt.get('native_browser_passed'):continue
                browser_path=safe_file(parent,'browser.json')
                if raw_hash(browser_path)!=receipt.get('browser_sha256'):continue
                browser=read_json(browser_path)
                if browser.get('status')!='passed' or not browser.get('results') or not all(v.get('passed') is True for v in browser['results']):continue
                dist=receipt.get('candidate_dist',{})
                if not dist or any(raw_hash(safe_file(root,'frontend/dist/'+p))!=h for p,h in dist.items()):continue
                return {'status':'source_and_build_verified','source_matches_spacing_update':True,'native_browser_verified':True,'browser_check_count':len(browser['results']),'message':'Nguon va build khop kiem thu trinh duyet cua ban local tong hop.'}
            except (OSError,ValueError,TypeError,KeyError,AttributeError):continue
    return {'status':'source_matches_without_receipt','source_matches_spacing_update':True,'native_browser_verified':False,'message':'Nguon giao dien khop ban tong hop; chua co bien ban trinh duyet native/build tuong ung.'}

def validate_real(path,validate,configuration,require_protocol=True):
    # Ground truth is used by the scorer, never supplied to analyze_frame.
    dataset,raws,coverage=validate(path,require_protocol=require_protocol)
    if dataset.get('data_origin')!='real_camera' or dataset.get('real_camera_confirmed') is not True:
        raise ValueError('Bai nay chi do ANH CAMERA THAT MOI. Khong dung dataset mo phong hoac doi ten bo anh cu.')
    setup=dataset.get('capture_setup')
    if not isinstance(setup,str) or not 3<=len(setup.strip())<=300:
        raise ValueError('Can mo ta ngan nguon camera va dieu kien chup; khong nhap URL, tai khoan hay mat khau.')
    known=set(configuration['excluded_image_sha256'])
    if any(hashlib.sha256(raw).hexdigest() in known for raw in raws.values()):
        raise ValueError('Phat hien anh mo phong 13/11 da dung chinh loi. Khong dung lam anh camera that/holdout moi.')
    coverage['camera_origin']='collector-declared; known synthetic image bytes rejected; not automatic proof of capture origin'
    return dataset,raws,coverage

def real_label_html(html):
    marker='<section><label><input id="independent"'
    extra='<section><h2>Nguồn ảnh kiểm định</h2><label><input id="realCamera" type="checkbox"> Đây là ảnh chụp từ camera thật, của vật thật mới; không phải ảnh tạo bằng AI hoặc bộ đã dùng chỉnh lỗi.</label><label>Mô tả camera và điều kiện chụp (3–300 ký tự, không nhập URL/mật khẩu)<br><input id="captureSetup" type="text" maxlength="300" placeholder="Ví dụ: điện thoại camera IP, 1080p, ánh sáng trong phòng"></label><p class="muted">A và B là hai vật thật khác nhau, cùng bao bì và cùng ID loại hàng. Nhập A rồi vẽ vùng A; đổi sang B rồi vẽ vùng B. Không nhập “A B” vào một vùng. Nhãn tay là đáp án để chấm điểm, không đưa vào đầu vào nhận dạng tự động.</p></section>\n'
    if html.count(marker)!=1:raise ValueError('Mau gan nhan khong khop.')
    html=html.replace(marker,extra+marker)
    old="return {format:'warehouse-cv-holdout-v1',created_at:"
    new="return {data_origin:'real_camera',real_camera_confirmed:byId('realCamera').checked,capture_setup:byId('captureSetup').value.trim(),format:'warehouse-cv-holdout-v1',created_at:"
    if html.count(old)!=1:raise ValueError('Mau xuat nhan khong khop.')
    html=html.replace(old,new).replace("a.download='dataset.json'","a.download='dataset_real.json'")
    html=html.replace("images=next;selected=-1;byId('independent').checked=false;", "images=next;selected=-1;byId('realCamera').checked=false;byId('captureSetup').value='';byId('independent').checked=false;")
    html=html.replace("images=d.images;selected=-1;dirty=false;", "images=d.images;selected=-1;dirty=false;byId('realCamera').checked=d.data_origin==='real_camera'&&d.real_camera_confirmed===true;byId('captureSetup').value=typeof d.capture_setup==='string'?d.capture_setup.slice(0,300):'';")
    html=html.replace('Lưu dataset.json','Lưu dataset_real.json').replace('Đã gửi dataset.json','Đã gửi dataset_real.json')
    return html

def annotate_report(report,dataset):
    report.update(data_origin='real_camera_collector_declared',acceptance_scope='finite_new_real_camera_dataset',
                  capture_setup=dataset['capture_setup'],real_camera_measurement_complete=report.get('status')=='measured_not_general_certification',
                  general_cv_acceptance=False,known_synthetic_images_rejected=True)
    note='Nguồn camera thật và vật mới do người thu thập xác nhận; kiểm trùng byte không chứng minh mọi ảnh chưa dùng chỉnh ngưỡng. Kết quả chỉ áp dụng bộ ảnh đã đo.'
    if note not in report.setdefault('limits',[]):report['limits'].insert(0,note)
    return report

def ensure_dataset_unchanged(report,validated):
    if not validated:return report
    try:unchanged=report.get('dataset_sha256')==validated['sha256'] and raw_hash(validated['path'])==validated['sha256']
    except OSError:unchanged=False
    if not unchanged:
        report.update(status='incomplete',error='Dataset changed or became unavailable during measurement; results cannot close acceptance.')
    return report

def prepare(root,configuration,harness,open_page=False,without_markers=False):
    ui=inspect_ui(root,configuration)
    folder=root/'docs'/('real_camera_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid4().hex[:8]);folder.mkdir(parents=True,exist_ok=False)
    html=real_label_html((HERE/'label.html').read_text(encoding='utf-8'))
    if without_markers:html=load_markerless().label_html(html)
    page=folder/'label_real.html';page.write_text(html,encoding='utf-8')
    report={'format':'warehouse-local-readiness-v1','checked_at':datetime.now(timezone.utc).isoformat(),
            'vision_sources':configuration['vision_sources'],'vision_source_status':'matches_recorded_vision_sources',
            'ui':ui,'camera_accuracy':'not_measured_yet','inventory_modified':False,'thresholds_changed':False,
            'next_action':'collect_new_real_camera_images' if ui['native_browser_verified'] else 'confirm_spacing_ui_then_collect_new_real_camera_images'}
    report['evaluation_mode']='markerless_appearance' if without_markers else 'full_marker_protocol'
    status=folder/'readiness.json';status.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    shutil.copyfile(HERE/'REAL_CAMERA_STEPS_20261117.md',folder/'HUONG_DAN.md')
    print('NHAN DANG: khop nguon da ghi trong manifest; khong doi mo hinh/nguong.',flush=True)
    print('GIAO DIEN:',ui['message'],flush=True)
    print('TRANG GAN NHAN:',page,flush=True);print('GUI LAI:',status,flush=True)
    print('Giu backend/frontend dang chay. Anh camera that va ket qua do AI van chua co.',flush=True)
    if open_page:
        try:webbrowser.open(page.as_uri())
        except Exception:print('Mo thu cong file label_real.html vua in.',flush=True)
    return folder

def load_markerless():
    spec=importlib.util.spec_from_file_location('markerless_20261117',HERE/'markerless_20261117.py')
    module=importlib.util.module_from_spec(spec)
    old_bytecode=sys.dont_write_bytecode;sys.dont_write_bytecode=True
    try:spec.loader.exec_module(module)
    finally:sys.dont_write_bytecode=old_bytecode
    return module

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--project',type=Path,default=ROOT)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--status',action='store_true');group.add_argument('--prepare',action='store_true')
    group.add_argument('--validate',type=Path);group.add_argument('--evaluate',type=Path)
    parser.add_argument('--open',action='store_true')
    parser.add_argument('--without-markers',action='store_true',help='14 real images without markers: geometry and appearance only.')
    parser.add_argument('--current-set',action='store_true',help='Measure the supplied markerless set with partial protocol coverage explicitly reported.')
    args=parser.parse_args();root=args.project.resolve()
    try:
        if args.current_set and not args.without_markers:raise ValueError('--current-set chi dung voi --without-markers; khong doi bai kiem tra doc ma.')
        conf=manifest();vision_guard(root,conf['vision_sources']);h=load_harness(conf['harness'])
        if args.status:
            print(json.dumps({'vision_source_status':'matches_recorded_vision_sources','ui':inspect_ui(root,conf),'inventory_modified':False},ensure_ascii=False,indent=2));return
        if args.prepare:prepare(root,conf,h,args.open,args.without_markers);return
        ml=load_markerless() if args.without_markers else None
        original_validate=h.validate_dataset;validated={}
        if ml:
            original_validate=lambda path,require_protocol=True:ml.validate(path,h,require_protocol)
            h.detection_score=lambda image,analysis:ml.score(image,analysis,h)
        def checked_dataset(path,require_protocol=True):
            fingerprint=raw_hash(path)
            value=validate_real(path,original_validate,conf,False if args.current_set else require_protocol)
            if raw_hash(path)!=fingerprint:raise ValueError('Dataset da thay doi trong luc kiem tra nhan; can chay lai.')
            if args.current_set:
                queries=h.make_queries(value[0]['images'])
                if not queries or not any(q['truth']=='new' for q in queries) or not any(q['truth']=='repeat' for q in queries):
                    raise ValueError('Bo hien co van can co luot vat moi va chup lai de do doi chieu.')
                value[2]['protocol_coverage_status']='partial' if value[2]['missing_coverage'] else 'complete'
                value[2]['current_set_requested']=True
            validated.update(dataset=value[0],sha256=fingerprint,path=Path(path))
            return value
        h.validate_dataset=checked_dataset
        if args.validate:
            _,_,coverage=h.validate_dataset(args.validate)
            print(('DU NHAN DE DO BO HIEN CO; khong phai nghiem thu day du.' if args.current_set else 'DU NHAN VA PHAM VI TOI THIEU.')+' Chua chay AI/GPU.')
            print(json.dumps(coverage,ensure_ascii=False,indent=2));return
        # Model execution remains the unchanged 13/11 evaluator, with the exact sources recorded in the current manifest.
        h.source_guard=lambda project:vision_guard(project,conf['vision_sources'])
        write=h.write_report
        def save_report(folder,report):
            ensure_dataset_unchanged(report,validated)
            annotate_report(report,validated.get('dataset',{'capture_setup':'Not validated'}))
            if ml:ml.annotate(report)
            if args.current_set:
                report.update(acceptance_scope='finite_current_markerless_dataset',full_protocol_acceptance=False)
                note='Chỉ đo bộ ảnh hiện có theo yêu cầu; phần thiếu phạm vi nằm ở coverage.missing_coverage. Không tính thêm vật hoặc ảnh không có trong dữ liệu.'
                if note not in report['limits']:report['limits'].insert(0,note)
            result=write(folder,report)
            if ml:
                page=folder/'report.html'
                page.write_text(page.read_text(encoding='utf-8').replace('>None</td>','>Chưa kiểm tra (không có mã)</td>'),encoding='utf-8')
            return result
        h.write_report=save_report
        print('CHI DO ANH CAMERA THAT MOI; khong ghi kiem ke, khong doi nguong.',flush=True)
        result=h.evaluate(root,args.evaluate)
        if result['status']!='measured_not_general_certification':raise SystemExit(2)
    except (Exception,KeyboardInterrupt) as error:
        print('CHUA HOAN TAT:',str(error) if isinstance(error,ValueError) else type(error).__name__);raise SystemExit(1)

if __name__=='__main__':main()
