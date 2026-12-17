"""Stress test deferral on tighter views of nested historical labels."""
from collections import Counter
from hashlib import sha256
import json
import math
import sys
from uuid import uuid4

import check_frame_review as check
import frame_review
import paired_audit as pair
import audit_summary as audit


def crop_bounds(boxes):
    left = math.floor(min(b[0] for b in boxes))
    top = math.floor(min(b[1] for b in boxes))
    right = math.ceil(max(b[2] for b in boxes))
    bottom = math.ceil(max(b[3] for b in boxes))
    return (left,top,right,bottom), [[x-left,y-top,r-left,b-top] for x,y,r,b in boxes]


def main():
    sys.path.insert(0,str(pair.ROOT))
    pair.harness.ensure_backend_stopped()
    pair.check_sources()
    audit.report(check.SOURCE)
    rows = [json.loads(line) for line in (check.SOURCE/'rows.jsonl').read_bytes().splitlines()]
    considered = 0
    selected = {}
    for row in rows:
        if row['group']!='history' or row['trial']['marker_ids'] or len(row['expected'])<2:
            continue
        considered += 1
        bounds, shifted = crop_bounds([t['bounds'] for t in row['expected']])
        x,y,r,b = bounds
        if frame_review.envelope(shifted,[],r-x,b-y) is not None:
            selected[row['sha256']] = bounds, shifted
    output = []
    with pair.harness.offline_models():
        import torch
        import cv2
        import numpy as np
        import experimental_detector
        from backend.app.vision import box_analysis
        for group,raw,_,_,_ in pair.samples(Counter()):
            key = sha256(raw).hexdigest()
            if key not in selected:
                continue
            (x,y,r,b), shifted = selected.pop(key)
            frame = cv2.imdecode(np.frombuffer(raw,np.uint8),1)[y:b,x:r].copy()
            truth = [dict(bounds=box) for box in shifted]
            item = dict(sha256=key,expected=truth,expected_codes=None)
            for name,engine in [('original',box_analysis),('before',experimental_detector),('trial',frame_review)]:
                item[name] = pair.evaluate(engine,frame,truth,None,torch)
                audit.score(item,name)
            output.append(item)
            print({k: (len(item[k]['matches']),len(item[k]['predicted'])) for k in ('original','before','trial')})
            if not selected:
                break
    if selected:
        raise ValueError('Missing inputs')
    path = pair.REPORTS/('crop_review_'+uuid4().hex[:10]+'.json')
    with path.open('x') as f:
        json.dump(dict(considered=considered,rows=output),f,indent=2,allow_nan=False)
    print(path)


if __name__=='__main__':
    main()
