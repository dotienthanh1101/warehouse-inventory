"""Cross-image inventory review: appearance + geometry, no automatic merging."""
import hashlib
import math
import json
import os
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
import cv2
import numpy as np
from backend.app.comparison.duplicate_repository import load_session_history, draft_history
from backend.app.inventory.box_inventory_service import validate_review
from backend.app.comparison.visual_similarity import (
    ENGINE_VERSION, LOW_SIM, HIGH_SIM, MODEL_ID,
    prepare_scene, compare_regions, prepare_comparison_boxes, surface_metadata,
)
from backend.app.vision.optimized.runtime import comparison_engine

ROOT = Path(__file__).resolve().parents[3]
from backend.app.core.warehouse_scope import ScopedPath, checked_file
CAPTURE_DIR = ScopedPath('captures')
CHECK_DIR = ScopedPath('data', 'duplicate_checks')

def _canonical(data):

    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)

def review_fingerprint(document):

    keys = ('review_id', 'revision', 'session_id', 'image_url', 'width', 'height', 'analysis', 'human_review')

    return hashlib.sha256(_canonical({k: document.get(k) for k in keys}).encode()).hexdigest()

def _image_path(url):

    if not isinstance(url, str) or not url.startswith('/api/captures/'):

        raise ValueError('Đường dẫn ảnh đối chiếu không hợp lệ.')

    name = url[len('/api/captures/'):]

    if not re.fullmatch(r'[A-Za-z0-9_.-]+\.(?:jpg|jpeg|png)', name):

        raise ValueError('Tên ảnh đối chiếu không hợp lệ.')

    return CAPTURE_DIR / name

def _load(url, width, height, fingerprints=None):

    path = _image_path(url)

    try:

        raw = np.fromfile(str(checked_file(path)), dtype=np.uint8)
        if fingerprints is not None:
            digest=hashlib.sha256(memoryview(raw)).hexdigest()
            if url in fingerprints and fingerprints[url]!=digest:
                raise ValueError('Ảnh thay đổi trong lúc đối chiếu.')
            fingerprints[url]=digest

        image = cv2.imdecode(raw, cv2.IMREAD_COLOR)

    except (OSError, cv2.error, ValueError) as exc:

        raise ValueError(f'Không đọc được ảnh {path.name}.') from exc

    if image is None or image.shape[:2] != (height, width):

        raise ValueError(f'Ảnh {path.name} bị thiếu hoặc sai kích thước.')

    return image

def verify_image_fingerprints(report):
    """Reject confirmation if any image used in the comparison changed."""
    fingerprints=report.get('image_fingerprints')
    if not isinstance(fingerprints,dict) or report.get('image_url') not in fingerprints:
        raise ValueError('Thiếu dấu vân tay ảnh. Hãy đối chiếu lại.')
    required={report['image_url']} | {c['reference_image_url'] for r in report.get('results',[])
                  for c in r.get('comparisons',[]) if c.get('evaluation_status')!='comparison_error'}
    if not required.issubset(fingerprints):
        raise ValueError('Thiếu dấu vân tay ảnh lịch sử. Hãy đối chiếu lại.')
    for url,expected in fingerprints.items():
        if not isinstance(expected,str) or re.fullmatch(r'[0-9a-f]{64}',expected) is None:
            raise ValueError('Dấu vân tay ảnh không hợp lệ.')
        digest=hashlib.sha256()
        try:
            with checked_file(_image_path(url)).open('rb') as stream:
                for chunk in iter(lambda:stream.read(1024*1024),b''):
                    digest.update(chunk)
        except (OSError,ValueError) as exc:
            raise ValueError('Ảnh đối chiếu không còn sẵn có. Hãy kiểm tra lại.') from exc
        if digest.hexdigest()!=expected:
            raise ValueError('Ảnh đã thay đổi sau khi đối chiếu. Hãy kiểm tra lại.')


def public_check_report(report):
    """Keep all scalar evidence, but do not duplicate point arrays into task storage."""
    def compact_comparison(value):
        clean={k:v for k,v in value.items() if k not in ('matched_points_new','matched_points_recorded')}
        clean['branches']={k:{name:item for name,item in branch.items()
                              if name not in ('matched_points_new','matched_points_recorded')}
                           for k,branch in (value.get('branches') or {}).items()}
        if isinstance(value.get('original_nonlabel_geometry'),dict):
            clean['original_nonlabel_geometry']={k:v for k,v in value['original_nonlabel_geometry'].items()
                                                  if k not in ('matched_points_new','matched_points_recorded')}
        return clean
    results=[]
    for row in report['results']:
        picked=row.get('automatic_reference')
        results.append({**row,'comparisons':[compact_comparison(c) for c in row['comparisons']],
                        'automatic_reference':compact_comparison(picked) if picked else None})
    return {**report,'results':results,'detail_policy':'full_point_evidence_in_local_check'}


def _check_path(check_id):

    if not isinstance(check_id, str) or re.fullmatch(r'[0-9a-f]{32}', check_id) is None:

        raise ValueError('Mã lượt đối chiếu không hợp lệ.')

    return CHECK_DIR / f'{check_id}.json'

def save_check(report):

    CHECK_DIR.mkdir(parents=True, exist_ok=True)

    target = _check_path(report['check_id'])

    temp = target.with_suffix(f'.{uuid4().hex}.tmp')

    try:

        with temp.open('x', encoding='utf-8') as stream:

            json.dump(report, stream, ensure_ascii=False, allow_nan=False, separators=(',', ':'))

            stream.flush(); os.fsync(stream.fileno())

        os.replace(temp, target)

    finally:

        temp.unlink(missing_ok=True)

def load_check(check_id):

    try:

        report = json.loads(checked_file(_check_path(check_id)).read_text(encoding='utf-8'))
        if not isinstance(report, dict) or report.get('check_id') != check_id:
            raise ValueError('Mã hoặc cấu trúc lượt đối chiếu không hợp lệ.')
        return report

    except (OSError, ValueError) as exc:

        raise ValueError('Không tìm thấy lượt đối chiếu. Hãy đối chiếu lại.') from exc

def _failed(note):
    return {'outcome': 'not_evaluable', 'note': note,
            'comparison_performed': False, 'inliers': 0, 'mutual_matches': 0,
            'coverage_new': 0.0, 'coverage_recorded': 0.0, 'branches': {},
            'appearance': None, 'evaluation_status': 'comparison_error'}

def _base(ref, box):
    return {
        'comparison_id': ref['comparison_id'],
        'reference_instance_id': ref['instance_id'],
        'reference_review_id': ref['review_id'],
        'reference_box_id': ref['source_box_id'],
        'reference_marker_id': ref['marker_id'],
        'reference_state': ref['reference_state'],
        'reference_recorded_at': ref['recorded_at'],
        'reference_image_url': ref['image_url'],
        'reference_width': ref['width'], 'reference_height': ref['height'],
        'reference_bounds': ref['bounds'],
        'can_mark_duplicate': bool(ref['instance_id'] and ref['marker_id'] == box['marker_id']),
    }

def visual_candidate(c):
    """Require positive appearance evidence even when geometry matches background."""
    quality = c.get('quality') or {}
    if not all(quality.get(k, {}).get('quality_ok') for k in ('new', 'recorded')):
        return False
    appearance = c.get('appearance') or {}
    scores = [appearance.get(k) for k in ('original', 'masked')]
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in scores):
        return False
    geometry = (c.get('inliers', 0) >= 12 and c.get('inlier_ratio', 0) >= .5
                and min(c.get('coverage_new', 0), c.get('coverage_recorded', 0)) >= .08)
    return min(scores) >= HIGH_SIM or (geometry and min(scores) >= .60)


def automatic_reference(measured):
    """One visual reference, even when the evidence is weak; never infer identity."""
    def similarity(c):
        appearance=c.get('appearance') or {}
        scores=[appearance.get(k) for k in ('original','masked')]
        if not all(type(v) in (int,float) and math.isfinite(v) for v in scores):
            return None
        return min(scores)
    candidates=[c for c in measured if c.get('evaluation_status')!='comparison_error'
                and similarity(c) is not None]
    candidates.sort(key=lambda c:(similarity(c),c.get('inliers',0),c['comparison_id']),reverse=True)
    if not candidates:return None
    best=candidates[0]
    ambiguous=any(
        (c.get('reference_instance_id') or c['comparison_id']) !=
        (best.get('reference_instance_id') or best['comparison_id'])
        and similarity(best)-similarity(c)<.05 for c in candidates[1:])
    weak=not visual_candidate(best)
    return {**best,'can_mark_duplicate':best['can_mark_duplicate'] and not ambiguous,
            'ambiguous_reference':ambiguous,'weak_evidence':weak}


def _comparison_rank(c):
    appearance = c.get('appearance') or {}
    overlap = c.get('evaluation_status') == 'overlap_uncertain'
    quality = c.get('quality') or {}
    usable = all(q.get('quality_ok', False) for q in quality.values()) if quality else False
    return (c['outcome'] == 'suspected_duplicate',
            c['outcome'] == 'not_evaluable',
            usable,
            c.get('evidence_strength') == 'geometry',
            c.get('inliers', 0) if overlap and usable else 0,
            min(appearance.values(), default=-1) if overlap else max(appearance.values(), default=-1),
            c.get('inliers', 0),
            bool(c.get('can_mark_duplicate')),
            c.get('reference_recorded_at') or '', c['comparison_id'])

def create_check(session_id, document):
    validate_review(document)
    if document.get('session_id') not in (None, session_id):
        raise ValueError('Bản nháp thuộc phiên khác.')
    references = load_session_history(session_id, document)
    allrefs = list(references['references'])
    boxes = document['human_review']['boxes']
    comparisons = {box['box_id']: [] for box in boxes}
    # Compare all historical items independent of assigned type ID. Preserve
    # all historical regions for occlusion masking and audit completeness.
    groups = defaultdict(list)
    for ref in allrefs:
        groups[(ref['review_id'], ref['image_url'])].append(ref)
    devices = []
    fingerprints = {}
    current = None
    original = _load(document['image_url'], document['width'], document['height'], fingerprints)
    if boxes and allrefs:
        analysis = document['analysis']
        current = prepare_scene(original, analysis.get('comparison_markers', analysis['markers']),
                                document['human_review'].get('excluded_regions', []))
        prepare_comparison_boxes(current, boxes)
    if allrefs and boxes:
        with comparison_engine() as engine:
            features = engine.embed(current, boxes)
            for group in groups.values():
                try:
                    ref0 = group[0]
                    image = _load(ref0['image_url'], ref0['width'], ref0['height'], fingerprints)
                    old = prepare_scene(image, ref0['image_markers'], ref0['excluded_regions'])
                    old_boxes = [{'box_id': r['comparison_id'], 'bounds': r['bounds']} for r in group]
                    prepare_comparison_boxes(old, old_boxes)
                    old_features = engine.embed(old, old_boxes)
                    # Even low-quality surfaces get a local geometry comparison.
                    matches=engine.match_scenes(current, old)
                    for box in boxes:
                        for ref in group:
                            try:
                                measured = compare_regions(current, old, box, ref,
                                    features[box['box_id']], old_features[ref['comparison_id']], matches)
                                if measured['outcome'] == 'new_candidate' and ref['marker_id'] == box['marker_id']:
                                    measured['outcome'] = 'not_evaluable'
                                    measured['note'] = 'Cùng mã loại hàng, ngoại quan khác chưa đủ để xác định là kiện mới.'
                                if ref['marker_id'] != box['marker_id'] and measured['outcome'] != 'new_candidate':
                                    measured['note'] += ' Mã khác hoặc chưa rõ; nếu cùng vật, sửa mã rồi đối chiếu lại.'
                            except ValueError as exc:
                                measured = _failed(str(exc))
                            comparisons[box['box_id']].append({**_base(ref, box), **measured})
                except ValueError as exc:
                    # Missing images, unavailable models and unusable crops must never mean new.
                    for box in boxes:
                        comparisons[box['box_id']].extend({**_base(r, box), **_failed(str(exc))} for r in group)
            devices = sorted(engine.devices)
    results = []
    for box in boxes:
        measured = comparisons[box['box_id']]
        measured.sort(key=_comparison_rank, reverse=True)
        complete = len(measured) == len(allrefs) and not references['history_issues']
        processing_error = not complete or any(c.get('evaluation_status') == 'comparison_error' for c in measured)
        # No history means all validated regions are new, even if their rectangles overlap.
        # Preserve conservative auto-new criteria for actual historical comparisons.
        attention = any(c['outcome'] != 'new_candidate' for c in measured)
        picked = automatic_reference(measured) if attention and not processing_error else None
        if attention and not processing_error and picked is None:
            processing_error = True  # No finite comparison scores: technical failure.
        recorded_exists = any(c.get('reference_instance_id') for c in measured)
        manual_zero_allowed = bool(recorded_exists and not processing_error and picked
                                   and picked.get('reference_state') in ('recorded','recorded_unlinked'))
        if processing_error:
            reason = 'Không đọc đủ lịch sử hoặc lỗi xử lý ảnh; cần đối chiếu lại.'
        elif picked:
            reason = ('Độ tương đồng thấp hoặc vùng nhìn thấy hạn chế. Đây là ảnh gần nhất, cần xác nhận.'
                      if picked['weak_evidence'] else 'Có ngoại quan tương đồng với kiện trước.')
        else:
            reason = 'Chưa có ảnh trước trong phiên.' if not measured else 'Đã xét ngoại quan toàn bộ ảnh trước; đủ điều kiện đề xuất mới.'
        attention = attention or processing_error
        results.append({'box_id': box['box_id'], 'marker_id': box['marker_id'],
            'bounds': box['bounds'], 'comparisons': measured, 'automatic_reference': picked,
            'decision_state': 'error' if processing_error else 'suspected' if picked else 'new',
            'manual_zero_allowed': manual_zero_allowed,
            'occlusion': surface_metadata(current,box) if current is not None else {'relations': [], 'foreground_filtered': False},
            'requires_human_decision': attention, 'default_decision': 'pending' if attention else 'new',
            'history_complete': complete,
            'decision_reason': reason})
    report = {
        'check_id': uuid4().hex, 'session_id': session_id,
        'review_id': document['review_id'], 'review_revision': document['revision'],
        'review_fingerprint': review_fingerprint(document),
        'reference_receipts': references['reference_receipts'],
        'image_url': document['image_url'], 'image_width': document['width'], 'image_height': document['height'],
        'checked_at': datetime.now(timezone.utc).isoformat(),
        'comparison_version': ENGINE_VERSION + ':appearance-first-v5',
        'history_heads': references['history_heads'], 'history_issues': references['history_issues'],
        'image_fingerprints': fingerprints,
        'capture_count': references['capture_count'], 'reference_image_count': len(groups),
        'image_policy': 'one_representative_per_capture',
        'reference_count': len(allrefs), 'reference_receipt_count': references['receipt_count'],
        'recorded_instance_count': references.get('recorded_instance_count', len({r['instance_id'] for r in allrefs if r.get('instance_id')})),
        'thresholds': {'low': LOW_SIM, 'high': HIGH_SIM},
        'model_id': MODEL_ID, 'devices_used': devices,
        'matching_policy': 'original_and_masked_full_scene_then_region_endpoint_filter',
        'appearance_policy': 'exclusive_visible_rectangle_original_and_marker_masked',
        'results': results, 'inventory_modified': False,
        'note': 'Tự chọn mới khi đủ điều kiện; nghi trùng hoặc chưa rõ cần giám sát. Không tự gộp kiện.'}
    save_check(report)
    return report

def current_reference_heads(connection, session_id):

    return [{'review_id': r['review_id'], 'revision': r['review_revision']}

            for r in connection.execute("""

                SELECT review_id, review_revision FROM inventory_review_receipts

                WHERE session_id = ? ORDER BY recorded_at, review_id

            """, (session_id,)).fetchall()]

def validate_decisions(connection, session_id, document, check_id, decisions):

    report = load_check(check_id)

    if report.get('session_id') != session_id or report.get('review_id') != document['review_id']:

        raise ValueError('Lượt đối chiếu thuộc bản nháp hoặc phiên khác.')

    if report.get('review_fingerprint') != review_fingerprint(document):

        raise ValueError('Bản nháp đã đổi sau khi đối chiếu. Hãy đối chiếu lại.')

    heads = current_reference_heads(connection, session_id)
    if report.get('reference_receipts') != heads:

        raise ValueError('Phiên đã ghi thêm thùng sau lần đối chiếu. Hãy đối chiếu lại.')

    if report.get('comparison_version') != ENGINE_VERSION + ':appearance-first-v5':

        raise ValueError('Quy tắc đối chiếu đã đổi. Hãy đối chiếu lại.')

    if report.get('history_heads') != draft_history(session_id, document, [r['review_id'] for r in heads])[1]:

        raise ValueError('Lịch sử bản nháp đã đổi. Hãy đối chiếu lại.')

    verify_image_fingerprints(report)

    by_box = {r['box_id']: r for r in report['results']}

    if not isinstance(decisions, list) or len(decisions) != len(by_box):

        raise ValueError('Cần quyết định cho từng thùng trước khi ghi.')

    checked = {}

    used_old = set()

    for decision in decisions:

        if not isinstance(decision, dict):

            raise ValueError('Quyết định thùng không hợp lệ.')

        box_id = decision.get('box_id')

        kind = decision.get('decision')

        ref_id = decision.get('reference_instance_id')

        if box_id not in by_box or box_id in checked or kind not in ('new', 'duplicate'):

            raise ValueError('Quyết định thùng thiếu, lặp hoặc chưa hoàn tất.')

        selected = by_box[box_id].get('automatic_reference') or {}
        candidates = {selected['reference_instance_id']} if selected.get('can_mark_duplicate') else set()

        if by_box[box_id].get('decision_state') not in ('new','suspected'):
            raise ValueError('Đối chiếu chưa hoàn tất do lỗi xử lý. Hãy kiểm tra lại.')

        if kind == 'duplicate':

            state = by_box[box_id].get('decision_state')
            if ref_id is None:
                # Explicit human exclusion, never invent an inventory instance link.
                if state != 'suspected' or candidates or not by_box[box_id].get('manual_zero_allowed'):
                    raise ValueError('Chỉ được xác nhận trùng thủ công khi cần kiểm tra.')
            else:
                if ref_id not in candidates or ref_id in used_old:
                    raise ValueError('Thùng đối chiếu không hợp lệ hoặc được dùng hai lần.')
                used_old.add(ref_id)

        elif ref_id is not None:

            raise ValueError('Thùng mới không được gán với thùng cũ.')

        note = decision.get('note', '')

        if not isinstance(note, str) or len(note) > 500:

            raise ValueError('Ghi chú đối chiếu không hợp lệ.')

        if kind == 'new' and by_box[box_id]['requires_human_decision'] and not note.strip():

            raise ValueError('Ảnh cần kiểm tra: ghi lý do xác nhận đây là kiện mới.')

        if kind == 'duplicate' and not note.strip():

            raise ValueError('Ghi lý do xác nhận là cùng thùng đã ghi.')

        checked[box_id] = {'box_id': box_id, 'decision': kind,

                           'reference_instance_id': ref_id if kind == 'duplicate' else None,

                           'note': note.strip(), 'manual_unlinked': kind == 'duplicate' and ref_id is None}

    # Distinct regions in one frame cannot account for more duplicates than
    # physical instances already counted in the session, even without links.
    limit = report.get('recorded_instance_count')
    if type(limit) is not int or limit < 0:
        raise ValueError('Thiếu số kiện đã ghi; hãy đối chiếu lại.')
    if sum(d['decision'] == 'duplicate' for d in checked.values()) > limit:
        raise ValueError('Số vùng xác nhận trùng vượt số kiện đã ghi trong phiên.')

    if set(checked) != set(by_box):

        raise ValueError('Còn thùng chưa quyết định.')

    return report, [checked[box['box_id']] for box in document['human_review']['boxes']]
