"""Paired timing for affected cases, nested controls and additional Package-seg images."""
import json
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from uuid import uuid4
from zipfile import ZipFile
import audit_summary as audit
import frame_review
import paired_audit as pair

SOURCE = pair.REPORTS/'paired_audit_58837cf5a5'


def inputs(rows):
    selected = {r['sha256'] for r in rows if len(r['trial']['predicted']) >= 2 and
                max(map(audit.area,r['trial']['predicted'])) >= .60*r['size'][0]*r['size'][1]}
    for group,raw,truth,ids,_ in pair.samples(Counter()):
        key = sha256(raw).hexdigest()
        if key in selected:
            selected.remove(key)
            yield group,raw,truth,ids
    if selected:
        raise ValueError('Historical inputs changed')
    import parcel_probe
    with ZipFile(pair.REPORTS/'package-seg.zip') as archive:
        test = parcel_probe.splits(archive)['test']
        for name,boxes in sorted(test,key=lambda item:sha256(item[0].encode()).digest())[16:40]:
            yield 'additional',archive.read(name),[dict(bounds=b) for b in boxes],None


def main():
    sys.path.insert(0,str(pair.ROOT))
    pair.harness.ensure_backend_stopped()
    audit.report(SOURCE)
    if pair.check_sources()!=json.loads((SOURCE/'manifest.json').read_bytes())['sources']:
        raise ValueError('Baseline changed')
    rows = [json.loads(line) for line in (SOURCE/'rows.jsonl').read_bytes().splitlines()]
    known = {r['sha256']:r for r in rows}
    target = pair.REPORTS/('frame_review_'+uuid4().hex[:10])
    target.mkdir()
    print(target,flush=True)
    groups = defaultdict(list)
    seen = set()
    with pair.harness.offline_models(), (target/'rows.jsonl').open('x') as stream:
        import cv2
        import numpy as np
        import torch
        from backend.app.vision import box_analysis
        engines = [box_analysis,frame_review]
        for i,(group,raw,truth,ids) in enumerate(inputs(rows)):
            if i%8==0:
                pair.harness.ensure_backend_stopped()
                print(i,group,flush=True)
            key = sha256(raw).hexdigest()
            if key in seen or (group=='additional' and key in known):
                raise ValueError('Duplicate image')
            seen.add(key)
            frame = cv2.imdecode(np.frombuffer(raw,np.uint8),1)
            h,w = frame.shape[:2]
            if group in ('external','additional'):
                truth = [dict(bounds=[x*w,y*h,r*w,b*h]) for x,y,r,b in (q['bounds'] for q in truth)]
            if i==0:
                for engine in engines:
                    pair.measure(engine,frame.copy(),torch)
            row = dict(group=group,sha256=key,expected=truth,expected_codes=ids,size=[w,h])
            for k in (i%2,1-i%2):
                row[('original','trial')[k]] = pair.evaluate(engines[k],frame,truth,ids,torch)
            if key in known:
                normalized = json.loads(json.dumps(row))
                if normalized['expected']!=known[key]['expected']:
                    raise ValueError('Control labels changed')
                if normalized['original']['predicted']!=known[key]['original']['predicted']:
                    raise ValueError('Original predictions changed')
            groups[group].append(row)
            stream.write(json.dumps(row,allow_nan=False)+'\n')
            stream.flush()
    if len(groups['additional'])!=24:
        raise ValueError('Incomplete sample')
    results = {k:audit.summarize(v) for k,v in groups.items()}
    results['rule_sha256'] = sha256((pair.HERE/'frame_review.py').read_bytes()).hexdigest()
    (target/'summary.json').write_text(json.dumps(results,indent=2,allow_nan=False))
    print('Measured',len(seen))


if __name__=='__main__':
    main()
