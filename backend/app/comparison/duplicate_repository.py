"""Read previously counted boxes and their immutable SQLite evidence."""
import json
from backend.app.core.database import get_connection, session_draft_paths

from backend.app.core.warehouse_scope import ScopedPath, checked_file
REVIEW_DIR = ScopedPath('data', 'reviews')


def count_other_drafts(connection, session_id, current_id):
    """Count pending captures for the notice only, never as comparison evidence."""
    paths = session_draft_paths(connection, REVIEW_DIR.path(), session_id, refresh=True)
    paths.pop(current_id, None)
    if not paths:
        return 0
    indexed = set()
    if connection.execute('PRAGMA table_info(inventory_drafts)').fetchone():
        indexed = {r[0] for r in connection.execute(
            'SELECT review_id FROM inventory_drafts WHERE session_id=?', (session_id,)
        )}
    count = len(indexed.intersection(paths))
    # Legacy files may belong to other sessions. Ignore unreadable unindexed files.
    for rid in paths.keys() - indexed:
        try:
            doc = json.loads(checked_file(paths[rid]).read_bytes())
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict) and doc.get('session_id') == session_id and doc.get('review_id') == rid:
            count += 1
    return count


def load_session_history(session_id, current):
    # Reuse open-session checks, but do not restrict history to the same marker ID.
    with get_connection() as connection:
        connection.execute('BEGIN')
        data = _reference_snapshot(connection, session_id, set(range(250)))
        receipts = connection.execute(
            'SELECT * FROM inventory_review_receipts WHERE session_id = ?',
            (session_id,),
        ).fetchall()
        draft_count = count_other_drafts(connection, session_id, current['review_id'])
    receipt_map = {r['review_id']: r for r in receipts}
    valid_instances = {r['instance_id']:r['marker_id'] for r in data['references']}
    refs_by_box = {(r['review_id'], r['source_box_id']): r['instance_id']
                   for r in data['references']}
    docs = {}
    # Recorded snapshots are authoritative, including observations confirmed as repeats.
    for r in receipts:
        doc = json.loads(r['reviewed_payload_json'])
        if (not isinstance(doc,dict) or doc.get('review_id') != r['review_id']
                or doc.get('session_id') not in (None,session_id)
                or doc.get('image_url') != r['image_url']
                or doc.get('width') != r['image_width'] or doc.get('height') != r['image_height']):
            raise ValueError(f"Biên nhận {r['review_id']} không khớp dữ liệu đã ghi.")
        if doc['review_id'] != current['review_id']:
            docs[doc['review_id']] = doc
    references, issues = [], []
    for doc in sorted(docs.values(), key=lambda d: (d.get('created_at', ''), d['review_id'])):
        human = doc.get('human_review') or {}
        analysis = doc.get('analysis') or {}
        boxes = human.get('boxes') if human else analysis.get('boxes', [])
        if not boxes:
            if analysis.get("empty_background_detected") and not analysis.get("scene_review") and not human:
                continue
            issues.append(f"Ảnh {doc['review_id'][:8]} chưa có vùng đơn vị hàng để so sánh.")
            continue
        decisions = {d['box_id']: d for d in (doc.get('duplicate_resolution') or {}).get('decisions', [])}
        for box in boxes:
            instance = refs_by_box.get((doc['review_id'], box['box_id']))
            if instance is None:
                linked = decisions.get(box['box_id'], {}).get('reference_instance_id')
                if linked in valid_instances and valid_instances[linked] == box.get('marker_id'):
                    instance = linked
            references.append({
                'instance_id': instance,
                'comparison_id': doc['review_id'] + ':' + box['box_id'],
                'review_id': doc['review_id'], 'source_box_id': box['box_id'],
                'marker_id': box.get('marker_id', box.get('suggested_marker_id')),
                'bounds': box['bounds'], 'image_url': doc['image_url'],
                'width': doc['width'], 'height': doc['height'],
                'recorded_at': receipt_map[doc['review_id']]['recorded_at'],
                'reference_state': 'recorded' if instance else 'recorded_unlinked',
                'image_markers': analysis.get('comparison_markers', analysis.get('markers', [])),
                'excluded_regions': human.get('excluded_regions', []),
            })
    return {**data, 'references': references, 'reference_count': len(references),
            'excluded_draft_count': draft_count, 'history_issues': issues, 'capture_count': len(docs),
            'recorded_instance_count': len(valid_instances)}


def reference_rows(connection, session_id, marker_ids):
    requested = set(marker_ids)
    receipts = connection.execute("""
        SELECT review_id, review_revision, recorded_at, image_url,
               image_width, image_height, reviewed_payload_json
        FROM inventory_review_receipts WHERE session_id = ?
        ORDER BY recorded_at, review_id
    """, (session_id,)).fetchall()
    instances = connection.execute("""
        SELECT b.instance_id, b.review_id, b.source_box_id, b.marker_id,
               b.x1, b.y1, b.x2, b.y2, b.product_code, b.product_name
        FROM inventory_box_instances b
        JOIN inventory_review_receipts r ON r.review_id = b.review_id
        WHERE r.session_id = ? ORDER BY r.recorded_at, b.review_id, b.instance_id
    """, (session_id,)).fetchall()
    receipt_by_id = {r['review_id']: r for r in receipts}
    snapshots = {}
    references = []
    for box in instances:
        if box['marker_id'] not in requested:
            continue
        r = receipt_by_id[box['review_id']]
        if r['review_id'] not in snapshots:
            try:
                snapshot = json.loads(r['reviewed_payload_json'])
                analysis = snapshot['analysis']
                markers = analysis.get('comparison_markers', analysis['markers'])
                exclusions = (snapshot.get('human_review') or {}).get('excluded_regions', [])
                if not isinstance(markers, list) or not isinstance(exclusions, list):
                    raise ValueError()
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                raise ValueError(f"Dữ liệu đối chiếu {r['review_id']} không hợp lệ.") from exc
            snapshots[r['review_id']] = (markers, exclusions)
        markers, exclusions = snapshots[r['review_id']]
        references.append({
            'instance_id': box['instance_id'], 'review_id': box['review_id'],
            'source_box_id': box['source_box_id'], 'marker_id': box['marker_id'],
            'product_code': box['product_code'], 'product_name': box['product_name'],
            'bounds': [box[k] for k in ('x1', 'y1', 'x2', 'y2')],
            'image_url': r['image_url'], 'width': r['image_width'],
            'height': r['image_height'], 'recorded_at': r['recorded_at'],
            'image_markers': markers, 'excluded_regions': exclusions,
        })
    receipt_heads = [{'review_id': r['review_id'], 'revision': r['review_revision']} for r in receipts]
    return references, receipt_heads


def load_reference_boxes(session_id, marker_ids):
    if not isinstance(session_id, str) or not session_id:
        raise ValueError('Thiếu mã phiên kiểm kê.')
    requested = set(marker_ids)
    if any(type(marker_id) is not int or not 0 <= marker_id <= 249 for marker_id in requested):
        raise ValueError('Danh sách mã loại hàng không hợp lệ.')
    with get_connection() as connection:
        connection.execute('BEGIN')
        return _reference_snapshot(connection, session_id, requested)


def _reference_snapshot(connection, session_id, requested):
    session = connection.execute("""
        SELECT s.session_id, s.name, s.status, ds.day_id, ds.finalized_at,
               d.status AS day_status
        FROM inventory_sessions s LEFT JOIN inventory_day_sessions ds
          ON ds.session_id = s.session_id
        LEFT JOIN inventory_days d ON d.day_id = ds.day_id
        WHERE s.session_id = ?
    """, (session_id,)).fetchone()
    if session is None:
        raise ValueError('Không tìm thấy phiên kiểm kê.')
    if (session['status'] != 'open' or session['day_id'] is None
            or session['day_status'] != 'open' or session['finalized_at'] is not None):
        raise ValueError('Cần chọn phiên theo ngày đang mở.')
    references, heads = reference_rows(connection, session_id, requested)
    return {'session_id': session_id, 'session_name': session['name'],
            'reference_count': len(references), 'references': references,
            'reference_receipts': heads, 'receipt_count': len(heads),
            'inventory_modified': False}
