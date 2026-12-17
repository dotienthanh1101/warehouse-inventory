"""Offline validation of mask fallback and coverage. No identity decisions."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
from time import perf_counter
from uuid import uuid4
from zipfile import ZipFile

import cv2
import numpy as np
import torch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import combined_candidate
import paired_audit as pair
import parcel_probe
import polygon_benchmark as bench
import polygon_occlusion as occlusion
from polygon_support import visible_region
from surface import Hybrid


def fixtures(z,data):
    for i,(patch,mask) in enumerate(occlusion.examples(z,data)):
        if i>=10:
            break
        for level in range(0,100,10):
            altered = i>=5
            angle = (.31+.05*(i-5)) if altered else .47
            frame,bounds,full,front = occlusion.cover(patch,mask,level,angle if i%2 else -angle)
            if altered:
                rng = np.random.default_rng(7000+i*100+level)
                frame[front>0] = rng.integers(40,225,3)
                frame = np.clip(frame.astype(np.float32)+rng.normal(0,2,frame.shape),0,255).astype(np.uint8)
                if i%2:
                    frame,full,front = [cv2.flip(a,1) for a in (frame,full,front)]
                    x,y,r,b = bounds
                    bounds = [frame.shape[1]-r,y,frame.shape[1]-x,b]
                ok,raw = cv2.imencode('.jpg',frame,[cv2.IMWRITE_JPEG_QUALITY,85])
                if not ok:
                    raise ValueError('JPEG failure')
                frame = cv2.imdecode(raw,1)
            boxes = [bounds]
            if level:
                x,y,w,h = cv2.boundingRect(front)
                boxes.append([x,y,x+w,y+h])
            yield 'jpeg' if altered else 'standard',i,level,frame,boxes,full & (1-front),front


def evaluate(z,data,model):
    results = []
    for group,i,level,frame,boxes,target,front in fixtures(z,data):
        row = dict(group=group,item=i,level=level)
        for name,engine in [('light',model.model),('hybrid',model)]:
            start = perf_counter()
            regions = engine.predict(frame,boxes)
            visible = visible_region(regions[0],regions[1:],frame.shape)
            hit = int((visible & target).sum())
            row[name] = dict(ms=1000*(perf_counter()-start),retained=hit/int(target.sum()),
                             iou=hit/int((visible|target).sum()),leak=int((visible & front).sum()),
                             planar=sum(r.get('score_kind')=='geometric_checks' for r in regions))
        results.append(row)
    if len(results)!=100:
        raise ValueError('Missing fixtures')
    return results


def packages(z,data,model):
    pending = {}
    for line in (pair.REPORTS/'polygon_30cd6b4724/rows.jsonl').read_bytes().splitlines():
        r = json.loads(line)
        if r['group']=='detector':
            pending[r['sha256']] = r
    if len(pending)!=40:
        raise ValueError('Incorrect control size')
    results = []
    for name,_ in data[:40]:
        raw = z.read(name)
        saved = pending.pop(sha256(raw).hexdigest())
        frame = cv2.imdecode(np.frombuffer(raw,np.uint8),1)
        truth = bench.labels(z,name,frame.shape)
        boxes = [r['bounds'] for r in saved['regions']]
        start = perf_counter()
        regions = model.predict(frame,boxes)
        ms = 1000*(perf_counter()-start)
        values,reasons = bench.stats(truth,regions,frame.shape,saved['matches'])
        results.append((values,reasons,ms))
    return bench.summarize(dict(detector=results))['detector']


def main():
    torch.set_num_threads(1)
    cv2.setNumThreads(1)
    model = Hybrid(combined_candidate.verified_model())
    path = pair.REPORTS/'package-seg.zip'
    if sha256(path.read_bytes()).hexdigest()!=parcel_probe.ARCHIVE:
        raise ValueError('Wrong archive')
    with ZipFile(path) as z:
        data = sorted(parcel_probe.splits(z)['test'],key=lambda r:sha256(r[0].encode()).digest())
        control = packages(z,data,model)
        rows = evaluate(z,data,model)
    result = dict(rows=rows,detector=control)
    for group in ('standard','jpeg'):
        result[group] = {}
        for name in ('light','hybrid'):
            values = [r[name] for r in rows if r['group']==group]
            result[group][name] = dict(retained=float(np.mean([v['retained'] for v in values])),
                iou=float(np.mean([v['iou'] for v in values])),leak_cases=sum(v['leak']>0 for v in values),
                median_ms=float(np.median([v['ms'] for v in values])),planar=sum(v['planar'] for v in values))
        print(group,result[group])
    dest = pair.REPORTS/('surface_audit_'+uuid4().hex[:10]+'.json')
    with dest.open('x') as f:
        json.dump(result,f,indent=2,allow_nan=False)
    print(dest)


if __name__=='__main__':
    main()
