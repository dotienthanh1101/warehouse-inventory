"""Offline paired detector evaluation. No inventory writes or image exports."""
import base64
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED

import history
import run as harness
from compare_detector import BASELINE, control_sets, measure

ROOT = harness.ROOT
HERE = Path(__file__).resolve().parent
REPORTS = ROOT/'docs/test_reports'


def check_sources():
    sources = harness.source_guard(ROOT)
    if sources['backend/app/vision/box_analysis.py'] != BASELINE:
        raise ValueError('Original detector required')
    paths = [path for group in ('vision','comparison') for path in (ROOT/'backend/app'/group).glob('*.py')]
    paths.extend(HERE/name for name in ('experimental_detector.py','paired_audit.py','compare_detector.py','history.py','run.py'))
    for path in paths:
        sources[path.relative_to(ROOT).as_posix()] = harness.normalized(path.read_bytes())
    return sources


def samples(skipped):
    excluded = set()
    for p in (HERE/'datasets').glob('*.json'):
        for row in json.loads(p.read_text(encoding='utf-8-sig'))['images']:
            excluded.add(sha256(base64.b64decode(row['data_base64'],validate=True)).digest())
    storage = ROOT/'data/warehouses'
    if storage.resolve() != storage or not storage.is_dir():
        raise ValueError('Unexpected storage path')
    records = history.collect(storage, excluded, skipped)
    if not records:
        raise ValueError('No historical examples')
    for digest,(path,w,h,boxes) in records.items():
        if not history.inside(path,path.parents[1]) or not history.inside(path.parents[1],storage):
            raise ValueError('Unexpected path')
        raw = path.read_bytes()
        if sha256(raw).digest() != digest:
            raise ValueError('Evidence changed')
        yield 'history',raw,[dict(bounds=b) for b in boxes],None,(w,h)
    for label,cases in control_sets(REPORTS/'package-seg.zip'):
        for raw,boxes,ids in cases:
            yield label,raw,boxes,ids if label != 'external' else None,None


def evaluate(engine,frame,truth,ids,torch):
    torch.cuda.synchronize()
    torch.cuda.reset_peak_memory_stats()
    start = torch.cuda.memory_allocated()
    elapsed,result = measure(engine,frame.copy(),torch)
    boxes = result['boxes']
    pairs = harness.maximum_matches(truth,boxes)
    bad = [i for i,j in pairs if truth[i].get('marker_id') is not None
           and truth[i]['marker_id'] != boxes[j].get('suggested_marker_id')]
    row = dict(ms=round(elapsed,3),peak_extra_bytes=torch.cuda.max_memory_allocated()-start,
               matches=pairs,wrong_assignment=bad,predicted=[b['bounds'] for b in boxes],
               assigned=[b.get('suggested_marker_id') for b in boxes],
               marker_ids=[m['marker_id'] for m in result['markers']])
    if ids is not None:
        observed,expected = Counter(row['marker_ids']),Counter(ids)
        row.update(missing_codes=sum((expected-observed).values()),
                   extra_codes=sum((observed-expected).values()))
    return row


def main():
    sys.path.insert(0,str(ROOT))
    harness.ensure_backend_stopped()
    sources = check_sources()
    folder = REPORTS/('paired_audit_'+uuid4().hex[:10])
    folder.mkdir()
    print(folder,flush=True)
    with ZipFile(folder/'frozen_sources.zip','x',compression=ZIP_DEFLATED) as archive:
        for name in sources:
            archive.write(ROOT/name,name)
    skipped,counts,seen = Counter(),Counter(),set()
    with harness.offline_models(), (folder/'rows.jsonl').open('x',encoding='utf8') as out:
        import cv2
        import numpy as np
        import torch
        from backend.app.vision import box_analysis
        import experimental_detector
        engines = [box_analysis,experimental_detector]
        if not torch.cuda.is_available():
            raise RuntimeError('CUDA required')
        meta = dict(scope='Detector only, reviewed history and regression controls. No deployment.',
                    started=harness.stamp(),gpu=torch.cuda.get_device_name(),torch=str(torch.__version__),
                    sources=sources,status='running')
        manifest = folder/'manifest.json'
        manifest.write_text(json.dumps(meta,indent=2),encoding='utf8')
        for i,(group,raw,truth,ids,shape) in enumerate(samples(skipped)):
            key = sha256(raw).hexdigest()
            if key in seen:
                raise ValueError('Duplicate between cohorts')
            seen.add(key)
            frame = cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR)
            h,w = frame.shape[:2]
            if shape and (w,h) != shape:
                raise ValueError('Incorrect dimensions')
            if group == 'external':
                truth = [dict(bounds=[x*w,y*h,r*w,b*h]) for x,y,r,b in (q['bounds'] for q in truth)]
            if i == 0:
                meta['first_call_ms'] = [round(measure(m,frame.copy(),torch)[0],3) for m in engines]
            if counts[group] % 10 == 0:
                harness.ensure_backend_stopped()
            row = dict(group=group,sha256=key,expected=truth,expected_codes=ids,size=[w,h])
            for k in (i%2,1-i%2):
                row[('original','trial')[k]] = evaluate(engines[k],frame,truth,ids,torch)
            out.write(json.dumps(row,allow_nan=False)+'\n')
            out.flush()
            counts[group] += 1
            if counts[group] % 10 == 0:
                print(dict(counts),flush=True)
        if check_sources() != sources:
            raise ValueError('Source changed during run')
        meta.update(status='complete',finished=harness.stamp(),counts=counts,skipped=skipped,
                    rows_sha256=sha256((folder/'rows.jsonl').read_bytes()).hexdigest())
        manifest.write_text(json.dumps(meta,indent=2),encoding='utf8')
        print(counts,skipped)


if __name__ == '__main__':
    main()
