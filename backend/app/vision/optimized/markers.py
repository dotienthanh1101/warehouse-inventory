'''Supplemental ArUco readings only after initial proposals are fixed.'''
from collections import Counter
from copy import deepcopy

import cv2
import numpy as np
from ..proposal_review_policy import area

def parameters():
    settings = cv2.aruco.DetectorParameters()
    settings.minMarkerPerimeterRate = .02
    return settings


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


def read_extra(frame):
    params = parameters()
    params.maxErroneousBitsInBorderRate = 0.
    params.perspectiveRemovePixelPerCell = 8
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    corners, ids, _ = cv2.aruco.ArucoDetector(dictionary,params).detectMarkers(
        cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY))
    if ids is None:
        return []
    return [(int(code),corner.reshape(4,2)) for code,corner in zip(ids.flatten(),corners,strict=True)]


def flat_label(frame, bounds, points):
    x,y,r,b = map(round,bounds)
    w,h = r-x,b-y
    if min(w,h)<80 or x<0 or y<0 or r>frame.shape[1] or b>frame.shape[0]:
        return False
    pts = np.float32(points)
    if (np.max(np.ptp(pts,axis=0))>.08*min(w,h) or
            not np.all((pts>[x+.25*w,y+.25*h]) & (pts<[r-.25*w,b-.25*h]))):
        return False
    core = frame[y+h//5:b-h//5,x+w//5:r-w//5]
    middle = np.median(core.reshape(-1,3),axis=0)
    if middle.min()<200 or np.ptp(middle)>20:
        return False
    return float(np.mean(np.max(np.abs(core.astype(np.float32)-middle),axis=2)<12))>.94


def review_labels(frame, result):
    """Only defer a flat inner box with one shared marker. Preserve the original review data."""
    if (result.get('detection_error') or len(result['markers'])!=1 or
            len(result['boxes'])!=2 or result.get('scene_review')):
        return result
    marker = result['markers'][0]
    if marker['suggested_box_id'] is not None or any(
            b['status']!='unresolved' or b['marker_ids'] or b['suggested_marker_id'] is not None
            for b in result['boxes']):
        return result
    inner,outer = sorted(result['boxes'],key=lambda box:area(box['bounds']))
    x,y,r,b = outer['bounds']
    l,t,u,v = inner['bounds']
    if not (x<l<u<r and y<t<v<b and
            area(inner['bounds'])<.5*area(outer['bounds']) and
            flat_label(frame,inner['bounds'],marker['corners'])):
        return result
    out = deepcopy(result)
    note = 'Có thể là nhãn trắng hoặc kiện lồng nhau. Kiểm tra cả hai khung và xác nhận mã.'
    owner = deepcopy(outer)
    owner['warnings'].append(note)
    mid = marker['marker_id']
    owner.update(marker_ids=[mid],suggested_marker_id=mid,status='proposed_with_warning')
    out['markers'][0].update(suggested_box_id=owner['box_id'],status='assigned_with_warning')
    out['markers'][0]['warnings'].append(note)
    out.update(boxes=[owner],requires_attention=True,
               scene_review=[dict(region_id='flat-'+inner['box_id'],bounds=list(inner['bounds']),
                                  reason='covered_marker_frame')])
    out['warnings'].append(note)
    out['summary'].update(detected_boxes=1,unresolved_boxes=0,warning_proposals=1,
                          clear_proposals=0,proposed_counts_by_marker_id={mid:1})
    return out
