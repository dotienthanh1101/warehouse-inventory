"""Compare original and cached galleries using fixed detector outputs."""
import json
from hashlib import sha256
from statistics import median
import sys
from uuid import uuid4
import cv2
import identity
from pathlib import Path
from identity import pair, combined_audit
from check import check


def main():
    pair.harness.ensure_backend_stopped()
    folder = pair.REPORTS/'combined_a8ab73f732'
    if check(folder)['status']!='ready_for_independent_validation':
        raise ValueError('Check detections')
    source = (folder/'rows.jsonl').read_bytes()
    rows = {r['sha256']:r for r in map(json.loads,source.splitlines())}
    groups = {}
    for group,frame,im,key in combined_audit.samples():
        if group=='history_stress':
            continue
        images,raws,results = groups.setdefault(group,([],{},{}))
        images.append(im)
        k = im['image_id']
        ok,png = cv2.imencode('.png',frame)
        if not ok:
            raise ValueError('Image conversion')
        raws[k] = png.tobytes()
        results[k] = rows[key]
    sys.path.insert(0,str(pair.ROOT))
    path = pair.REPORTS/('gallery_'+uuid4().hex[:10]+'.json')
    print(path,flush=True)
    report = dict(source=sha256(source).hexdigest(),groups={},files={
        p.name:sha256(p.read_bytes()).hexdigest() for p in Path(__file__).parent.glob('*.py')})
    with pair.harness.offline_models():
        from backend.app.comparison import visual_similarity as vs
        with vs.comparison_engine() as engine:
            for group in ('small','camera','control'):
                args = groups[group]
                baseline = identity.evaluate(*args,'trial',vs,engine)
                times = dict(original=[],trial=[])
                expected = None
                for step in range(2):
                    for name in (list(times)[::1 if step%2==0 else -1]):
                        pair.harness.ensure_backend_stopped()
                        pairs,queries,ms = identity.evaluate(*args,name,vs,engine,cached=name=='trial')
                        print(group,step,name,ms,flush=True)
                        if name=='trial' and (pairs,queries)!=baseline[:2]:
                            raise ValueError('Cached replay differs')
                        if name=='original':
                            if expected is not None and expected!=(pairs,queries):
                                raise ValueError('Original unstable')
                            expected = pairs,queries
                        times[name].append(ms)
                report['groups'][group] = dict(ms=times,median={k:median(v) for k,v in times.items()},
                    pairs=len(pairs),exact_replay=True,stats=identity.compare(expected[1],baseline[1]))
                path.write_text(json.dumps(report,indent=2,allow_nan=False))
                print(report['groups'][group],flush=True)


if __name__=='__main__':
    main()
