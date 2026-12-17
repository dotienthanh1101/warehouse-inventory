"""Fresh paired measurements on saved camera frames and previously marked warehouse frames."""
from collections import Counter,defaultdict
from hashlib import sha256
import json
import sys
from uuid import uuid4

import audit_summary as audit
import check_frame_review as check
import paired_audit as pair


def main():
    sys.path.insert(0,str(pair.ROOT))
    pair.harness.ensure_backend_stopped()
    sources = pair.check_sources()
    if sources!=json.loads((check.SOURCE/'manifest.json').read_bytes())['sources']:
        raise ValueError('Different detector sources')
    audit.report(check.SOURCE)
    prior = [json.loads(s) for s in (check.SOURCE/'rows.jsonl').read_bytes().splitlines()]
    selected = {r['sha256']:r for r in prior if r['group']=='camera' or
                (r['group']=='history' and r['original']['marker_ids'])}
    target = pair.REPORTS/('verify_parallel_'+uuid4().hex[:10])
    target.mkdir()
    print(target,flush=True)
    rows = defaultdict(list)
    with pair.harness.offline_models(), (target/'rows.jsonl').open('x') as stream:
        import torch
        import cv2
        import numpy as np
        from backend.app.vision import box_analysis
        import parallel_codes
        engines = [box_analysis,parallel_codes]
        for group,raw,truth,ids,_ in pair.samples(Counter()):
            key = sha256(raw).hexdigest()
            if key not in selected:
                continue
            old = selected.pop(key)
            if old['expected']!=json.loads(json.dumps(truth)) or old['group']!=group:
                raise ValueError('Labels changed')
            frame = cv2.imdecode(np.frombuffer(raw,np.uint8),1)
            if not rows:
                for engine in engines:
                    pair.measure(engine,frame.copy(),torch)
            first = len(rows[group])%2
            if len(rows[group])%8==0:
                pair.harness.ensure_backend_stopped()
                print(group,len(rows[group]),flush=True)
            row = dict(group=group,sha256=key,expected=truth,expected_codes=ids)
            for k in (first,1-first):
                row[('original','trial')[k]] = pair.evaluate(engines[k],frame,truth,ids,torch)
            for field in ('predicted','marker_ids','assigned'):
                if old['original'][field]!=json.loads(json.dumps(row['original'][field])):
                    raise ValueError('Original no longer reproducible')
            rows[group].append(row)
            stream.write(json.dumps(row,allow_nan=False)+'\n')
            stream.flush()
            if not selected:
                break
    if selected or sources!=pair.check_sources():
        raise ValueError('Incomplete measurement')
    result = {g:audit.summarize(v) for g,v in rows.items()}
    result['history_marker_differences'] = sum(Counter(r['original']['marker_ids'])!=
        Counter(r['trial']['marker_ids']) for r in rows['history'])
    result['history_assignment_differences'] = sum(r['original']['assigned']!=r['trial']['assigned']
                                                    for r in rows['history'])
    result['scope'] = 'History without verified marker labels. Camera fixtures without codes.'
    result['hashes'] = {name:sha256((pair.HERE/name).read_bytes()).hexdigest() for name in
                        ('parallel_codes.py','frame_review.py','late_codes.py','small_code_trial.py')}
    (target/'summary.json').write_text(json.dumps(result,indent=2,allow_nan=False))
    print('Complete')


if __name__=='__main__':
    main()
