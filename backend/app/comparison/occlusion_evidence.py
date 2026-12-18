"""Bounded, CPU-only evidence for overlapping rectangles.

The result is a visual hint, never a depth measurement or a physical identity.
For distinct reviewed boxes, an enclosed item owns its visible pixels.
"""
import math
import numpy as np

MAX_PAIRS = 32
MAX_FILTERS = 16
MAX_SIDE = 160


def overlap(a, b):
    x1,y1,x2,y2 = max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])
    return (x1,y1,x2,y2) if x2>x1 and y2>y1 else None


def _boundary_score(image,a,b,valid):
    """Compare across a's boundaries strictly inside b, away from corners."""
    h,w=image.shape[:2]
    pad=max(2,min(12,round(min(a[2]-a[0],a[3]-a[1])*.025)))
    scores=[]
    for axis in (0,1):
        other=1-axis
        lo=max(a[other],b[other])+2*pad
        hi=min(a[other+2],b[other+2])-2*pad
        if hi-lo<max(12,4*pad): continue
        along=np.linspace(lo,hi,24).round().astype(int)
        for edge in (a[axis],a[axis+2]):
            if not b[axis]+2*pad < edge < b[axis+2]-2*pad: continue
            edge=round(edge)
            limit=w if axis==0 else h
            if edge-2*pad<0 or edge+2*pad>=limit: continue
            def samples(offset):
                cross=np.full_like(along,edge+offset)
                yy,xx=(along,cross) if axis==0 else (cross,along)
                return image[yy,xx].astype(np.float32),valid[yy,xx]>0
            i0,v0=samples(-pad); i1,v1=samples(pad)
            o0,v2=samples(-2*pad); o1,v3=samples(2*pad)
            ok=v0&v1&v2&v3
            if ok.sum()<18: continue
            across=np.linalg.norm(i0-i1,axis=1)
            within=np.maximum(np.linalg.norm(o0-i0,axis=1),np.linalg.norm(o1-i1,axis=1))
            strong=(across>=40)&(across>=within+20)
            scores.append(float(strong[ok].mean()))
    return max(scores,default=None) if scores else None


def estimate_order(image,a,b,valid):
    shared = overlap(a,b)
    if not shared: return 'none'
    if a != b:
        if shared == tuple(a): return 'a_front'
        if shared == tuple(b): return 'b_front'
    sa,sb=_boundary_score(image,a,b,valid),_boundary_score(image,b,a,valid)
    if sa is None or sb is None: return 'unknown'
    if sa>=.75 and sb<=.30 and sa-sb>=.50: return 'a_front'
    if sb>=.75 and sa<=.30 and sb-sa>=.50: return 'b_front'
    return 'unknown'


def _coarse_foreground(image, valid, a, boxes):
    """Separate colour-distinct visible surface from the surrounding ring.

    Fallback to the existing exclusive rectangle whenever the ring, contrast,
    or remaining surface is insufficient. Never make a hidden pixel visible.
    """
    h,w=image.shape[:2]
    l,t,r,b=map(int,(math.floor(a[0]),math.floor(a[1]),math.ceil(a[2]),math.ceil(a[3])))
    ww,hh=r-l,b-t
    if min(ww,hh)<24: return None
    pad=max(4,min(32,round(min(ww,hh)*.10)))
    x0,y0,x3,y3=max(0,l-pad),max(0,t-pad),min(w,r+pad),min(h,b+pad)
    # Sample bounded grids rather than copying megapixel crops.
    gy=np.linspace(y0,y3-1,min(MAX_SIDE,y3-y0)).round().astype(int)
    gx=np.linspace(x0,x3-1,min(MAX_SIDE,x3-x0)).round().astype(int)
    yy,xx=np.meshgrid(gy,gx,indexing='ij')
    usable=valid[yy,xx]>0
    in_a=(xx>=l)&(xx<r)&(yy>=t)&(yy<b)
    other=np.zeros_like(in_a)
    skipped=False
    for box in boxes:
        if tuple(box)==tuple(a) and not skipped:
            skipped=True; continue
        if not overlap((x0,y0,x3,y3),box): continue
        other |= (xx>=box[0])&(xx<box[2])&(yy>=box[1])&(yy<box[3])
    ring=image[yy,xx][usable&~in_a&~other]
    if len(ring)<48: return None
    colors=ring[np.linspace(0,len(ring)-1,min(48,len(ring))).astype(int)].astype(np.float32)
    cy=np.linspace(t,b-1,min(MAX_SIDE,hh)).round().astype(int)
    cx=np.linspace(l,r-1,min(MAX_SIDE,ww)).round().astype(int)
    yy,xx=np.meshgrid(cy,cx,indexing='ij')
    eligible=valid[yy,xx]>0
    skipped=False
    for box in boxes:
        if tuple(box)==tuple(a) and not skipped:
            skipped=True; continue
        if not overlap(a,box): continue
        eligible &= ~((xx>=box[0])&(xx<box[2])&(yy>=box[1])&(yy<box[3]))
    pixels=image[yy,xx].astype(np.float32)
    distance=np.full(eligible.shape,np.inf,np.float32)
    for color in colors:
        distance=np.minimum(distance,np.sum((pixels-color)**2,axis=2))
    foreground=eligible&(distance>=40**2)
    n=int(eligible.sum())
    if n<100 or foreground.sum()<max(100,.45*n) or foreground.sum()>.92*n:
        return None
    # Require a substantial, colour-distinct core. Sparse speckles are not a mask.
    neighbors=np.zeros_like(foreground,dtype=np.uint8)
    neighbors[1:,:]+=foreground[:-1,:];neighbors[:-1,:]+=foreground[1:,:]
    neighbors[:,1:]+=foreground[:,:-1];neighbors[:,:-1]+=foreground[:,1:]
    foreground &= neighbors>=2
    if foreground.sum()<.45*n: return None
    return foreground


def prepare_evidence(image, valid, boxes):
    rects=[tuple(b['bounds']) for b in boxes]
    profiles={}; pairs=0
    for i,a in enumerate(rects):
        for j in range(i+1,len(rects)):
            b=rects[j]
            if not overlap(a,b): continue
            if pairs>=MAX_PAIRS: break
            pairs+=1
            order=estimate_order(image,a,b,valid)
            for idx,rect,other,role in ((i,a,j,order),(j,b,i,{'a_front':'b_front','b_front':'a_front'}.get(order,order))):
                p=profiles.setdefault(rect,{'relations':[],'foreground':None,'behind':set()})
                if role == 'a_front':
                    p['behind'].add(rects[other])
                p['relations'].append({'other_box':boxes[other]['box_id'],
                    'role':{'a_front':'likely_front','b_front':'likely_behind'}.get(role,'unknown')})
        if pairs>=MAX_PAIRS: break
    for rect,p in list(profiles.items())[:MAX_FILTERS]:
        if not p['behind']:
            p['foreground']=_coarse_foreground(image,valid,rect,rects)
    return profiles


def apply_foreground(mask,profile):
    coarse=profile.get('foreground') if profile else None
    if coarse is None: return mask
    yy=np.linspace(0,coarse.shape[0]-1,mask.shape[0]).round().astype(int)
    xx=np.linspace(0,coarse.shape[1]-1,mask.shape[1]).round().astype(int)
    mask[~coarse[yy[:,None],xx]]=0
    return mask
