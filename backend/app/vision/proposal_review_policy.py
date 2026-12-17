"""Trial-only proposal policy. Predictions never use annotations."""
from math import isfinite


def area(b):
    return max(0, b[2]-b[0])*max(0, b[3]-b[1])


def intersection(a, b):
    return area((max(a[0], b[0]), max(a[1], b[1]),
                 min(a[2], b[2]), min(a[3], b[3])))


def iou(a, b):
    inter = intersection(a, b)
    return inter/max(1, area(a)+area(b)-inter)


def full_scene(b, w, h):
    x, y, r, t = b
    return (area(b) >= .94*w*h and x <= .02*w and r >= .98*w
            and y <= .02*h and t >= .98*h)


def partition(rows, w, h, has_markers):
    # Keep doubtful scene boxes separately for manual recovery (e.g. close-ups).
    kept, review = [], []
    for box in rows:
        (review if not has_markers and full_scene(box, w, h) else kept).append(box)
    return kept, review


def focus_views(anchors, w, h):
    local = [b for b in anchors if .06*w*h <= area(b) <= .60*w*h]
    if not local:
        return []
    x,y,r,t = max(local, key=area)
    px, py = round(.20*(r-x)), round(.20*(t-y))
    crop = (max(0,x-px), max(0,y-py), min(w,r+px), min(h,t+py))
    return [(0,0,w,h),crop] if area(crop) <= .88*w*h else []


def project(crop, predictions, threshold):
    l,t,r,b = crop
    margin = max(2, round(.01*min(r-l,b-t)))
    rows = []
    for box, score in predictions:
        if len(box)!=4 or not all(isfinite(v) for v in (*box,score)) or not threshold<=score<=1:
            continue
        x,y,u,v=box
        # Repeated evidence should not be an artifact of a crop boundary.
        if not margin<=x<u<=r-l-margin or not margin<=y<v<=b-t-margin:
            continue
        rows.append((tuple(map(round,(x+l,y+t,u+l,v+t))),score))
    return sorted(rows,key=lambda row:-row[1])[:20]


def suppression_evidence(anchors, diagnostics):
    """Find separate, multi-prompt V5 proposals suppressed by a retained box."""
    rows = [(d['bounds'], d['score'], d['family']) for d in diagnostics
            if d.get('prompt_consensus') == 'kept']
    elite = []
    for b, score, family in rows:
        if score < .32 or any(iou(b, a) >= .72 for a in anchors):
            continue
        for a in anchors:
            if not .50 < iou(b, a) < .70:
                continue
            # Link the retained, rounded final box back to a stronger raw box.
            if not any(s > score and iou(parent, a) >= .95 and iou(parent, b) > .50
                       for parent, s, _ in rows):
                continue
            families = sorted({f for other, s, f in rows
                               if s >= .32 and iou(b, other) >= .80})
            if len(families) >= 2:
                elite.append({'bounds': b, 'families': families, 'score': score})
                break
    return elite


def recover(anchors, w, h, predict, boundary, surface, has_markers=False, *, diagnostics=(), nested_boundary=None):
    """Up to three distinct manual suggestions from two bounded model calls."""
    witnesses=suppression_evidence(anchors, diagnostics)
    if not witnesses:
        return [], {}
    # Every two-view candidate must have IoU >= .80 with a witness and
    # area <= .85 * area of a retained anchor. Since IoU <= min(A,B)/max(A,B),
    # its area must also be >= .80 * witness area. If these intervals do not
    # intersect for ANY anchor/witness, both model calls cannot yield a valid
    # candidate. The raw recovery path below has an even stricter area cap.
    max_anchor_area=max((area(a) for a in anchors),default=0)
    raw_possible=any(len(witness['families'])>=3 and witness['score']>=.42
                     and area(tuple(map(round,witness['bounds'])))<=.82*max_anchor_area
                     for witness in witnesses)
    if not raw_possible and all(.80*area(witness['bounds']) > .85*max_anchor_area+1
                               for witness in witnesses):
        return [], {'views':[], 'checked':[], 'v5_suppression_evidence':witnesses,
                    'skip_reason':'infeasible_witness_area'}
    views=focus_views(anchors,w,h)
    if not views:
        return [], {}
    first=project(views[0],predict(views[0],0),.30)
    # Every recovered box from the two-view branch requires support in BOTH
    # projected views. If the first is empty, a second forward cannot add a
    # candidate. The independent raw/nested fallback below must still run.
    second=project(views[1],predict(views[1],1),.30) if first else []
    if not first:
        views=views[:1]
    traces=[]
    added=[]
    for c,score in sorted(first+second,key=lambda row:-row[1]):
        agreeing=any(iou(c,b)>=.60 for b,_ in first) and any(iou(c,b)>=.60 for b,_ in second)
        support=max(anchors,key=lambda a:intersection(c,a),default=None)
        if any(iou(c, b) >= .50 or intersection(c,b) >= .85*min(area(c),area(b)) for b in added):
            continue
        if not agreeing or support is None or area(c)<.015*w*h or full_scene(c,w,h):
            continue
        ratio=area(c)/max(1,area(support))
        if not .18<=ratio<=.85 or intersection(c,support)<.45*area(c):
            continue
        if any(iou(c,b)>=.62 or intersection(c,b)>=.9*area(b) for b in anchors):
            continue
        if not any(iou(c,witness['bounds']) >= .80 for witness in witnesses):
            continue
        edge=boundary(c)
        desc={'bounds':c,'score':round(score,4),'boundary':edge,'surface':False}
        traces.append(desc)
        if edge and surface(c):
            desc['surface']=True
            added.append(c)
            if len(added) >= 3:
                break
    # A front unit may be lost in both probes when the rear unit acts as one
    # contiguous silhouette. Use original multi-family support and a distinct
    # internal boundary; retain only as manual review. No additional AI call.
    if nested_boundary is not None and len(added)<3:
        for witness in sorted(witnesses,key=lambda row:-row['score']):
            if len(witness['families'])<3 or witness['score']<.42:
                continue
            c=tuple(map(round,witness['bounds']))
            support=max(anchors,key=lambda a:intersection(c,a),default=None)
            if support is None or area(c)<.015*w*h or full_scene(c,w,h):
                continue
            ratio=area(c)/max(1,area(support))
            if not .50<=ratio<=.82 or intersection(c,support)<.92*area(c):
                continue
            if any(iou(c,b)>=.72 for b in anchors) or any(iou(c,b)>=.50 for b in added):
                continue
            if boundary(c) and nested_boundary(c,support):
                added.append(c)
                traces.append({'bounds':c,'score':round(witness['score'],4),'boundary':True,
                               'surface':True,'evidence_mode':'nested_visible_boundary_manual'})
                if len(added)>=3:break
    return added, {'views':views,'full':first,'focus':second,'checked':traces,'v5_suppression_evidence':witnesses}


def recover_nested_raw(anchors, w, h, diagnostics, boundary, nested_boundary):
    """Recover one distinct nested unit from existing proposals without new inference.

    The original NMS-parent linkage is not required: rounding and foreground
    refinement may change the retained parent. Independent prompt votes and
    real image boundaries remain mandatory. Only used on markerless single
    anchors; the result must be reviewed manually.
    """
    if len(anchors)!=1:
        return None
    anchor=anchors[0]
    if not .06*w*h<=area(anchor)<=.60*w*h:
        return None
    rows=[(d['bounds'],d['score'],d['family']) for d in diagnostics
          if d.get('prompt_consensus') in ('kept','rejected')
          and d.get('family') in ('primary','box','bag','container')]
    candidates=[]
    for raw,score,family in rows:
        if score<.38:
            continue
        c=tuple(map(round,raw))
        if not (0<=c[0]<c[2]<=w and 0<=c[1]<c[3]<=h):
            continue
        ratio=area(c)/max(1,area(anchor))
        if not .40<=ratio<=.85 or intersection(c,anchor)<.90*area(c) or iou(c,anchor)>=.72:
            continue
        votes={f for b,s,f in rows if s>=.30 and iou(c,b)>=.78}
        if len(votes)<2 or ('primary' not in votes and len(votes)<3):
            continue
        candidates.append((c,score,len(votes)))
    for c,score,votes in sorted(candidates,key=lambda x:(-x[2],-x[1],x[0]))[:12]:
        if boundary(c) and nested_boundary(c,anchor):
            return c,score
    return None
