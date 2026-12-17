"""Generate per-file purpose notes from metadata. Never modifies application code or data."""
import ast,csv,html,io,json,os,stat
from pathlib import Path
from datetime import datetime,timezone

def is_link(path):
    s=path.lstat();return stat.S_ISLNK(s.st_mode) or bool(getattr(s,'st_file_attributes',0)&0x400)

def records(root):
    issues=[];rows=[]
    def failed(error):issues.append({'stage':'list','type':type(error).__name__})
    for folder,dirs,files in os.walk(root,followlinks=False,onerror=failed):
        p=Path(folder)
        for name in list(dirs):
            if is_link(p/name):dirs.remove(name);issues.append({'path':(p/name).relative_to(root).as_posix(),'type':'link_skipped'})
        for name in files:
            path=p/name;relative=path.relative_to(root).as_posix()
            try:
                if is_link(path):issues.append({'path':relative,'type':'link_skipped'});continue
                info=path.stat();rows.append({'path':relative,'bytes':info.st_size})
            except OSError as error:issues.append({'path':relative,'type':type(error).__name__})
    return sorted(rows,key=lambda r:r['path']),issues

def purpose(name,roles):
    if name in roles:return roles[name]
    parts=name.split('/');base=parts[-1]
    if '.venv' in parts or 'node_modules' in parts:
        pivot='site-packages' if 'site-packages' in parts else ('node_modules' if 'node_modules' in parts else None)
        package=parts[parts.index(pivot)+1] if pivot and len(parts)>parts.index(pivot)+1 else 'Python environment'
        return {'area':'Thư viện','decision':'KEEP_RUNTIME_DEPENDENCY','purpose':'Thành phần '+package+'; giữ để chạy/cài lại đúng phiên bản, không xóa từng DLL/LIB/file thư viện.'}
    if '__pycache__' in parts or any(p == '.qa-build' or p.startswith('.qa-build-') for p in parts) or '.vite' in parts:
        return {'area':'Cache/build','decision':'REVIEW_GENERATED_FILE','purpose':'File sinh tự động. .pyc không có .py tương ứng có thể là mã duy nhất còn lại; đợt hợp nhất không xóa cache hàng loạt.'}
    if parts[0] in {'data','config','captures'}:
        return {'area':'Dữ liệu thật','decision':'KEEP_DATA_CONFIG','purpose':'Dữ liệu kho, bản nháp, ảnh hoặc cấu hình thật; chỉ kiểm kê metadata, không đọc nội dung hoặc xóa thủ công.'}
    if parts[0]=='archive':return {'area':'Hồ sơ lịch sử','decision':'KEEP_HISTORICAL_EVIDENCE','purpose':'Nghiên cứu, bộ ảnh, biên bản hoặc bộ cài đã lưu; giữ để tái lập và phục hồi, không tự coi là file rác.'}
    if parts[0]=='docs':return {'area':'Tài liệu/minh chứng','decision':'KEEP_DOCUMENTATION','purpose':'Tài liệu hoặc kết quả đã lưu. Không xem báo cáo cũ là kết quả kiểm thử mới; giữ nguồn gốc và ngày đo.'}
    if parts[0]=='tests':return {'area':'Kiểm thử','decision':'KEEP_MAINTAINED_TEST','purpose':'Kiểm thử hoặc tài nguyên trong bộ kiểm tra được duy trì; xem tests/README.md để chạy đúng phạm vi.'}
    if parts[0]=='tools':return {'area':'Vận hành','decision':'KEEP_OPERATION_TOOL','purpose':'Công cụ vận hành/bảo trì; đọc phần hướng dẫn tương ứng trước khi chạy, không phải thành phần giao diện.'}
    if parts[0]=='backend':return {'area':'Backend','decision':'KEEP_RUNTIME','purpose':'Module/thư viện backend. Xem backend/app/README.md để biết lớp API, nghiệp vụ, lưu trữ hoặc thị giác.'}
    if parts[0]=='frontend':return {'area':'Frontend','decision':'KEEP_RUNTIME','purpose':'Mã nguồn, cấu hình hoặc build React; xem frontend/src/README.md. Giữ các đường dẫn import và tài nguyên build.'}
    return {'area':'Chưa phân loại','decision':'KEEP_PENDING_REVIEW','purpose':'Chưa đủ căn cứ xác minh vai trò; giữ nguyên, không kết luận là file thừa từ tên hoặc số import.'}

def safe_csv(value):
    text=str(value);return "'"+text if text.lstrip().startswith(('=','+','-','@')) else text

def generate(root):
    root=Path(root).resolve();roles_path=root/'docs/file_roles.json'
    if is_link(roles_path):raise ValueError('Role map must not be a link.')
    roles=json.loads(roles_path.read_text(encoding='utf-8'));rows,issues=records(root)
    for row in rows:row.update(purpose(row['path'],roles))
    output=root/'docs/file_guide'
    for p in (output,output.parent):
        if p.exists() and is_link(p):raise ValueError('Guide path must not be a link.')
    output.mkdir(parents=True,exist_ok=True)
    for filename in ['FILES.csv','INDEX.html','scan.json']:
        p=output/filename
        if p.exists() and is_link(p):raise ValueError('Guide output must not be a link.')
    stream=io.StringIO(newline='');writer=csv.writer(stream);fields=['path','bytes','area','decision','purpose'];writer.writerow(fields)
    for row in rows:writer.writerow([safe_csv(row[k]) for k in fields])
    (output/'FILES.csv').write_text('\ufeff'+stream.getvalue(),encoding='utf-8',newline='')
    own=[r for r in rows if r['area']!='Thư viện'];data=json.dumps(own,ensure_ascii=True).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026')
    page='''<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Sổ tay file kiểm kê kho</title>
<style>body{font:15px/1.6 system-ui,sans-serif;background:#f3f6fb;color:#183653;margin:24px}main{max-width:1400px;margin:auto}table{width:100%;border-collapse:collapse;background:white}td,th{padding:10px;text-align:left;border-bottom:1px solid #dbe3ee;vertical-align:top;overflow-wrap:anywhere}input,select,button{font:inherit;padding:9px;margin:5px;border:1px solid #c5d4e5;border-radius:6px;background:white;color:inherit}input{width:min(500px,85%)}.table{overflow-x:auto}h1{font-size:27px}td:first-child{max-width:400px}</style>
<main><h1>Sổ tay file · Hệ thống kiểm kê kho bằng hình ảnh</h1><p>Mỗi file có vai trò và cách xử lý. File thư viện có trong FILES.csv, ghi chú theo package. Không đọc nội dung dữ liệu kho/config/ảnh để tạo sổ này. File chưa rõ được giữ để xem xét.</p><p>Danh mục phản ánh thời điểm trước khi ghi lại chính các file sổ tay. Dung lượng là kích thước logic; có thể khác dung lượng thật trên ổ và file đang thay đổi.</p>
<label for="q">Tìm file/chức năng</label><input id="q" placeholder="Ví dụ: camera, phiên, backup, xử lý ảnh"><label for="area">Khu vực</label><select id="area"><option value="">Tất cả</option></select><p id="count" aria-live="polite"></p><div class="table"><table><thead><tr><th>Đường dẫn</th><th>Khu vực</th><th>Chức năng</th><th>Xử lý</th><th>Dung lượng</th></tr></thead><tbody id="rows"></tbody></table></div><button id="prev">Trước</button><span id="page"></span><button id="next">Sau</button>
<script type="application/json" id="data">'''+data+'''</script><script>
const data=JSON.parse(document.getElementById('data').textContent),q=document.getElementById('q'),area=document.getElementById('area');let selected=data,page=0;
for(const v of [...new Set(data.map(r=>r.area))].sort()){const o=document.createElement('option');o.value=v;o.textContent=v;area.append(o)}
function render(){const pages=Math.max(1,Math.ceil(selected.length/50));page=Math.max(0,Math.min(page,pages-1));const body=document.getElementById('rows');body.replaceChildren();for(const row of selected.slice(page*50,page*50+50)){const tr=document.createElement('tr');for(const v of [row.path,row.area,row.purpose,row.decision,(row.bytes/1048576).toFixed(3)+' MiB']){const td=document.createElement('td');td.textContent=v;tr.append(td)}body.append(tr)}document.getElementById('page').textContent=(page+1)+' / '+pages;document.getElementById('prev').disabled=page===0;document.getElementById('next').disabled=page===pages-1;document.getElementById('count').textContent=selected.length+' file phù hợp · 50 file/trang';}
function search(){const term=q.value.toLocaleLowerCase('vi');selected=data.filter(r=>(!area.value||r.area===area.value)&&(r.path+' '+r.purpose).toLocaleLowerCase('vi').includes(term));page=0;render()}q.oninput=search;area.onchange=search;document.getElementById('prev').onclick=()=>{page--;render()};document.getElementById('next').onclick=()=>{page++;render()};render();
</script></main></html>'''
    (output/'INDEX.html').write_text(page,encoding='utf-8')
    report={'created_utc':datetime.now(timezone.utc).isoformat(),'file_count':len(rows),'logical_bytes':sum(r['bytes'] for r in rows),'issues':issues,'project_data_contents_read':False,'application_source_changed':False}
    (output/'scan.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print('SO TAY:',output/'INDEX.html',flush=True);return report

if __name__=='__main__':generate(Path(__file__).resolve().parents[1])
