"""Marker-free real-photo benchmark: geometry and appearance, never marker/type accuracy."""
from __future__ import annotations
import base64,collections,hashlib,io,json,re
from pathlib import Path

FORMAT='warehouse-cv-markerless-v1'
MODE='markerless_appearance'
MARKER_KEYS=('matched_with_correct_type','expected_markers','read_markers','correct_marker_occurrences','missing_marker_occurrences','extra_marker_occurrences')

def validate(path,harness,require_protocol=True):
    from PIL import Image
    path=Path(path)
    if path.stat().st_size>harness.MAX_DATASET:raise ValueError('Dataset vuot 160 MiB.')
    data=json.loads(path.read_text(encoding='utf-8-sig'))
    if data.get('format')!=FORMAT or data.get('evaluation_mode')!=MODE:raise ValueError('Can dataset KHONG MARKER duoc tao bang --without-markers.')
    if data.get('independent_confirmed') is not True:raise ValueError('Chua xac nhan anh/vat moi, khong dung de chinh nguong.')
    images=data.get('images')
    if not isinstance(images,list) or not 1<=len(images)<=24:raise ValueError('Can 1-24 anh da gan nhan.')
    ids=set();hashes=set();views=collections.defaultdict(set);conditions=set();coverage=set();raws={};box_count=0
    for im in images:
        iid=im.get('image_id');name=im.get('file_name')
        if not isinstance(iid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,60}',iid) or iid in ids:raise ValueError('Ma anh bi trung hoac khong hop le.')
        ids.add(iid)
        if not isinstance(name,str) or len(name)>200 or '/' in name or '\\' in name or any(ord(c)<32 for c in name):raise ValueError('Ten anh khong hop le.')
        encoded=im.get('data_base64')
        if not isinstance(encoded,str) or len(encoded)>harness.MAX_IMAGE*4//3+4:raise ValueError('Anh vuot 12 MiB.')
        try:raw=base64.b64decode(encoded,validate=True)
        except Exception:raise ValueError('Du lieu anh base64 khong hop le.') from None
        if not raw or len(raw)>harness.MAX_IMAGE:raise ValueError('Anh rong hoac qua lon.')
        digest=hashlib.sha256(raw).hexdigest()
        if digest in hashes:raise ValueError('Co hai anh giong het byte; khong tinh thanh hai luot chup.')
        hashes.add(digest)
        try:
            with Image.open(io.BytesIO(raw)) as photo:
                w,h=photo.size
                if photo.format not in ('JPEG','PNG') or w*h>harness.MAX_PIXELS or min(w,h)<80:raise ValueError('Chi dung JPEG/PNG 80px tro len, toi da 16 megapixel.')
                photo.verify()
        except (OSError,SyntaxError):raise ValueError('Khong doc duoc anh da gan nhan.') from None
        if im.get('width')!=w or im.get('height')!=h:raise ValueError('Kich thuoc anh khong khop nhan.')
        boxes=im.get('boxes');expected=im.get('expected_markers');exclusions=im.get('exclusions',[])
        if not isinstance(boxes,list) or len(boxes)>50 or expected!=[]:raise ValueError('Anh khong marker phai de ID nhan trong; khong nhap ID gia.')
        if not isinstance(exclusions,list) or exclusions:raise ValueError('Anh khong marker khong dung vung che nhan; khoanh toan vat.')
        seen=set();bids=set()
        for box in boxes:
            oid=box.get('physical_id');bid=box.get('box_id')
            if not isinstance(oid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,32}',oid) or oid in seen:raise ValueError('Moi vat chi mot vung trong anh; dat A, B, C, D rieng.')
            if not isinstance(bid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,60}',bid) or bid in bids:raise ValueError('Ma vung bi trung hoac khong hop le.')
            if box.get('marker_id') is not None:raise ValueError('Khong gan ID loai hang gia cho vat khong marker.')
            seen.add(oid);bids.add(bid);views[oid].add(iid);harness.rectangle(box.get('bounds'),w,h)
        condition=im.get('condition','normal')
        if condition not in ('normal','angle','low_light','blur','occluded','empty'):raise ValueError('Dieu kien anh khong hop le cho bo khong marker.')
        if condition=='empty' and boxes:raise ValueError('Anh nen trong khong duoc co vung vat.')
        if not boxes and condition!='empty':raise ValueError('Anh khong vat can chon dieu kien Nen trong.')
        conditions.add(condition)
        if len(boxes)>=2:coverage.add('multi_object')
        if not boxes:coverage.add('empty')
        im['sha256']=digest;raws[iid]=raw;box_count+=len(boxes)
    missing=[]
    if len(images)<14:missing.append('14 anh: 12 rieng, 1 chung hai vat, 1 nen trong')
    if len(views)<4 or sum(len(v)>=3 for v in views.values())<4:missing.append('4 vat, moi vat it nhat 3 anh khac nhau')
    if 'multi_object' not in coverage:missing.append('anh chung hai vat')
    if 'empty' not in coverage:missing.append('anh nen khong vat')
    if 'angle' not in conditions:missing.append('anh goc nghieng')
    if not conditions.intersection({'low_light','blur','occluded'}):missing.append('anh toi/mo/che nhe')
    if len(views)>8 or box_count>80:raise ValueError('Bo nho toi da 8 vat va 80 vung.')
    generated=harness.make_queries(images)
    if sum(q['truth']=='new' for q in generated)<4:missing.append('4 luot vat moi: moi vat can anh rieng o lan dau xuat hien')
    if sum(q['truth']=='repeat' for q in generated)<8:missing.append('8 luot chup lai cung vat')
    if require_protocol and missing:raise ValueError('Chua du bo anh khong marker: '+'; '.join(missing)+'.')
    return data,raws,{'physical_objects':len(views),'images':len(images),'missing_coverage':missing,'views_by_object':{k:len(v) for k,v in views.items()},'marker_accuracy':'not_tested_no_markers','type_accuracy':'not_tested_no_type_ground_truth','similar_packaging_pair_confirmed':data.get('similar_pair_confirmed') is True,'independence':'collector-declared; byte duplicates rejected, no automatic proof'}

def score(image,analysis,harness):
    # The original matcher is used unchanged; no product IDs are invented.
    matches=harness.maximum_matches(image['boxes'],analysis.get('boxes',[]))
    truth=len(image['boxes']);pred=len(analysis.get('boxes',[]))
    row={'image_id':image['image_id'],'condition':image.get('condition','normal'),'expected_boxes':truth,'predicted_boxes':pred,'matched_boxes_iou_0_5':len(matches),'missed_boxes':truth-len(matches),'extra_boxes':pred-len(matches),'count_absolute_error':abs(truth-pred),'auto_clear_proposals':sum(b.get('status')=='proposed' for b in analysis.get('boxes',[])),'negative_control':not truth,'detection_error':bool(analysis.get('detection_error'))}
    # Numeric placeholders support the unchanged aggregate function in memory only.
    # All marker/type fields become null before any report is written.
    row.update({key:0 for key in MARKER_KEYS})
    return row

def annotate(report):
    report.update(evaluation_mode=MODE,marker_accuracy_status='not_tested_no_markers',type_accuracy_status='not_tested_no_type_ground_truth',multi_label_case_status='not_tested_no_markers',loose_marker_case_status='not_tested_no_markers',end_to_end_inventory_acceptance=False)
    for row in report.get('detections',[]):
        for key in MARKER_KEYS:row[key]=None
    summary=report.get('summary',{}).get('detection')
    if summary is not None:
        for key in MARKER_KEYS:summary[key]=None
    report['limits']=[v for v in report.get('limits',[]) if not v.startswith('Đọc marker đánh giá')]
    note='Bộ 14 ảnh không marker chỉ đo vùng vật và đối chiếu ngoại quan; không đo đọc mã, loại hàng, một vật nhiều nhãn, marker rời hoặc nghiệm thu ghi nhận kiểm kê tự động. A/B/C/D chỉ dùng chấm đáp án, không cấp ID hàng giả.'
    if note not in report.setdefault('limits',[]):report['limits'].insert(0,note)
    if not report.get('coverage',{}).get('similar_packaging_pair_confirmed'):
        note='Chưa xác nhận có hai vật khác nhau giống bao bì: không kết luận khả năng phân biệt cặp vật giống nhau.'
        if note not in report['limits']:report['limits'].append(note)
    return report

def label_html(html):
    def change(old,new):
        nonlocal html
        if html.count(old)!=1:raise ValueError('Mau gan nhan khong marker chua khop: '+old[:45])
        html=html.replace(old,new)
    start=html.index('<details open>');end=html.index('</details>',start)+len('</details>')
    html=html[:start]+'''<details open><summary><strong>Bộ ảnh thật không marker: 14 ảnh</strong></summary><p>Giữ 4 vật A, B, C, D xuyên suốt 3 lượt: chính diện, đổi góc, ánh sáng yếu/mờ/che nhẹ (12 ảnh). Thêm một ảnh chung hai vật và một ảnh nền không vật. Không cần dán marker hoặc nhập ID loại hàng.</p><p>Chọn ảnh theo thứ tự: 4 ảnh riêng A/B/C/D trước, rồi các ảnh chụp lại và ảnh chung/nền. A/B/C/D chỉ là đáp án theo dõi vật qua ảnh; không phải mã kho và không đưa vào nhận dạng AI.</p><p>Ảnh chung: nhập A rồi khoanh A, đổi sang B rồi khoanh B. Nền trống chọn điều kiện “Nền trống”, không khoanh vùng. Bài này không kiểm tra đọc mã hoặc tự gán loại hàng.</p></details>'''+html[end:]
    change('<label>ID nhãn nhìn thấy trong ảnh, kể cả nhãn bị che một phần','<label style="display:none">ID nhãn nhìn thấy trong ảnh, kể cả nhãn bị che một phần')
    change('<label>Vùng sắp vẽ','<label style="display:none">Vùng sắp vẽ')
    change('<label>ID loại hàng của vật','<label style="display:none">ID loại hàng của vật')
    html=html.replace('<option value="marker_only">Chỉ marker rời</option>','')
    change('Nếu ảnh không có marker, để trống. Nhập ID thật, không dựa vào kết quả phần mềm đọc được.','Không nhập ID loại hàng. Chỉ khoanh toàn vật và giữ mã A/B/C/D tương ứng qua các ảnh để chấm kết quả.')
    change('Kéo chuột từ góc này sang góc kia để khoanh vật. Giữ A cho cùng một vật; vật thứ hai dù cùng loại cũng phải là B. Vùng che chỉ dùng khi nhãn chưa đọc được cần loại khỏi ngoại quan.','Kéo từ góc này sang góc kia để khoanh toàn vật. Mỗi vật một vùng; giữ A cho cùng vật qua các góc, vật khác dùng B/C/D. Không vẽ vùng trên ảnh nền trống.')
    change('A và B là hai vật thật khác nhau, cùng bao bì và cùng ID loại hàng. Nhập A rồi vẽ vùng A; đổi sang B rồi vẽ vùng B. Không nhập “A B” vào một vùng. Nhãn tay là đáp án để chấm điểm, không đưa vào đầu vào nhận dạng tự động.','A và B là hai vật thật khác nhau. Nhập A rồi vẽ vùng A; đổi sang B rồi vẽ vùng B. Không nhập “A B” vào một vùng. Nhãn tay chỉ là đáp án để chấm điểm; không đưa vào nhận dạng tự động. Nếu không có cặp giống bao bì thì để xác nhận cặp giống nhau bên dưới trống.')
    change('Có hai vật vật lý khác nhau giống bao bì và cùng ID loại hàng trong bộ ảnh.','Tùy chọn: có hai vật thật khác nhau giống bao bì trong bộ ảnh. Bỏ chọn nếu không có; kết quả sẽ ghi rõ chưa kiểm tra cặp giống nhau.')
    change("if(!/^\\d{1,3}$/.test(mid)||Number(mid)>249)throw Error('ID loại hàng phải là số nguyên 0-249.');",'')
    change("for(const image of images)for(const box of image.boxes)if(box.physical_id===physical_id&&box.marker_id!==Number(mid))throw Error('Cùng vật vật lý phải giữ cùng ID loại hàng qua các ảnh.');",'')
    change('physical_id,marker_id:Number(mid),bounds:rect','physical_id,marker_id:null,bounds:rect')
    change("box.physical_id+' · ID '+box.marker_id","box.physical_id")
    change("${b.physical_id} · ID ${b.marker_id} · ${b.bounds.join(', ')}","${b.physical_id} · ${b.bounds.join(', ')}")
    change("return {data_origin:'real_camera'","return {evaluation_mode:'markerless_appearance',data_origin:'real_camera'")
    html=html.replace('warehouse-cv-holdout-v1',FORMAT).replace('dataset_real.json','dataset_real_no_markers.json')
    return html
