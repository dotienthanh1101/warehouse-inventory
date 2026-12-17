"""Review an unsupported enclosing frame without changing ownership or counting."""
import cv2
import numpy as np


def envelope(frame,boxes):
    if len(boxes)!=2:
        return None
    def area(box):
        x,y,r,b = box['bounds']
        return (r-x)*(b-y)
    outer,inner = sorted(boxes,key=area,reverse=True)
    x,y,r,b = outer['bounds']
    l,t,u,v = inner['bounds']
    w,h = r-x,b-y
    if not (0<=x<l<u<r<=frame.shape[1] and 0<=y<t<v<b<=frame.shape[0]):
        return None
    if (min(u-l,v-t)<64 or min(l-x,r-u)<.07*w or min(t-y,b-v)<.07*h
            or not .2<=area(inner)/area(outer)<=.55):
        return None
    gray = cv2.cvtColor(frame[y:b,x:r],cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray,(5,5),1),30,85)
    def sides(a):
        dh,dw = (n//10 for n in a.shape)
        return np.array([cv2.countNonZero(s)/s.size for s in
                         (a[:dh],a[-dh:],a[:,:dw],a[:,-dw:])])
    border = sides(edges)
    support = sides(edges[t-y:v-y,l-x:u-x])
    if (border.max()<=.015 and np.median(support)>=.015
            and np.median(support)>2*np.median(border)):
        return outer
    return None


def defer(frame,result):
    boxes = result['boxes']
    if (result.get('detection_error') or result['markers'] or result.get('scene_review')
            or any(b['status']!='unresolved' or b.get('marker_ids') for b in boxes)):
        return result
    outer = envelope(frame,boxes)
    if outer is None:
        return result
    review = dict(region_id='scene-review-1',bounds=outer['bounds'],reason='weak_outer_boundary')
    warnings = [w for w in result['warnings'] if w!='Có 2 vùng đơn vị hàng cần kiểm tra.']
    warnings.append('Kiểm tra vùng kiện và khung ngoài có đường biên yếu trước khi ghi.')
    return dict(result,boxes=[b for b in boxes if b is not outer],scene_review=[review],
                requires_attention=True,warnings=warnings,
                review_polygons={k:v for k,v in result.get('review_polygons',{}).items()
                                 if k!=outer['box_id']},
                summary=dict(result['summary'],detected_boxes=1,unresolved_boxes=1))


class Candidate:
    def __init__(self,base):
        self.base = base

    def analyze_frame(self,frame):
        result = defer(frame,self.base.analyze_frame(frame))
        return canonical_regions(result)


def canonical_regions(result):
    """Preserve existing scene IDs. Assign valid unique IDs to new review suggestions."""
    regions = result.get('scene_review',[])
    if not regions:
        return result
    used = {r['region_id'] for r in regions}
    next_id = 1
    updated = []
    for region in regions:
        if region['region_id'].startswith(('flat-','frame-')):
            while f'scene-review-{next_id}' in used:
                next_id += 1
            region = dict(region,region_id=f'scene-review-{next_id}')
            used.add(region['region_id'])
        updated.append(region)
    return dict(result,scene_review=updated)


def review_reference(first,current,codes):
    """Optional secondary review suggestion. A type code cannot prove identity."""
    if first is None or current is None or codes.count(current)!=1:
        return first
    return codes.index(current)
