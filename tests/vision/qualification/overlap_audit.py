"""Evaluate real, adjacent parcel masks separately from simulated occluders."""
from collections import Counter
import json
from uuid import uuid4
from surface_audit import (torch,cv2,np,Hybrid,combined_candidate,pair,ZipFile,sha256,
                           parcel_probe,bench,visible_region)


def guarded(target,others,shape):
    """Only trim a validated polygon with other polygons, never a whole box."""
    mask = bench.raster(target,shape)
    if not target.get('polygon'):
        return mask
    trimmed = mask.copy()
    for other in others:
        if other.get('polygon'):
            occupied = bench.raster(other,shape)
            core = cv2.erode(occupied,np.ones((5,5),np.uint8))
            trimmed[core>0] = 0
    return trimmed if trimmed.sum()>=.95*mask.sum() else mask


def measure(frame,truth,boxes,matches,model,*,regions=None):
    masks = []
    for shape in truth:
        mask = np.zeros(frame.shape[:2],np.uint8)
        cv2.fillPoly(mask,[shape],1)
        masks.append(mask)
    total = np.sum(masks,axis=0,dtype=np.int32)
    if regions is None:
        regions = model.predict(frame,boxes)
    for i,j in matches:
        region = regions[j]
        box = bench.raster(dict(bounds=boxes[j]),frame.shape)
        other = (total>masks[i]) & (masks[i]==0)
        cross = int((other & box).sum())
        if cross<.01*box.sum() or not cross:
            continue
        others = regions[:j]+regions[j+1:]
        variants = dict(rectangle=box,polygon=bench.raster(region,frame.shape),
                        subtract=visible_region(region,others,frame.shape),
                        guarded=guarded(region,others,frame.shape))
        row = {}
        for name,view in variants.items():
            hit = int((view & masks[i]).sum())
            row[name] = dict(hit=hit,foreign=int((view & other).sum()),
                iou=hit/int((view | masks[i]).sum()),empty=int(not hit))
        yield row


def summarize(rows):
    if not rows:
        return {}
    out = {}
    for key in rows[0]:
        totals = sum((Counter(row[key]) for row in rows),Counter())
        out[key] = dict(count=len(rows),iou=totals['iou']/len(rows),empty=totals['empty'],
            kept=totals['hit']/sum(r['rectangle']['hit'] for r in rows),
            removed=1-totals['foreign']/sum(r['rectangle']['foreign'] for r in rows),
            worse=sum(r[key]['iou']<r['rectangle']['iou'] for r in rows))
    return out


def main():
    torch.set_num_threads(1)
    cv2.setNumThreads(1)
    model = Hybrid(combined_candidate.verified_model())
    path = pair.REPORTS/'package-seg.zip'
    if sha256(path.read_bytes()).hexdigest()!=parcel_probe.ARCHIVE:
        raise ValueError('Archive changed')
    recorded = {}
    for line in (pair.REPORTS/'polygon_30cd6b4724/rows.jsonl').read_bytes().splitlines():
        row = json.loads(line)
        if row['group']=='detector':
            recorded[row['sha256']] = row
    results = {}
    counts = Counter()
    with ZipFile(path) as z:
        for name,_ in parcel_probe.splits(z)['test']:
            raw = z.read(name)
            digest = sha256(raw).hexdigest()
            frame = cv2.imdecode(np.frombuffer(raw,np.uint8),1)
            truth = bench.labels(z,name,frame.shape)
            bounds = []
            for contour in truth:
                x,y,w,h = cv2.boundingRect(contour)
                bounds.append([x,y,x+w,y+h])
            counts.update(images=1,objects=len(truth))
            rows = list(measure(frame,truth,bounds,[(i,i) for i in range(len(bounds))],model))
            results[digest] = dict(annotated=rows)
            if digest in recorded:
                old = recorded.pop(digest)
                boxes = [r['bounds'] for r in old['regions']]
                results[digest]['detector'] = list(measure(frame,truth,boxes,old['matches'],model))
                counts.update(detected_images=1,matched=len(old['matches']))
    if recorded or counts['detected_images']!=40:
        raise ValueError('Incomplete detector data')
    summary = {g:summarize([row for item in results.values() for row in item.get(g,[])])
               for g in ('annotated','detector')}
    output = pair.REPORTS/('overlap_'+uuid4().hex[:10]+'.json')
    output.write_text(json.dumps(dict(counts=counts,summary=summary,images=results),allow_nan=False))
    print(output,counts,summary)


if __name__=='__main__':
    main()
