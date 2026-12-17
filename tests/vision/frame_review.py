"""Offline-only deferral of an ambiguous full-scene proposal."""
from audit_summary import area


def envelope(bounds, markers, width, height):
    if markers or len(bounds) < 2 or width <= 0 or height <= 0:
        return None
    index = max(range(len(bounds)), key=lambda i: area(bounds[i]))
    outer = bounds[index]
    if area(outer) < .80 * width * height:
        return None
    x, y, r, b = outer
    if not (0 <= x < r <= width and 0 <= y < b <= height):
        return None
    for j, box in enumerate(bounds):
        if j == index:
            continue
        left, top, right, bottom = box
        if not (left < right and top < bottom and area(box) <= .25 * area(outer)
                and left >= x + .03 * width and right <= r - .03 * width
                and top >= y + .03 * height and bottom <= b - .03 * height):
            return None
    return index


def defer(result):
    boxes = result['boxes']
    if result.get('detection_error') or any(b['status'] != 'unresolved' for b in boxes):
        return result
    index = envelope([b['bounds'] for b in boxes], result['markers'], result['width'], result['height'])
    if index is None:
        return result
    outer = boxes[index]
    review = dict(region_id='frame-'+outer['box_id'], bounds=outer['bounds'], reason='near_full_frame')
    summary = dict(result['summary'], detected_boxes=len(boxes)-1, unresolved_boxes=len(boxes)-1)
    return dict(result, boxes=boxes[:index]+boxes[index+1:], summary=summary,
                scene_review=[*result.get('scene_review', []), review], requires_attention=True,
                warnings=[*result['warnings'], 'Kiểm tra riêng khung gần phủ kín ảnh.'])


def analyze_frame(frame):
    import experimental_detector
    return defer(experimental_detector.analyze_frame(frame))
