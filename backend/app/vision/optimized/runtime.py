"""Production entry points. The detector baseline remains available on restart."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import logging
import os
from time import perf_counter
import cv2

from . import markers, regions

LOG = logging.getLogger(__name__)
ENABLED = os.environ.get('WAREHOUSE_AI_MODE', 'optimized') == 'optimized'
_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix='inventory-aruco')
_OPTIONAL_ERRORS = (cv2.error, ValueError, RuntimeError, MemoryError, OSError, ImportError)


def preload_capture():
    if not ENABLED or os.environ.get('WAREHOUSE_AI_PRELOAD') == '0':
        return
    started = perf_counter()
    try:
        from . import detector
        detector.warm_capture()
        LOG.info('Capture model ready in %.2fs', perf_counter() - started)
    except Exception:
        # A missing local snapshot must not block startup or disable normal on-demand loading.
        LOG.warning('Capture preload unavailable, will use on-demand initialization', exc_info=True)


def flag_isolated(frame, result):
    if len(result['boxes']) != 1 or len(result['markers']) != 1:
        return result
    box, marker = result['boxes'][0], result['markers'][0]
    if (box['status'] != 'proposed' or marker['suggested_box_id'] != box['box_id']
            or not markers.flat_label(frame, box['bounds'], marker['corners'])):
        return result
    note = 'Vùng trắng chứa mã nhỏ. Xác nhận đây là kiện hàng trước khi ghi.'
    updated = dict(box, status='proposed_with_warning', warnings=[*box['warnings'], note])
    return dict(result, boxes=[updated], requires_attention=True, warnings=[*result['warnings'], note],
                summary=dict(result['summary'], clear_proposals=0, warning_proposals=1))


def analyze_frame(frame, *, refine_review=True):
    if not ENABLED or not refine_review:
        from .. import box_analysis
        return box_analysis.analyze_frame(frame, refine_review=refine_review)
    from . import detector
    job = _POOL.submit(markers.read_extra, frame)
    try:
        original = detector.analyze_frame(frame)
    except Exception:
        job.cancel()
        raise
    result = original
    failed = []
    if original.get('detection_error'):
        job.cancel()
        return original
    try:
        result = markers.supplement(original, job.result())
        result = markers.review_labels(frame, result)
        result = flag_isolated(frame, regions.defer_full(result))
        result = regions.canonical_regions(regions.defer(frame, result))
    except _OPTIONAL_ERRORS:
        LOG.exception('Optional marker or region analysis unavailable')
        result = original
        failed.append('codes')
    polygons = {}
    if len(result['boxes']) > 1:
        try:
            from . import preview
            if preview.overlapping(result['boxes']):
                polygons = preview.preview(frame, result, preview.verified_model())
        except _OPTIONAL_ERRORS:
            LOG.exception('Outline unavailable, retaining rectangular regions')
            failed.append('polygon')
    return dict(result, review_polygons=polygons, optional_fallback=failed,
                comparison_markers=original['markers'], analysis_version='optimized-v1')


@contextmanager
def comparison_engine():
    from ...comparison import visual_similarity as vs
    with vs.comparison_engine() as engine:
        if not ENABLED or not engine.torch.cuda.is_available():
            yield engine
            return
        from .features import GalleryEngine
        cached = GalleryEngine(engine)
        try:
            yield cached
        finally:
            if cached.local is not None:
                cached.local.backbone.clear()
