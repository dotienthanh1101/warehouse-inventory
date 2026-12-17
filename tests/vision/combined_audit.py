"""Measure the offline candidate and original in alternating order. Never write inventory."""
from collections import Counter,defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys
from uuid import uuid4

import cv2
import numpy as np
import audit_summary as audit
import combined_candidate as combined
import paired_audit as pair
import small_code_trial

HISTORY = pair.REPORTS/'paired_audit_58837cf5a5'


def sources():
    result = pair.check_sources()
    for file in pair.HERE.glob('*.py'):
        result[file.name] = sha256(file.read_bytes()).hexdigest()
    return result


def samples():
    import markerless_20261117 as markerless
    camera,raws,_ = markerless.validate(pair.HERE/'datasets/real_camera_20261117.json',
                                        pair.harness,False)
    for im in camera['images']:
        raw = raws[im['image_id']]
        yield 'camera',cv2.imdecode(np.frombuffer(raw,np.uint8),1),im,sha256(raw).hexdigest()
    for group,frame,im,_ in small_code_trial.cases():
        yield group,frame,im,sha256(frame.tobytes()).hexdigest()
    # Stress set only: nested regions, changed results, clutter and previous overlap.
    audit.report(HISTORY)
    prior = [json.loads(line) for line in (HISTORY/'rows.jsonl').read_bytes().splitlines()]
    selected = {r['sha256'] for i,r in enumerate(prior) if r['group']=='history' and
                (i in {8,11,26,38,48,63,70,71} or r['original']['predicted']!=r['trial']['predicted'])}
    for group,raw,truth,ids,_ in pair.samples(Counter()):
        key = sha256(raw).hexdigest()
        if key in selected:
            selected.remove(key)
            yield 'history_stress',cv2.imdecode(np.frombuffer(raw,np.uint8),1),dict(
                boxes=truth,image_id=key,expected_markers=ids),key
            if not selected:
                break
    if selected:
        raise ValueError('Historical fixtures changed')


class Capture:
    def __init__(self,engine):
        self.engine = engine

    def analyze_frame(self,frame):
        self.last = self.engine.analyze_frame(frame)
        return self.last


def extra(out,result):
    out.update(masks=[m['corners'] for m in result.get('comparison_markers',result['markers'])],
               optional_fallback=result.get('optional_fallback',[]),
               polygon_count=len(result.get('review_polygons',{})),
               pending_regions=len(result.get('scene_review',[])),
               states=[b['status'] for b in result['boxes']])
    if (result.get('inventory_recorded') or len(out['predicted'])!=result['summary']['detected_boxes']
            or len(out['marker_ids'])!=result['summary']['detected_markers']):
        raise ValueError('Inconsistent analysis')


def main():
    sys.path.insert(0,str(pair.ROOT))
    pair.harness.ensure_backend_stopped()
    initial = sources()
    folder = pair.REPORTS/('combined_'+uuid4().hex[:10])
    folder.mkdir()
    print(folder,flush=True)
    groups = defaultdict(list)
    seen = set()
    with pair.harness.offline_models(),(folder/'rows.jsonl').open('x') as stream,combined.candidate() as candidate:
        import torch
        from backend.app.vision import box_analysis
        if not torch.cuda.is_available():
            raise RuntimeError('GPU required')
        engines = [Capture(box_analysis),Capture(candidate)]
        for group,frame,im,key in samples():
            if key in seen:
                raise ValueError('Repeated frame')
            if not seen:
                for engine in engines:
                    pair.measure(engine,frame.copy(),torch)
            seen.add(key)
            i = len(groups[group])
            if i%5==0:
                pair.harness.ensure_backend_stopped()
                print(group,i,flush=True)
            row = dict(group=group,image=im['image_id'],expected=im['boxes'],
                       expected_codes=im['expected_markers'],sha256=key)
            for k in (i%2,1-i%2):
                name = ('original','trial')[k]
                row[name] = pair.evaluate(engines[k],frame,row['expected'],row['expected_codes'],torch)
                extra(row[name],engines[k].last)
            groups[group].append(row)
            stream.write(json.dumps(row,allow_nan=False)+'\n')
            stream.flush()
    if initial!=sources() or [len(groups[k]) for k in ('camera','control','small')]!=[14,16,15]:
        raise ValueError('Source drift or incomplete')
    report = {k:audit.summarize(v) for k,v in groups.items()}
    report.update(scope='Warm frame analysis only. Stress cases reused. No deployment.',
                  sources=initial,rows_sha256=sha256((folder/'rows.jsonl').read_bytes()).hexdigest(),
                  gpu=torch.cuda.get_device_name())
    (folder/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print('Measured',len(seen))


if __name__=='__main__':
    main()
