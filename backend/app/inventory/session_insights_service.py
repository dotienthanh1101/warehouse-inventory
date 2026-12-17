"""Readonly session-wide counters. No capture, model, schema or inventory writes."""
import json
import re
from datetime import date, timedelta, datetime, timezone
from collections import OrderedDict
from threading import Lock
from backend.app.core.database import get_connection, DATABASE_PATH, session_draft_paths
from backend.app.inventory.daily_reconciliation_service import get_session_reconciliation
from backend.app.core.warehouse_scope import ScopedPath, current_warehouse_id

REVIEWS = ScopedPath('data', 'reviews')
ID = re.compile(r'^[0-9a-f]{32}$')
MAX_METADATA_BYTES = 16 * 1024 * 1024
_METADATA_CACHE=OrderedDict()
_CACHE_LOCK=Lock()

def compare_quantities(current, reference, finalized):
    if reference is None:
        return {'ratio_percent': None, 'change_percent': None, 'difference': None}
    ratio = round(current * 100 / reference, 2) if reference else None
    return {'ratio_percent': ratio,
            'change_percent': round((current-reference)*100/reference, 2) if finalized and reference else None,
            'difference': current-reference if finalized else None}

def _review_metadata(paths):
    """Atomic JSON saves allow readers without acquiring the GPU/review write lock."""
    result=[];unreadable=0
    for path in paths:
        if not ID.fullmatch(path.stem):continue
        try:
            if path.is_symlink():raise ValueError('metadata')
            stat=path.stat()
            if stat.st_size>MAX_METADATA_BYTES:raise ValueError('metadata')
            key=(str(path),stat.st_mtime_ns,stat.st_size,stat.st_ino)
            with _CACHE_LOCK:
                cached=_METADATA_CACHE.get(key)
                if cached is not None:_METADATA_CACHE.move_to_end(key)
            if cached is not None:
                result.append(cached);continue
            doc=json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(doc,dict) or doc.get('review_id')!=path.stem:raise ValueError('metadata')
            human=doc.get('human_review')
            if isinstance(human,dict) and isinstance(human.get('boxes'),list):
                boxes=human['boxes'];pending=sum(not isinstance(b,dict) or b.get('reviewed') is not True for b in boxes)
                state='needs_review' if pending or not boxes else 'saved_draft'
            else:pending=None;state='draft'
            metadata={'review_id':path.stem,'session_id':doc.get('session_id'),
                'created_at':doc.get('created_at'),'revision':doc.get('revision'),
                'state':state,'pending_boxes':pending}
            with _CACHE_LOCK:
                _METADATA_CACHE[key]=metadata
                while len(_METADATA_CACHE)>2048:_METADATA_CACHE.popitem(last=False)
            result.append(metadata)
        except (OSError,ValueError,TypeError):unreadable+=1
    return result,unreadable

def _duplicate_count(raw, expected_new):
    if raw is None:return None
    try:
        values=json.loads(raw)
        if not isinstance(values,list):return None
        ids=[]
        for value in values:
            if not isinstance(value,dict) or value.get('decision') not in ('new','duplicate') or not isinstance(value.get('box_id'),str):return None
            ids.append(value['box_id'])
        if len(set(ids))!=len(ids) or sum(v['decision']=='new' for v in values)!=expected_new:return None
        return sum(v['decision']=='duplicate' for v in values)
    except (ValueError,TypeError):return None

def get_session_insights(session_id, active_tasks=()):
    warehouse_id=current_warehouse_id()  # HTTP callers may never fall back to legacy storage.
    if not DATABASE_PATH.is_file():raise LookupError('Không tìm thấy dữ liệu kho.')
    session=get_session_reconciliation(session_id)
    target=date.fromisoformat(session['business_date'])-timedelta(days=1)
    with get_connection() as c:
        c.execute('BEGIN')
        receipts=c.execute('''SELECT r.review_id,r.review_revision,r.recorded_at,r.box_count,
            (SELECT COUNT(*) FROM inventory_box_instances b WHERE b.review_id=r.review_id) actual_new,
            CASE WHEN json_valid(r.reviewed_payload_json) THEN
             json_extract(r.reviewed_payload_json,'$.duplicate_resolution.decisions') END decisions_json
            FROM inventory_review_receipts r WHERE r.session_id=? ORDER BY r.recorded_at DESC,r.review_id DESC''',(session_id,)).fetchall()
        paths = session_draft_paths(c, REVIEWS.path(), session_id)
        previous=c.execute("SELECT day_id,status FROM inventory_days WHERE business_date=?",(target.isoformat(),)).fetchone()
        previous_rows=c.execute('SELECT closing_quantity FROM inventory_day_closing_items WHERE day_id=?',(previous['day_id'],)).fetchall() if previous and previous['status']=='closed' else []
    baseline=sum(row['closing_quantity'] for row in previous_rows) if previous_rows else None
    previous_day={'business_date':target.isoformat(),'reference_total':baseline,
        'state':'available' if baseline is not None else 'missing_report',
        'finalized':session['finalized'],'current_total':session['recorded_total_boxes'],
        **compare_quantities(session['recorded_total_boxes'],baseline,session['finalized'])}
    duplicate_receipts=[];unknown_receipts=0;duplicate_total=0
    receipt_ids=set()
    for r in receipts:
        if r['box_count']!=r['actual_new']:raise ValueError('Biên nhận không khớp số kiện; cần kiểm tra dữ liệu.')
        receipt_ids.add(r['review_id'])
        count=_duplicate_count(r['decisions_json'],r['box_count'])
        if count is None:unknown_receipts+=1
        else:duplicate_total+=count
        if count:
            duplicate_receipts.append({'review_id':r['review_id'],'revision':r['review_revision'],
                'recorded_at':r['recorded_at'],'new_boxes':r['box_count'],'duplicate_boxes':count})
    docs,unreadable=_review_metadata(paths.values())
    work={doc['review_id']:doc for doc in docs if doc['session_id']==session_id and doc['review_id'] not in receipt_ids}
    pending_reviews=len(work)
    for task in active_tasks:
        if task.get('session_id')!=session_id or task.get('state') not in ('preparing','queued','running'):continue
        review_id=task.get('review_id');task_id=task.get('task_id')
        if not ID.fullmatch(str(task_id or '')):continue
        key=review_id or task_id
        if key in receipt_ids:continue
        item=work.get(key,{'review_id':None,'session_id':session_id,'created_at':task.get('created_at')})
        work[key]={**item,'task_id':task_id,'state':'processing','task_state':task['state']}
    work_items=sorted(work.values(),key=lambda item:(str(item.get('created_at') or ''),str(item.get('task_id') or item.get('review_id') or '')),reverse=True)
    totals={'recorded_boxes':session['recorded_total_boxes'],
        'product_types':sum(item['recorded_quantity']>0 for item in session['items']),
        'receipt_count':len(receipts),'duplicate_boxes':None if unknown_receipts else duplicate_total,
        'known_duplicate_boxes':duplicate_total,'unknown_receipts':unknown_receipts,
        'pending_reviews':None if unreadable else pending_reviews,
        'work_count':None if unreadable else len(work_items),
        'processing_count':sum(item['state']=='processing' for item in work_items),
        'unreadable_reviews':unreadable}
    return {'warehouse_id':warehouse_id,'session_id':session_id,'generated_at':datetime.now(timezone.utc).isoformat(),
        'totals':totals,'previous_day':previous_day,
        'reference':{'type':session['reference_type'],'session_id':session['reference_session_id'],
            'total':session['reference_total_boxes'],'current_total':session['recorded_total_boxes'],
            'finalized':session['finalized'],**compare_quantities(session['recorded_total_boxes'],session['reference_total_boxes'],session['finalized'])},
        '_duplicate_receipts':duplicate_receipts,'_work':work_items}

def public_insights(value):
    return {key:item for key,item in value.items() if not key.startswith('_')}

def insight_details(value,kind,offset=0):
    rows=value['_duplicate_receipts'] if kind=='duplicates' else value['_work']
    offset=max(0,offset)
    return {'warehouse_id':value['warehouse_id'],'session_id':value['session_id'],'kind':kind,
        'offset':offset,'limit':10,'total':len(rows),'complete':not(value['totals']['unknown_receipts'] if kind=='duplicates' else value['totals']['unreadable_reviews']),
        'items':rows[offset:offset+10]}
