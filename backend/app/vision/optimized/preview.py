'''Lightweight contour previews. They never replace comparison or inventory bounds.'''
import json
import math
from itertools import combinations
from pathlib import Path
from hashlib import sha256
from functools import lru_cache
import cv2
import numpy as np
import torch
from torch import nn
from safetensors.torch import load_file

def rect(bounds, shape):
    h,w = shape[:2]
    x,y,r,b = bounds
    if not (0<=x<r<=w and 0<=y<b<=h):
        raise ValueError('Invalid original bounds')
    return math.floor(x),math.floor(y),math.ceil(r),math.ceil(b)


def raster(region,shape):
    x,y,r,b = rect(region['bounds'],shape)
    mask = np.zeros(shape[:2],np.uint8)
    rings = region.get('polygon',[])
    if not rings:
        mask[y:b,x:r] = 1
    else:
        contours = []
        for ring in rings:
            pts = np.asarray(ring)
            if (pts.ndim!=2 or pts.shape[1]!=2 or len(pts)<3 or not np.isfinite(pts).all()
                    or not np.all((pts>=[x,y]) & (pts<[r,b]))):
                raise ValueError('Invalid polygon')
            contours.append(np.floor(pts).astype(np.int32))
        cv2.drawContours(mask,contours,-1,1,cv2.FILLED)
    return mask


def region_from_mask(bounds,raw,score,markers=()):
    x,y,r,b = rect(bounds,raw.shape)
    base = dict(bounds=list(bounds),polygon=[],score=round(score,5) if math.isfinite(score) else None)
    def fallback(reason):
        return dict(base,fallback=reason)
    if not math.isfinite(score) or score<.85:
        return fallback('confidence')
    local = (raw[y:b,x:r]>0).astype(np.uint8)
    if min(local.shape)<16 or local.mean()<.55:
        return fallback('insufficient_area')
    contours,_ = cv2.findContours(local,cv2.RETR_LIST,cv2.CHAIN_APPROX_SIMPLE)
    if not contours or len(contours)>24:
        return fallback('fragmented')
    rings = []
    for contour in contours:
        approx = cv2.approxPolyDP(contour,max(.7,.002*cv2.arcLength(contour,True)),True)
        if len(approx)>=3 and cv2.contourArea(approx)>0:
            rings.append((approx[:,0,:]+[x,y]).tolist())
    if not rings or sum(map(len,rings))>320:
        return fallback('complexity')
    region = dict(base,polygon=rings,fallback=None)
    mask = raster(region,raw.shape)
    small = mask[y:b,x:r]
    if np.count_nonzero(local & small)<.98*np.count_nonzero(local | small):
        return fallback('simplification')
    for marker in markers:
        points = np.float32(marker['corners'])
        if np.all((points>=[x,y]) & (points<[r,b])) and not covers(mask,points):
            return fallback('marker')
    return region


def covers(mask,points):
    pts = np.asarray(points,dtype=np.float32)
    if pts.shape!=(4,2) or not np.isfinite(pts).all():
        return False
    if np.any(pts<0) or np.any(pts>=[mask.shape[1],mask.shape[0]]):
        return False
    pts = np.floor(pts).astype(np.int32)
    x,y,w,h = cv2.boundingRect(pts)
    if min(w,h)<2:
        return False
    footprint = np.zeros((h,w),np.uint8)
    cv2.fillConvexPoly(footprint,pts-[x,y],1)
    return np.count_nonzero(footprint & mask[y:y+h,x:x+w])>=.95*footprint.sum()


def validate_rings(rings):
    if not isinstance(rings,list) or len(rings)>24 or sum(map(len,rings))>320:
        raise ValueError('Excessive complexity')
    edges = []
    for ring in rings:
        if (len(ring)<3 or any(len(p)!=2 or any(type(n) is not int for n in p) for p in ring)
                or len({tuple(p) for p in ring})!=len(ring)):
            raise ValueError('Invalid vertices')
        if not sum(p[0]*q[1]-p[1]*q[0] for p,q in zip(ring,ring[1:]+ring[:1])):
            raise ValueError('Zero area')
        edges.extend(zip(ring,ring[1:]+ring[:1]))

    def orientation(a,b,c):
        return (b[0]-a[0])*(c[1]-a[1])-(c[0]-a[0])*(b[1]-a[1])

    for (a,b),(c,d) in combinations(edges,2):
        if a is c or a is d or b is c or b is d:
            continue
        if any(max(a[k],b[k])<min(c[k],d[k]) or max(c[k],d[k])<min(a[k],b[k]) for k in (0,1)):
            continue
        if (orientation(a,b,c)*orientation(a,b,d)<=0 and orientation(c,d,a)*orientation(c,d,b)<=0):
            raise ValueError('Crossing edges')


SIZE = 32
AXIS = np.linspace(-1,1,SIZE,dtype=np.float32)
POSITION = np.stack(np.meshgrid(AXIS,AXIS),axis=0)


def network():
    return nn.Sequential(nn.Conv2d(8,16,3,padding=1),nn.BatchNorm2d(16),nn.ReLU(),
                         nn.Conv2d(16,16,3,dilation=2,padding=2),nn.BatchNorm2d(16),nn.ReLU(),
                         nn.Conv2d(16,16,3,dilation=4,padding=4),nn.BatchNorm2d(16),nn.ReLU(),
                         nn.Conv2d(16,8,3,dilation=2,padding=2),nn.ReLU(),nn.Conv2d(8,1,1))


def crop(frame,box):
    x,y,r,b = rect(box,frame.shape)
    image = cv2.resize(frame[y:b,x:r],(SIZE,SIZE),interpolation=cv2.INTER_AREA)
    raw = image.transpose(2,0,1).astype(np.float32)/128.-1
    center = raw[:,10:22,10:22].mean((1,2),keepdims=True)
    return np.concatenate((raw,raw-center,POSITION))


class LightSegmenter:
    def __init__(self,folder):
        config = json.loads((folder/'config.json').read_bytes())
        self.threshold = config['selected']['threshold']
        self.net = network()
        self.net.load_state_dict(load_file(str(folder/'mask.safetensors')))
        self.net.eval()

    @torch.inference_mode()
    def predict(self,frame,boxes,markers=()):
        if not boxes:
            return []
        x = torch.from_numpy(np.stack([crop(frame,b) for b in boxes]))
        scores = self.net(x)[:,0].sigmoid().numpy()
        result = []
        for bounds,score in zip(boxes,scores,strict=True):
            l,t,r,b = rect(bounds,frame.shape)
            mask = np.zeros(frame.shape[:2],np.uint8)
            mask[t:b,l:r] = cv2.resize(score,(r-l,b-t))>=self.threshold
            # Mean certainty of foreground/background classification; not a SAM IoU estimate.
            confidence = float(np.maximum(score,1-score).mean())
            out = region_from_mask(bounds,mask,confidence,markers)
            out['score_kind'] = 'mean_pixel_confidence'
            result.append(out)
        return result


MODEL_DIR = Path(__file__).resolve().parent/'weights'
MODEL_HASH = {'mask.safetensors':'1ee9cfcd8de942e2ecdd69de7cdc864468c6e52861e25411d8a949313b6de7df',
              'config.json':'9fe62ea93328d2ff4932ef6daf43ac86ad886b719f66d9768580a32653fd7b0a'}


@lru_cache(maxsize=1)
def verified_model():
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
