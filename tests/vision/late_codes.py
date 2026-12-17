"""Offline supplemental marker suggestions. Never change regions or existing assignments."""
from collections import Counter
from copy import deepcopy

import cv2
import numpy as np

from small_code_trial import parameters


def read(frame):
    settings = parameters()
    settings.maxErroneousBitsInBorderRate = 0.
    detector = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250),settings)
    corners,ids,_ = detector.detectMarkers(cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY))
    if ids is None:
        return []
    return [(int(code),points.reshape(4,2)) for code,points in zip(ids.flatten(),corners,strict=True)]


def overlap(a,b):
    return cv2.intersectConvexConvex(cv2.convexHull(np.float32(a)),cv2.convexHull(np.float32(b)))[0]>0


def rectangle(bounds):
    x,y,r,b = bounds
    return [[x,y],[r,y],[r,b],[x,b]]


def supplement(result, readings):
    if result.get('detection_error') or not readings:
        return result
    existing = [marker['corners'] for marker in result['markers']]
    new = [(mid,np.float32(points)) for mid,points in readings
           if not any(overlap(points,old) for old in existing)]
    if not new:
        return result
    out = deepcopy(result)
    boxes = out['boxes']
    note = 'Mã đọc bổ sung. Xác nhận vị trí và mã trước khi ghi.'
    owners = []
    for _,points in new:
        owners.append([i for i,box in enumerate(boxes) if overlap(points,rectangle(box['bounds']))])
    for (mid,points),touching in zip(new,owners,strict=True):
        marker = dict(detection_id='extra-'+str(len(out['markers'])+1),marker_id=mid,
                      corners=points.tolist(),suggested_box_id=None,status='unassigned',warnings=[note])
        out['markers'].append(marker)
        if len(touching)!=1:
            continue
        i = touching[0]
        box = boxes[i]
        x,y,r,b = box['bounds']
        if (box['status']!='unresolved' or box['marker_ids'] or box['suggested_marker_id'] is not None
                or sum(i in group for group in owners)!=1
                or any(overlap(old,rectangle(box['bounds'])) for old in existing)
                or any(overlap(points,rectangle(rev['bounds'])) for rev in out.get('scene_review',[]))
                or not np.all((points>[x,y]) & (points<[r,b]))):
            continue
        box.update(marker_ids=[mid],suggested_marker_id=mid,status='proposed_with_warning')
        box['warnings'].append(note)
        marker.update(suggested_box_id=box['box_id'],status='assigned_with_warning')
    out['warnings'].append(note)
    out['requires_attention'] = True
    out['summary'].update(detected_markers=len(out['markers']),
        warning_proposals=sum(b['status']=='proposed_with_warning' for b in boxes),
        unresolved_boxes=sum(b['status']=='unresolved' for b in boxes),
        proposed_counts_by_marker_id=dict(Counter(b['suggested_marker_id'] for b in boxes
                                                    if b['suggested_marker_id'] is not None)))
    return out


def analyze_frame(frame):
    import experimental_detector
    result = experimental_detector.analyze_frame(frame)
    return supplement(result,read(frame))
