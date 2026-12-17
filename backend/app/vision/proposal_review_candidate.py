"""Candidate postprocessing; a failure can always fall back to V5 proposals."""
from time import perf_counter

import numpy as np
from .proposal_review_policy import area, intersection, partition, recover, recover_nested_raw

PROMPTS = (
    'an object. a product. a handheld device. a package.',
    'a separate object. an item. a device. a package.',
)


def boundary_supported(frame, bounds):
    l,t,r,b=bounds
    delta=max(2,round(.025*min(r-l,b-t)))
    h,w=frame.shape[:2]
    if l-delta<0 or t-delta<0 or r+delta>=w or b+delta>=h:
        return False
    xs=np.linspace(l+.15*(r-l),r-.15*(r-l),25).astype(int)
    ys=np.linspace(t+.15*(b-t),b-.15*(b-t),25).astype(int)

    def fraction(sides):
        values=[]
        for one,two in sides:
            diff=frame[one].astype(float)-frame[two].astype(float)
            values.append(float(np.mean(np.linalg.norm(diff,axis=1)>=32)))
        return max(values)

    return (fraction([((t+delta,xs),(t-delta,xs)),((b-delta,xs),(b+delta,xs))])>=.40
            and fraction([((ys,l+delta),(ys,l-delta)),((ys,r-delta),(ys,r+delta))])>=.40)


def nested_boundary_supported(frame, inner, outer):
    """Evidence of a distinct boundary inside an overlapping region, not depth."""
    h,w=frame.shape[:2]
    pad=max(3,min(20,round(.035*min(inner[2]-inner[0],inner[3]-inner[1]))))
    for axis in (0,1):
        other=1-axis
        along=np.linspace(inner[other]+.15*(inner[other+2]-inner[other]),
                          inner[other+2]-.15*(inner[other+2]-inner[other]),35).astype(int)
        if along.min()<0 or along.max()>=(h if axis==0 else w):continue
        for edge in (inner[axis],inner[axis+2]):
            if not outer[axis]+2*pad<edge<outer[axis+2]-2*pad:continue
            if edge-2*pad<0 or edge+2*pad>=(w if axis==0 else h):continue
            def sample(offset):
                return (frame[along,edge+offset] if axis==0 else frame[edge+offset,along]).astype(np.float32)
            left,right=sample(-pad),sample(pad)
            across=np.linalg.norm(left-right,axis=1)
            within=np.maximum(np.linalg.norm(sample(-2*pad)-left,axis=1),
                              np.linalg.norm(sample(2*pad)-right,axis=1))
            if np.mean((across>=32)&(across>=within+15))>=.75:
                return True
    return False


def _contains_points(bounds, points):
    x1,y1,x2,y2=bounds
    return bool(((points[:,0] >= x1) & (points[:,0] <= x2) &
                 (points[:,1] >= y1) & (points[:,1] <= y2)).all())


def _border_strip_pair(frame, proposals, evidence):
    """Look for complementary wall/floor strips rather than single long goods."""
    h,w=frame.shape[:2]
    if len(proposals)!=2 or min(h,w)<100:
        return []
    (a,_),(b,_)=sorted(proposals,key=lambda p:p[0][1])
    if not all(q[0]<=.02*w and q[2]>=.98*w and .35*h<=q[3]-q[1]<=.65*h for q in (a,b)):
        return []
    if not (a[1]<=.02*h and b[3]>=.98*h and abs(a[3]-b[1])<=.05*h):
        return []
    ea,eb=evidence.get(tuple(a),{}),evidence.get(tuple(b),{})
    if not (ea.get('reliable') is False and ea.get('foreground_fraction')==0 and
            eb.get('reliable') is True and eb.get('interior_spread',float('inf'))<=24):
        return []
    cy=round((a[3]+b[1])/2)
    pad=max(2,round(.022*h))
    xs=np.linspace(.08*w,.92*w,35).astype(int)
    weights=np.array([.114,.587,.299],dtype=np.float32)
    above=frame[cy-2*pad:cy-pad,xs]@weights
    below=frame[cy+pad:cy+2*pad,xs]@weights
    delta=np.median(above,axis=0)-np.median(below,axis=0)
    if max(float(np.mean(delta>=18)),float(np.mean(delta<=-18)))<.85:
        return []
    return [tuple(a),tuple(b)]


def _covered_marker_frame(frame, proposals, markers, evidence):
    if len(markers)!=1 or len(proposals)!=2:
        return []
    pts=np.asarray(markers[0].get('corners'),dtype=float)
    if pts.shape!=(4,2) or not np.isfinite(pts).all():
        return []
    h,w=frame.shape[:2]
    (tight,strong),(wide,weak)=sorted(proposals,key=lambda p:area(p[0]))
    if ((wide[2]-wide[0])<.90*w or (wide[3]-wide[1])<.90*h or area(wide)<.88*w*h
            or area(tight)>.65*area(wide) or intersection(tight,wide)<.98*area(tight)
            or strong-weak<.10 or not all(_contains_points(b,pts) for b in (tight,wide))):
        return []
    if (evidence.get(tuple(tight),{}).get('reliable') is not True
            or evidence.get(tuple(wide),{}).get('reliable') is not False):
        return []
    return [tuple(wide)]


def _background_residual(frame, wide, owner):
    """A surrounding region must resemble exterior background after owner removal."""
    h,w=frame.shape[:2]
    l,t,r,b=wide
    pad=max(4,round(.04*min(r-l,b-t)))
    x0,y0,x1,y1=max(0,l-pad),max(0,t-pad),min(w,r+pad),min(h,b+pad)
    # Small grid even for a 4K picture. Avoid matching the owner's own pixels.
    xs=np.linspace(x0,x1-1,64).astype(int);ys=np.linspace(y0,y1-1,64).astype(int)
    yy,xx=np.meshgrid(ys,xs,indexing='ij')
    inside=(xx>=l)&(xx<r)&(yy>=t)&(yy<b)
    a,c,d,e=owner
    owner_mask=(xx>=a-pad)&(xx<d+pad)&(yy>=c-pad)&(yy<e+pad)
    pixels=frame[yy,xx].astype(np.float32)
    ext=pixels[~inside&~owner_mask]
    residual=pixels[inside&~owner_mask]
    if len(ext)<100 or len(residual)<300:return False
    palette=ext[np.linspace(0,len(ext)-1,min(64,len(ext))).astype(int)]
    distance=np.full(len(residual),np.inf,np.float32)
    for color in palette:
        distance=np.minimum(distance,np.sum((residual-color)**2,axis=1))
    return bool(np.mean(distance<=24**2)>=.93 and np.median(distance)<=12**2)


def _nested_background_regions(frame, proposals, markers, evidence):
    """Defer rather than delete a broad region with no distinct residual surface."""
    h,w=frame.shape[:2]
    result=[]
    for wide,weak in proposals:
        if area(wide)<.08*w*h:continue
        contained=[m for m in markers if _contains_points(wide,np.asarray(m['corners']))]
        if len(contained)!=1:continue
        pts=np.asarray(contained[0]['corners'])
        owners=[tight for tight,strong in proposals
                if area(tight)<=.40*area(wide) and intersection(tight,wide)>=.98*area(tight)
                and _contains_points(tight,pts) and strong>=weak-.05
                and evidence.get(tuple(tight),{}).get('reliable') is True]
        if len(owners)==1 and not boundary_supported(frame,wide) and _background_residual(frame,wide,owners[0]):
            result.append(tuple(wide))
    return result


def _relative_boundary(frame, box):
    """Two orthogonal edges must exceed local noise, even in low light."""
    l,t,r,b=box;h,w=frame.shape[:2]
    pad=max(2,min(12,round(.025*min(r-l,b-t))))
    if l-2*pad<0 or t-2*pad<0 or r+2*pad>=w or b+2*pad>=h:return False
    def axis_score(axis):
        other=1-axis
        along=np.linspace(box[other]+.18*(box[other+2]-box[other]),
                          box[other+2]-.18*(box[other+2]-box[other]),36).astype(int)
        fractions=[]
        shifts=(-2*pad,-pad,0,pad,2*pad)
        limit=w if axis==0 else h
        for base in (box[axis],box[axis+2]):
          for shift in shifts:
            edge=base+shift
            if edge-2*pad<0 or edge+2*pad>=limit:continue
            def a(off):
                return (frame[along,edge+off] if axis==0 else frame[edge+off,along]).astype(np.float32)
            left,right=a(-pad),a(pad)
            across=np.linalg.norm(left-right,axis=1)
            within=np.maximum(np.linalg.norm(a(-2*pad)-left,axis=1),np.linalg.norm(a(2*pad)-right,axis=1))
            fractions.append(float(np.mean((across>=14)&(across>=within+8)&(across>=1.5*within))))
        return max(fractions)
    return axis_score(0)>=.45 and axis_score(1)>=.45


def _background_rows_match(frame, wide, owner):
    """Test residual background continuity from the same scanline outside a box.

    This tolerates shadows and a wall/floor transition. It checks both sides
    of the owner and declines if exterior samples are insufficient.
    """
    h,w=frame.shape[:2];l,t,r,b=wide
    pad=max(3,round(.04*(r-l)))
    if l-pad<0 or r+pad>=w:return False
    ys=np.linspace(t,b-1,44).astype(int)
    xs=np.linspace(l,r-1,64).astype(int)
    data=frame[ys[:,None],xs].astype(np.float32)
    left=frame[ys[:,None],np.linspace(l-pad,l-1,8).astype(int)].astype(np.float32)
    right=frame[ys[:,None],np.linspace(r,r+pad-1,8).astype(int)].astype(np.float32)
    lm=np.median(left,axis=1);rm=np.median(right,axis=1)
    # Distinct surrounding objects or strong side-to-side differences are ambiguous.
    if np.mean(np.linalg.norm(lm-rm,axis=1)<=30)<.85:return False
    model=(lm[:,None,:]+rm[:,None,:])/2
    noise=np.median(np.linalg.norm(np.concatenate((left,right),axis=1)-model,axis=2),axis=1)
    dist=np.linalg.norm(data-model,axis=2)
    good=dist<=np.maximum(18,3*noise[:,None]+6)
    a,c,d,e=owner
    outside_owner=~((xs[None,:]>=a-pad)&(xs[None,:]<d+pad)&(ys[:,None]>=c-pad)&(ys[:,None]<e+pad))
    if outside_owner.sum()<700:return False
    # Check both sides separately; one real item on either side blocks deferral.
    sides=[outside_owner&(xs[None,:]<a-pad),outside_owner&(xs[None,:]>=d+pad)]
    return all(mask.sum()>=180 and np.mean(good[mask])>=.94 for mask in sides) and np.mean(good[outside_owner])>=.94


def _inset_background(frame, wide, owner):
    """Recognize a rectangular image-like surround with uniform exterior and
    shared wall/floor bands inside it. Never discard the region permanently."""
    h,w=frame.shape[:2];l,t,r,b=wide
    pad=max(3,round(.04*min(r-l,b-t)))
    if l-pad<0 or t-pad<0 or r+pad>=w or b+pad>=h:return False
    a,c,d,e=owner
    if min(a-l,r-d)<max(.12*(r-l),2*pad+2):return False
    ys=np.linspace(t,b-1,48).astype(int)
    xs=np.linspace(l,r-1,64).astype(int)
    # Uniform matte surrounding a whole rectangular inset, not just one edge.
    outer=np.concatenate((frame[np.full(64,t-pad),xs],frame[np.full(64,b+pad),xs],
                          frame[ys,np.full(48,l-pad)],frame[ys,np.full(48,r+pad)])).astype(np.float32)
    if np.percentile(np.linalg.norm(outer-np.median(outer,axis=0),axis=1),95)>8:return False
    left=frame[ys[:,None],np.linspace(l+pad,a-pad-1,12).astype(int)].astype(np.float32)
    right=frame[ys[:,None],np.linspace(d+pad,r-pad-1,12).astype(int)].astype(np.float32)
    lm,rm=np.median(left,axis=1),np.median(right,axis=1)
    if any(np.mean(np.linalg.norm(side-center[:,None,:],axis=2)<=30)<.93
           for side,center in ((left,lm),(right,rm))):return False
    if np.mean(np.linalg.norm(lm-rm,axis=1)<=25)<.70:return False
    # Shared horizontal transition exists on both sides, away from the matte.
    dl=np.linalg.norm(lm[2:]-lm[:-2],axis=1);dr=np.linalg.norm(rm[2:]-rm[:-2],axis=1)
    if not np.any((dl[4:-4]>=45)&(dr[4:-4]>=45)):return False
    return True


def _continuous_marker_background(frame, proposals, markers, evidence):
    """Defer only a distinct large surrounding box proven to behave as background."""
    result=[]
    for wide,weak in proposals:
        contained=[m for m in markers if _contains_points(wide,np.asarray(m['corners']))]
        if len(contained)!=1:continue
        pts=np.asarray(contained[0]['corners'])
        owners=[tight for tight,strong in proposals if area(tight)<=.55*area(wide)
                and intersection(tight,wide)>=.98*area(tight)
                and _contains_points(tight,pts) and strong>=weak-.10]
        if len(owners)!=1:continue
        tight=owners[0]
        if (evidence.get(tuple(tight),{}).get("reliable") is True or _relative_boundary(frame,tight)) and (
                (not _relative_boundary(frame,wide) and _background_rows_match(frame,wide,tight)) or
                _inset_background(frame,wide,tight)):
            result.append(tuple(wide))
    return result


def _consistent_background_texture(frame):
    """Require repeated, similarly distributed texture across all 25 tiles.

    Low-texture or mixed photos are ambiguous here: do not discard them based
    on the frame-filling geometry alone. V5 still handles smooth backgrounds.
    """
    h,w=frame.shape[:2]
    if h<320 or w<240:
        return False
    ys=np.linspace(0,h-1,320).astype(np.intp)
    xs=np.linspace(0,w-1,240).astype(np.intp)
    sample=frame[ys[:,None],xs].astype(np.float32)
    tiles=sample.reshape(5,64,5,48,3).transpose(0,2,1,3,4).reshape(25,64,48,3)
    color=np.median(tiles,axis=(1,2))
    if np.max(np.abs(color-np.median(color,axis=0)))>32:
        return False
    luma=tiles@np.array([.114,.587,.299],dtype=np.float32)
    percentiles=np.percentile(luma,[10,50,90],axis=(1,2))
    span=percentiles[2]-percentiles[0]
    energy=np.mean(np.abs(np.diff(luma,axis=2)),axis=(1,2))
    return bool(np.max(np.ptp(percentiles,axis=1))<=32 and
                np.median(span)>=55 and np.ptp(span)<=35 and
                energy.min()>=16 and energy.max()<=1.85*energy.min())


def refine_for_review(frame, proposals, markers, diagnostics, predict, surface):
    if not proposals:
        return proposals, [], set()
    start=perf_counter()
    h,w=frame.shape[:2]
    values=[tuple(bounds) for bounds,_ in proposals]
    evidence={tuple(d['bounds']):d for d in diagnostics if d.get('surface_filter')=='kept'}
    kept, scene=partition(values,w,h,bool(markers))
    reasons={b:'near_full_frame' for b in scene}
    # No extra proposals or marker can coexist with a confident empty result.
    # Keep the diagnosis, not a restore button or a review/counting entry.
    discarded=(not markers and len(scene)==1 and not kept
               and _consistent_background_texture(frame))
    if discarded:
        reasons.clear()
        diagnostics.append({'proposal_review':'discarded_empty_full_frame',
                            'bounds':list(scene[0]),'reason':'consistent_background_texture'})
    if markers:
        for b in sorted(set(_covered_marker_frame(frame,proposals,markers,evidence)) |
                        set(_nested_background_regions(frame,proposals,markers,evidence)) |
                        set(_continuous_marker_background(frame,proposals,markers,evidence))):
            reasons[b]='covered_marker_frame'
    elif not scene:
        for b in _border_strip_pair(frame,proposals,evidence):
            reasons[b]='background_strips'
    kept=[b for b in kept if b not in reasons]
    try:
        added,trace=recover(kept,w,h,predict,lambda b:boundary_supported(frame,b),
                            surface,has_markers=bool(markers),diagnostics=diagnostics,
                            nested_boundary=lambda b,a:nested_boundary_supported(frame,b,a))
    except (RuntimeError,OSError,ValueError) as error:
        # Keep a usable draft even if the additional model pass fails.
        diagnostics.append({'proposal_review':'v5_fallback','error_type':type(error).__name__})
        return proposals, [], set()
    if not markers and not added and len(kept)==1:
        raw=recover_nested_raw(kept,w,h,diagnostics,lambda b:boundary_supported(frame,b),
                               lambda b,a:nested_boundary_supported(frame,b,a))
        if raw is not None:
            b,score=raw
            added=[b]
            trace.setdefault('checked',[]).append({'bounds':b,'score':score,'surface':True,
                                                   'evidence_mode':'raw_consensus_distinct_boundary'})
    if trace:
        diagnostics.append({'proposal_review':'recovery_trace','trace':trace})
    retained=[(bounds,score) for bounds,score in proposals if tuple(bounds) in kept]
    scores = {tuple(row['bounds']): row['score'] for row in trace.get('checked', []) if row['surface']}
    retained.extend((list(b),scores[b]) for b in added)
    pending=[{'region_id':f'scene-review-{i}', 'bounds':list(b), 'reason':reason}
             for i,(b,reason) in enumerate(reasons.items(),1)]
    if not markers or pending:
        diagnostics.append({'proposal_review':'completed', 'deferred_scene_count':len(pending),
                            'added_for_review':len(added), 'extra_model_calls':len(trace.get('views',[])),
                            'cpu_and_inference_ms':round(1000*(perf_counter()-start),1)})
    return retained, pending, set(added)
