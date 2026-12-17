"""Optional CPU contour for a clearly separated, nearly uniform foreground surface."""
import cv2
import numpy as np
from polygon_regions import rect,region_from_mask
from polygon_demo import validate_rings


def planar(frame,bounds,markers=()):
    x,y,r,b = rect(bounds,frame.shape)
    roi = frame[y:b,x:r]
    h,w = roi.shape[:2]
    if min(w,h)<32:
        return None
    # Estimate a dominant colour from a bounded sample, then require a single,
    # nearly convex component spanning the box. A background ring fails solidity.
    sample = cv2.resize(roi,(32,32),interpolation=cv2.INTER_AREA).reshape(-1,3)
    center = np.median(sample,axis=0)
    if np.ptp(center)<24:
        return None
    # A solid surface extending outside this box can be the foreground occluder
    # seen through the wrong prompt. Keep its contour only on the complete box.
    pad = max(2,round(.015*min(w,h)))
    strips = [frame[max(0,y-pad):y,x:r],frame[b:b+pad,x:r],
              frame[y:b,max(0,x-pad):x],frame[y:b,r:r+pad]]
    if any(s.size and cv2.countNonZero(cv2.inRange(s,center-16,center+16))>.10*s.shape[0]*s.shape[1]
           for s in strips):
        return None
    within = cv2.inRange(roi,center-16,center+16)
    n = cv2.countNonZero(within)
    if not .55*w*h <= n <= .98*w*h:
        return None
    contours,_ = cv2.findContours(within,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    contour = max(contours,key=cv2.contourArea)
    hull = cv2.convexHull(contour)
    area = cv2.contourArea(hull)
    l,t,u,v = cv2.boundingRect(hull)
    if u<.96*w or v<.96*h or area<.55*w*h or cv2.contourArea(contour)<.96*area:
        return None
    surface = np.zeros((h,w),np.uint8)
    cv2.fillConvexPoly(surface,hull,1)
    if cv2.countNonZero(surface & within)<.96*cv2.countNonZero(surface):
        return None
    # Reject boundaries that do not actually separate foreground and context.
    outer = cv2.dilate(surface,np.ones((7,7),np.uint8))>surface
    if outer.sum()<32 or np.mean(np.max(np.abs(roi[outer]-center),axis=1)>30)<.8:
        return None
    raw = np.zeros(frame.shape[:2],np.uint8)
    raw[y:b,x:r] = surface
    result = region_from_mask(bounds,raw,1.,markers)
    if not result['polygon']:
        return None
    try:
        validate_rings(result['polygon'])
    except ValueError:
        return None
    result.update(score=None,score_kind='geometric_checks')
    return result


class Hybrid:
    def __init__(self,model):
        self.model = model

    def predict(self,frame,boxes,markers=()):
        regions = [planar(frame,b,markers) for b in boxes]
        pending = [i for i,region in enumerate(regions) if region is None]
        for i,r in zip(pending,self.model.predict(frame,[boxes[i] for i in pending],markers),strict=True):
            if r['polygon']:
                try:
                    validate_rings(r['polygon'])
                except ValueError:
                    r = dict(r,polygon=[],fallback='topology')
            regions[i] = r
        return regions
