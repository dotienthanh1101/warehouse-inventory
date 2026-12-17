"""Conservative silhouette proposals for review only, without changing comparison masks."""
import cv2
import numpy as np
from polygon_regions import rect,region_from_mask
from polygon_demo import validate_rings


def outline(frame,bounds,markers=()):
    x,y,r,b = rect(bounds,frame.shape)
    w,h = r-x,b-y
    if min(w,h)<48:
        return None
    pad = max(6,round(min(w,h)*.08))
    left,top = max(0,x-pad),max(0,y-pad)
    roi = frame[top:b+pad,left:r+pad]
    gray = cv2.cvtColor(roi,cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray,(5,5),1),24,72)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(7,7))
    # Estimate foreground against the rim outside the detector box. The hull
    # must still align with visible image edges before it can be suggested.
    scale = min(1.,160/max(roi.shape[:2]))
    small = cv2.resize(roi,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
    box = tuple(round(v*scale) for v in (x-left,y-top,w,h))
    if min(box[2:])<12 or box[2]*box[3]>=.95*small.shape[0]*small.shape[1]:
        return None
    seed = np.zeros(small.shape[:2],np.uint8)
    cv2.grabCut(small,seed,box,None,None,2,cv2.GC_INIT_WITH_RECT)
    fg = cv2.resize(seed & 1,gray.shape[::-1],interpolation=cv2.INTER_NEAREST)
    contours,_ = cv2.findContours(fg,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    near = cv2.dilate(edges,kernel,iterations=max(1,round(.005*min(w,h))))
    best = None
    for contour in contours:
        if cv2.contourArea(contour)<.40*w*h:
            continue
        hull = cv2.convexHull(contour)
        polygon = cv2.approxPolyDP(hull,.009*cv2.arcLength(hull,True),True)
        if not 4<=len(polygon)<=9 or not .55*w*h<=cv2.contourArea(polygon)<=.94*w*h:
            continue
        u,v,m,n = cv2.boundingRect(polygon)
        if (max(abs(u+left-x),abs(u+left+m-r))>.08*w or
                max(abs(v+top-y),abs(v+top+n-b))>.08*h):
            continue
        line = np.zeros_like(gray)
        cv2.polylines(line,[polygon],True,1)
        support = cv2.countNonZero(near & line)/cv2.countNonZero(line)
        if support<.85:
            continue
        if best is None or support>best[0]:
            best = support,polygon+np.int32([left,top])
    if best is None:
        return None
    mask = np.zeros(frame.shape[:2],np.uint8)
    cv2.fillConvexPoly(mask,best[1],1)
    result = region_from_mask(bounds,mask,best[0],markers)
    if not result['polygon']:
        return None
    try:
        validate_rings(result['polygon'])
    except ValueError:
        return None
    return dict(result,score_kind='edge_support')


class EdgePreview:
    def __init__(self,model):
        self.model = model

    def predict(self,frame,boxes,markers=()):
        regions = self.model.predict(frame,boxes,markers)
        for i,region in enumerate(regions):
            if region.get('fallback')=='confidence':
                regions[i] = outline(frame,region['bounds'],markers) or region
        return regions
