"""Offline release candidate. No production imports from this module."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

import cv2

import frame_review
import late_codes
import parallel_codes
from polygon_demo import validate_rings

MODEL_DIR = Path(__file__).resolve().parents[2]/'docs/test_reports/polygon_light_623a10020b'
MODEL_HASH = {'mask.safetensors':'1ee9cfcd8de942e2ecdd69de7cdc864468c6e52861e25411d8a949313b6de7df',
              'config.json':'9fe62ea93328d2ff4932ef6daf43ac86ad886b719f66d9768580a32653fd7b0a'}


def verified_model():
    from polygon_light import LightSegmenter
    for name,digest in MODEL_HASH.items():
        if sha256((MODEL_DIR/name).read_bytes()).hexdigest()!=digest:
            raise ValueError('Unexpected local segmentation weights')
    return LightSegmenter(MODEL_DIR)


def overlapping(boxes):
    selected = set()
    for j,box in enumerate(boxes):
        x,y,r,b = box['bounds']
        for i in range(j):
            l,t,u,v = boxes[i]['bounds']
            if min(r,u)>max(x,l) and min(b,v)>max(y,t):
                selected.update((i,j))
    return sorted(selected)


def preview(frame,result,model):
    boxes = result['boxes']
    indices = overlapping(boxes)
    if not indices or result.get('detection_error'):
        return {}
    regions = model.predict(frame,[boxes[i]['bounds'] for i in indices],result['markers'])
    valid = {}
    for i,region in zip(indices,regions,strict=True):
        if not region['polygon'] or region['bounds']!=boxes[i]['bounds']:
            continue
        try:
            validate_rings(region['polygon'])
        except ValueError:
            continue
        valid[boxes[i]['box_id']] = region['polygon']
    return valid


def flag_isolated(frame,result):
    # A plain white label can be a white parcel. Keep the box, require review.
    if len(result['boxes'])!=1 or len(result['markers'])!=1:
        return result
    box = result['boxes'][0]
    marker = result['markers'][0]
    if (box['status']!='proposed' or marker['suggested_box_id']!=box['box_id'] or
            not parallel_codes.flat_label(frame,box['bounds'],marker['corners'])):
        return result
    note = 'Vùng trắng chứa mã nhỏ. Xác nhận đây là kiện hàng trước khi ghi.'
    updated = dict(box,status='proposed_with_warning',warnings=[*box['warnings'],note])
    return dict(result,boxes=[updated],requires_attention=True,warnings=[*result['warnings'],note],
                summary=dict(result['summary'],clear_proposals=0,warning_proposals=1))


class Candidate:
    def __init__(self,detector,model,pool):
        self.detector = detector
        self.model = model
        self.pool = pool

    def analyze_frame(self,frame):
        # Supplementary reads must never change the original comparison mask.
        job = self.pool.submit(parallel_codes.read_extra,frame)
        try:
            original = self.detector.analyze_frame(frame)
        except Exception:
            job.cancel()
            raise
        result = original
        fallback = []
        try:
            supplemental = job.result()
        except (cv2.error,ValueError,RuntimeError,MemoryError):
            supplemental = []
            fallback.append('codes')
        if not original.get('detection_error'):
            result = late_codes.supplement(original,supplemental)
            result = parallel_codes.review_labels(frame,result)
            result = flag_isolated(frame,frame_review.defer(result))
        try:
            polygons = preview(frame,result,self.model)
        except (cv2.error,ValueError,RuntimeError,MemoryError):
            polygons = {}
            fallback.append('polygon')
        return dict(result,review_polygons=polygons,
                    comparison_markers=original['markers'],optional_fallback=fallback)


@contextmanager
def candidate():
    import experimental_detector
    model = verified_model()
    with ThreadPoolExecutor(max_workers=1,thread_name_prefix='supplementary-aruco') as pool:
        yield Candidate(experimental_detector,model,pool)
