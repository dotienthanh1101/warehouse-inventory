"""Measure an auxiliary detector only on uncovered regions. No production integration."""
from collections import Counter, defaultdict
from copy import deepcopy
from hashlib import sha256
import json
from time import perf_counter
from uuid import uuid4

import cv2
import numpy as np
import torch
from torch import nn

import audit_summary as audit
import check_frame_review as check
import frame_replay
import paired_audit as pair
import parcel_filter
import parcel_probe as probe


def gaps(existing, proposals):
    """Require independent agreement on an anchor and avoid covered items."""
    if not any(audit.iou(a,b)>=.5 for a in existing for b in proposals):
        return []
    added = []
    for candidate in proposals:
        if all(audit.intersection(candidate,b) <= .1*min(audit.area(b),audit.area(candidate))
               for b in existing+added):
            added.append(candidate)
    return added


def records():
    audit.report(check.SOURCE)
    rows = {}
    for line in (check.SOURCE/'rows.jsonl').read_bytes().splitlines():
        row = json.loads(line)
        rows[row['sha256']] = frame_replay.rescore(row)
    for line in (pair.REPORTS/'frame_review_b22becc146/rows.jsonl').read_bytes().splitlines():
        row = json.loads(line)
        if row['group']=='additional':
            rows[row['sha256']] = row
    if len(rows)!=145:
        raise ValueError('Unexpected sample count')
    pending = set(rows)
    # Empty selection skips the old large-frame subset and yields only test images 16..39.
    for samples in (pair.samples(Counter()),check.inputs([])):
        for item in samples:
            raw = item[1]
            key = sha256(raw).hexdigest()
            if key in pending:
                pending.remove(key)
                yield rows[key],raw
    if pending:
        raise ValueError('Missing image')


@torch.no_grad()
def main():
    pair.harness.ensure_backend_stopped()
    pair.check_sources()
    torch.set_num_threads(2)
    root = pair.REPORTS
    model_dir = root/'parcel_dino_01'
    filter_dir = root/'parcel_filter_b63e86f908'
    weights = model_dir/'head.safetensors'
    quality_weights = filter_dir/'filter.safetensors'
    meta = json.loads((model_dir/'model.json').read_bytes())
    cutoff = json.loads((filter_dir/'config.json').read_bytes())['validation']['cutoff']
    if (sha256(quality_weights.read_bytes()).hexdigest()!='2c1617946a941648fc89f89b4653d04e72dd413d7871c3d4d3784702c7139ee7'
            or sha256(weights.read_bytes()).hexdigest()!='29b77d95a93fc239b0ada574e6c60233c6ff03c7716e94b61027beaea12c35ab'
            or meta['threshold']!=.35 or cutoff!=.72):
        raise ValueError('Unexpected weights or cutoff')
    groups = defaultdict(list)
    times = []
    changed = []
    with pair.harness.offline_models():
        from transformers import AutoModel
        model = AutoModel.from_pretrained(probe.MODEL,revision=meta['revision'],
                                         local_files_only=True,use_safetensors=True).eval().cuda()
        net = probe.head().cuda().eval()
        net.load_state_dict(probe.load_file(str(weights)))
        quality = nn.Sequential(nn.BatchNorm1d(392),nn.Linear(392,64),nn.GELU(),nn.Dropout(.3),nn.Linear(64,1))
        quality.load_state_dict(probe.load_file(str(quality_weights)))
        quality.eval()
        for row,raw in records():
            row['original'] = deepcopy(row['trial'])
            groups[row['group']].append(row)
            out = row['trial']
            if out['marker_ids'] or not out['predicted']:
                continue
            frame = cv2.imdecode(np.frombuffer(raw,np.uint8),1)
            h,w = frame.shape[:2]
            if [w,h]!=row['size']:
                raise ValueError('Resolution mismatch')
            torch.cuda.synchronize()
            start = perf_counter()
            x = probe.features(model,[frame])
            boxes,v = parcel_filter.proposals(x[0],probe.predict(net,x)[0],meta['threshold'])
            boxes = parcel_filter.select(boxes,quality(v).sigmoid().flatten().tolist(),cutoff)
            available = [[l*w,t*h,r*w,b*h] for l,t,r,b in (box['bounds'] for box in boxes)]
            extra = gaps(out['predicted'],available)
            torch.cuda.synchronize()
            times.append((perf_counter()-start)*1000)
            if extra:
                out['predicted'].extend(extra)
                out['assigned'].extend([None]*len(extra))
                out['matches'] = pair.harness.maximum_matches(row['expected'],
                    [dict(bounds=b) for b in out['predicted']])
                changed.append(dict(sha256=row['sha256'],group=row['group'],added=extra))
    report = dict(scope='Replay of stored trial boxes plus newly computed supplemental proposals.',
                  extra_median_ms=float(np.median(times[1:])),extra_p95_ms=float(np.percentile(times[1:],95)),
                  evaluated=len(times),changed=changed)
    for group,rows in groups.items():
        scores = audit.summarize(rows)
        for name in ('trial','original'):
            for k in ('median_ms','p95_ms','peak_extra_mib'):
                del scores[name][k]
        del scores['regressions']
        report[group] = scores
        print(group,scores['changes'],scores['trial']['extra'])
    path = root/('parcel_gaps_'+uuid4().hex[:10]+'.json')
    with path.open('x') as f:
        json.dump(report,f,indent=2,allow_nan=False)
    print(path)


if __name__=='__main__':
    main()
