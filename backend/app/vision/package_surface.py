"""CPU-only surface and prompt-family evidence; no model loading or inventory writes.

GrabCut is a fallible foreground estimate. Uncertain estimates never delete a
proposal and never supply evidence for automatically counting a new unit.
"""
import math
import cv2
import numpy as np


def _rect(bounds, width, height):
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
        raise ValueError('Vùng vật không hợp lệ.')
    if not all(type(v) in (int, float) and math.isfinite(v) for v in bounds):
        raise ValueError('Tọa độ vùng vật không hợp lệ.')
    x1, y1, x2, y2 = bounds
    if not 0 <= x1 < x2 <= width or not 0 <= y1 < y2 <= height:
        raise ValueError('Vùng vật nằm ngoài ảnh.')
    return [math.floor(x1), math.floor(y1), math.ceil(x2), math.ceil(y2)]


def _intersection(a, b):
    return max(0, min(a[2], b[2])-max(a[0], b[0])) * max(0, min(a[3], b[3])-max(a[1], b[1]))


def _area(a):
    return (a[2]-a[0])*(a[3]-a[1])


def marker_rects(markers, padded=True):
    result = []
    for m in markers:
        p = np.asarray(m.get('corners'), dtype=float)
        if p.shape != (4, 2) or not np.isfinite(p).all():
            raise ValueError('Tọa độ marker không hợp lệ.')
        x1, y1 = p.min(axis=0); x2, y2 = p.max(axis=0)
        pad = max(8., .20*max(x2-x1, y2-y1)) if padded else 0.
        result.append([x1-pad, y1-pad, x2+pad, y2+pad])
    return result


def filter_prompt_proposals(rows, markers=(), diagnostics=None):
    """Keep primary candidates; require independent family support in expansion.

    Prompt confidence is not object identity. A marker protects uncertain units;
    two units with the same marker ID are never merged by this policy.
    """
    diagnostics = diagnostics if diagnostics is not None else []
    rects = marker_rects(markers, padded=False)
    kept = []
    for row in rows:
        box, score, family = row['bounds'], row['score'], row['family']
        if family not in ('primary', 'box', 'bag', 'container'):
            raise ValueError('Nhóm đề xuất không hợp lệ.')
        if not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError('Điểm đề xuất không hợp lệ.')
        supported = any(_intersection(box, mr) >= .80*_area(mr) for mr in rects)
        votes = set()
        for other in rows:
            inter = _intersection(box, other['bounds'])
            union = _area(box)+_area(other['bounds'])-inter
            if union > 0 and inter/union >= .50 and other['score'] >= .30:
                votes.add(other['family'])
        accept = family == 'primary' or supported or 'primary' in votes or len(votes) >= 2
        diagnostics.append({'prompt_consensus': 'kept' if accept else 'rejected',
                            'family': family, 'bounds': list(box), 'score': score,
                            'supporting_families': sorted(votes), 'marker_protected': supported})
        if accept:
            kept.append(row)
    return kept


def smooth_full_frame_background(frame, bounds, markers=()):
    """Detect illumination-only full-frame proposals, not arbitrary plain crops."""
    h, w = frame.shape[:2]
    box = _rect(bounds, w, h)
    if markers or _area(box) < .90*w*h:
        return None
    edge = .015
    touching = sum((box[0] <= edge*w, box[1] <= edge*h,
                    box[2] >= (1-edge)*w, box[3] >= (1-edge)*h))
    if touching < 3:
        return None
    x1,y1,x2,y2 = box
    roi = frame[y1:y2,x1:x2]
    scale = min(1., 96/max(roi.shape[:2]))
    small = cv2.resize(roi,(max(8,round(roi.shape[1]*scale)),
                            max(8,round(roi.shape[0]*scale))),interpolation=cv2.INTER_AREA)
    sh,sw = small.shape[:2]
    y,x = np.mgrid[-1:1:complex(sh),-1:1:complex(sw)]
    design = np.stack((np.ones(sh*sw),x.ravel(),y.ravel(),(x*x).ravel(),
                       (x*y).ravel(),(y*y).ravel()),axis=1)
    colors = small.reshape(-1,3).astype(np.float64)
    fit = np.linalg.lstsq(design,colors,rcond=None)[0]
    residual = float(np.percentile(np.linalg.norm(colors-design@fit,axis=1),95))
    return {'residual_p95': round(residual,3), 'empty': residual < 12}


def _foreground_seeds(interior, palette):
    """Equivalent to minimum Euclidean distance >25 for integer LAB samples."""
    if not interior.size:
        return np.zeros(interior.shape[:2],dtype=bool)
    # LAB values come from cv2.cvtColor(uint8); squared integer sums are exact.
    active=np.ones(interior.shape[:2],dtype=bool)
    # Only the interior is ever used by the old seed rule.
    for color in palette:
        delta=interior-color
        squared=delta[:,:,0]**2+delta[:,:,1]**2+delta[:,:,2]**2
        active &= squared>625
        if not active.any():break
    return active


def surface_evidence(frame, bounds, markers=()):
    """Return a crop-sized mask and compact diagnostics, with uncertainty explicit."""
    h, w = frame.shape[:2]
    box = _rect(bounds, w, h)
    x1, y1, x2, y2 = box
    bh, bw = y2-y1, x2-x1
    fallback = np.full((bh, bw), 255, np.uint8)
    result = {'bounds': box, 'mask': fallback, 'reliable': False,
              'empty': False, 'marker_only': False, 'reason': 'uncertain'}
    if min(bh, bw) < 24:
        return result
    smooth = smooth_full_frame_background(frame, box, markers)
    if smooth is not None:
        result['illumination_residual_p95'] = smooth['residual_p95']
        if smooth['empty']:
            result.update(empty=True,reason='smooth_full_frame_background')
            return result
    margin = max(12, round(max(bh, bw)*.10))
    l, t, r, b = max(0,x1-margin),max(0,y1-margin),min(w,x2+margin),min(h,y2+margin)
    roi = frame[t:b,l:r]
    scale = min(1., 224/max(roi.shape[:2]))
    sw, sh = max(8,round((r-l)*scale)),max(8,round((b-t)*scale))
    small = cv2.resize(roi,(sw,sh),interpolation=cv2.INTER_AREA)
    a,c = max(1,round((x1-l)*sw/(r-l))),min(sw-1,round((x2-l)*sw/(r-l)))
    z,d = max(1,round((y1-t)*sh/(b-t))),min(sh-1,round((y2-t)*sh/(b-t)))
    if a>=c or z>=d:
        return result
    gc = np.zeros((sh,sw),np.uint8)
    gc[z:d,a:c] = cv2.GC_PR_FGD
    lab = cv2.cvtColor(small,cv2.COLOR_BGR2LAB).astype(np.float32)
    outside=np.ones((sh,sw),bool);outside[z:d,a:c]=False
    bg=lab[outside]
    # Use several observed border colors, so a wall/table transition is not
    # mistaken for a package merely because it differs from the median background.
    edge=max(1,round(min(sh,sw)*.04))
    border=np.concatenate((lab[:edge].reshape(-1,3),lab[-edge:].reshape(-1,3),
                           lab[:,:edge].reshape(-1,3),lab[:,-edge:].reshape(-1,3)))
    _,indices=np.unique(np.round(border/12).astype(np.int16),axis=0,return_index=True)
    if len(indices)>48:indices=indices[np.linspace(0,len(indices)-1,48).astype(int)]
    seeds=np.zeros((sh,sw),bool)
    px,py=max(2,round((c-a)*.15)),max(2,round((d-z)*.15))
    if a+px<c-px and z+py<d-py:
        seeds[z+py:d-py,a+px:c-px]=_foreground_seeds(lab[z+py:d-py,a+px:c-px],border[indices])
    for mr in marker_rects(markers):
        ml,mt=max(0,math.floor((mr[0]-l)*sw/(r-l))),max(0,math.floor((mr[1]-t)*sh/(b-t)))
        mrgt,mb=min(sw,math.ceil((mr[2]-l)*sw/(r-l))),min(sh,math.ceil((mr[3]-t)*sh/(b-t)))
        if ml<mrgt and mt<mb:seeds[mt:mb,ml:mrgt]=False
    seed_count=int(np.count_nonzero(seeds))
    if seed_count>=12:gc[seeds]=cv2.GC_FGD
    try:
        cv2.setRNGSeed(123)
        cv2.grabCut(small,gc,None,np.zeros((1,65),np.float64),
                    np.zeros((1,65),np.float64),2,cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return result
    fg = ((gc==cv2.GC_FGD)|(gc==cv2.GC_PR_FGD)).astype(np.uint8)
    n,labels,stats,_ = cv2.connectedComponentsWithStats(fg,8)
    keep = [i for i in range(1,n) if stats[i,cv2.CC_STAT_AREA]>=max(12,.01*(d-z)*(c-a))]
    lut=np.zeros(n,np.uint8);lut[keep]=255
    clean=lut[labels]
    full = cv2.resize(clean,(r-l,b-t),interpolation=cv2.INTER_NEAREST)
    mask = full[y1-t:y2-t,x1-l:x2-l].copy()
    fraction = float(np.count_nonzero(mask)/mask.size)
    result['foreground_fraction'] = round(fraction,4)
    # Empty is strong negative evidence only if both segmentation and pixel
    # contrast agree. Failure/poor contrast alone must not hide an unlabeled unit.
    interior=lab[z:d,a:c].reshape(-1,3)
    contrast=float(np.linalg.norm(np.median(interior,axis=0)-np.median(bg,axis=0)))
    spread=float(np.percentile(np.linalg.norm(interior-np.median(interior,axis=0),axis=1),90))
    result.update(background_contrast=round(contrast,3),interior_spread=round(spread,3))
    if fraction < .01 and contrast < 10 and spread < 20:
        result.update(empty=True,reason='flat_background')
        return result
    without = mask.copy()
    for mr in marker_rects(markers):
        left,top=max(x1,math.floor(mr[0])),max(y1,math.floor(mr[1]))
        right,bottom=min(x2,math.ceil(mr[2])),min(y2,math.ceil(mr[3]))
        if left<right and top<bottom:
            without[top-y1:bottom-y1,left-x1:right-x1]=0
    count=int(np.count_nonzero(mask));surface=int(np.count_nonzero(without))
    if count>=100 and surface/max(1,count)<.12 and seed_count<12:
        result.update(marker_only=True,reason='foreground_is_label_only')
        return result
    xs=np.flatnonzero(np.any(mask,axis=0));ys=np.flatnonzero(np.any(mask,axis=1))
    if not len(xs):
        return result
    extent_x=(int(xs[-1])-int(xs[0])+1)/bw
    extent_y=(int(ys[-1])-int(ys[0])+1)/bh
    result['extent']=[round(extent_x,4),round(extent_y,4)]
    # Partial surfaces or merged components remain uncertain. In particular,
    # a loose label must not be extended into an invented package.
    reliable=(.18<=fraction<=.985 and min(extent_x,extent_y)>=.60
              and surface>=100 and len(keep)==1 and contrast>=10)
    if reliable:
        result.update(mask=mask,reliable=True,reason='foreground_supported')
    return result


def _mask_iou(a,b):
    ar,br=a['bounds'],b['bounds']
    l,t,r,bt=max(ar[0],br[0]),max(ar[1],br[1]),min(ar[2],br[2]),min(ar[3],br[3])
    if l>=r or t>=bt:return 0.
    ma=a['mask'][t-ar[1]:bt-ar[1],l-ar[0]:r-ar[0]]>0
    mb=b['mask'][t-br[1]:bt-br[1],l-br[0]:r-br[0]]>0
    inter=int(np.count_nonzero(ma&mb))
    union=np.count_nonzero(a['mask'])+np.count_nonzero(b['mask'])-inter
    return inter/max(1,union)


def refine_proposals(frame, proposals, markers, diagnostics=None):
    """Keep uncertain unlabeled units; suppress only corroborated artifacts."""
    diagnostics=diagnostics if diagnostics is not None else []
    rows=[]
    rects=marker_rects(markers)
    h,w=frame.shape[:2]
    for bounds,score in proposals:
        box=_rect(bounds,w,h)
        if not math.isfinite(float(score)) or not 0<=float(score)<=1:
            raise ValueError('Điểm đề xuất vùng không hợp lệ.')
        support=frozenset(i for i,m in enumerate(rects) if _intersection(box,m)>=.80*_area(m))
        rows.append({'bounds':box,'score':float(score),'support':support})
    rows.sort(key=lambda p:(-p['score'],-_area(p['bounds']),p['bounds']))
    unique=[]
    for row in rows:
        duplicate=False
        for old in unique:
            inter=_intersection(row['bounds'],old['bounds'])
            union=_area(row['bounds'])+_area(old['bounds'])-inter
            if inter/max(1,union)>=.85 and row['support']==old['support']:
                duplicate=True;break
        if duplicate:
            diagnostics.append({'surface_filter':'near_identical_proposal','bounds':row['bounds']})
        else:unique.append(row)
    kept=[]
    for row in unique:
        evidence=surface_evidence(frame,row['bounds'],markers)
        row['surface']=evidence
        diag={k:v for k,v in evidence.items() if k!='mask'}
        if evidence['empty'] or evidence['marker_only']:
            diagnostics.append({'surface_filter':'rejected','score':row['score'],**diag})
            continue
        # Identical object silhouettes can be proposed under different names.
        # Never merge by marker ID: distinct units can carry the same type ID.
        duplicate=next((old for old in kept if evidence['reliable']
            and old['surface']['reliable'] and row['support']==old['support']
            and _mask_iou(evidence,old['surface'])>=.85),None)
        if duplicate:
            diagnostics.append({'surface_filter':'same_silhouette','bounds':row['bounds']})
            continue
        diagnostics.append({'surface_filter':'kept','score':row['score'],**diag})
        kept.append(row)
    return [(r['bounds'],r['score']) for r in kept]
