"""Offline box-prompted segmentation. Coordinates are image pixels. No runtime imports."""
from hashlib import sha256
import math
from pathlib import Path
import cv2
import numpy as np

WEIGHTS = Path(__file__).resolve().parents[2]/'docs/test_reports/slimsam_79c09c1'
HASHES = {
    'model.safetensors':'b0ee221e3d33935807a820c157fec81a537b3b9979edc88b148a8dae8bbdd5d2',
    'config.json':'75baa88a4780233d7a1d5525b702ab9552938d383f65f658d20e6c345d3f7eeb',
    'preprocessor_config.json':'225545a743c654e3c495ec6f545a0eaba57c8ba3fbbd8483b3cb1c0fc58db517',
}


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


class Segmenter:
    def __init__(self):
        import torch
        from transformers import SamModel,SamProcessor
        for name,expected in HASHES.items():
            if sha256((WEIGHTS/name).read_bytes()).hexdigest()!=expected:
                raise ValueError('Unexpected model file '+name)
        self.processor = SamProcessor.from_pretrained(WEIGHTS,local_files_only=True)
        self.model = SamModel.from_pretrained(WEIGHTS,local_files_only=True,use_safetensors=True).eval().cuda()
        self.torch = torch

    def predict(self,frame,boxes,markers=()):
        if not boxes:
            return []
        for box in boxes:
            rect(box,frame.shape)
        torch = self.torch
        h,w = frame.shape[:2]
        with torch.inference_mode(),torch.autocast('cuda',dtype=torch.float16):
            inputs = self.processor(images=cv2.cvtColor(frame,cv2.COLOR_BGR2RGB),
                                    input_boxes=[boxes],return_tensors='pt')
            rh,rw = inputs['reshaped_input_sizes'][0].tolist()
            embedding = self.model.get_image_embeddings(inputs['pixel_values'].cuda())
            regions = []
            for chunk in inputs['input_boxes'].cuda().split(8,dim=1):
                result = self.model(image_embeddings=embedding,input_boxes=chunk,multimask_output=False)
                scores = result.iou_scores[0,:,0].float().cpu().tolist()
                raw = result.pred_masks[0,:,0].float().cpu().numpy()
                for score,logits in zip(scores,raw,strict=True):
                    large = cv2.resize(logits,(1024,1024))[:rh,:rw]
                    mask = cv2.resize(large,(w,h))
                    regions.append(region_from_mask(boxes[len(regions)],mask,score,markers))
            return regions
