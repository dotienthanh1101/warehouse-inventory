"""Replay production AI entry points on the locked 28-frame qualification set."""
from hashlib import sha256
from pathlib import Path
import json
import sys
from uuid import uuid4
import cv2
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import independent
import identity
from identity import pair,combined_audit

def run():
    pair.harness.ensure_backend_stopped()
    sys.path.insert(0,str(pair.ROOT))
    folder = pair.REPORTS/'independent_6efeab3fef'
    evidence = json.loads((folder/'report.json').read_bytes())
    data = (folder/'rows.jsonl').read_bytes()
    if sha256(data).hexdigest()!=evidence['rows_sha256'] or evidence['status']!='eligible_for_release_review':
        raise ValueError('Missing release evidence')
    rows = {r['image']:r for r in map(json.loads,data.splitlines())}
    groups = independent.load()
    times = {}
    results = {}
    with pair.harness.offline_models():
        import torch
        from backend.app.inventory import review_api
        from backend.app.vision.optimized import detector,runtime,preview
        from backend.app.comparison import duplicate_check,visual_similarity as vs
        assert runtime.ENABLED and review_api.analyze_frame is runtime.analyze_frame
        assert duplicate_check.comparison_engine is runtime.comparison_engine
        preview.verified_model()
        engine = combined_audit.Capture(review_api)
        for group,(images,raws,sources) in groups.items():
            for im in images:
                pair.harness.ensure_backend_stopped()
                key = im['image_id']
                row = rows[key]
                assert row['sha256']==sources[key]['sha256'] and row['expected']==im['boxes']
                frame = cv2.imdecode(np.frombuffer(raws[key],np.uint8),1)
                if not times:
                    pair.measure(engine,frame.copy(),torch)
                actual = pair.evaluate(engine,frame,row['expected'],row['expected_codes'],torch)
                combined_audit.extra(actual,engine.last)
                actual['review'] = engine.last.get('scene_review',[])
                assert engine.last['analysis_version']=='optimized-v1'
                for field,value in actual.items():
                    if field not in ('ms','peak_extra_bytes') and json.loads(json.dumps(value))!=row['trial'][field]:
                        raise ValueError((key,field,value,row['trial'][field]))
                results[key] = dict(trial=actual)
                times[key] = actual['ms']
                print(key,actual['ms'],flush=True)
        detector._model.to('cpu')
        torch.cuda.empty_cache()
        images,raws,_ = groups['tampar']
        with duplicate_check.comparison_engine() as engine:
            pairs,queries,ms = identity.evaluate(images,raws,results,'trial',vs,engine)
        reference = evidence['comparison']['trial']
        if json.loads(json.dumps(pairs))!=reference['pairs'] or queries!=reference['queries']:
            raise ValueError('Identity mismatch')
    assert len(times)==len(rows)==28 and len(pairs)==44
    output = pair.REPORTS/('integrated_'+uuid4().hex[:10]+'.json')
    output.write_text(json.dumps(dict(frames_ms=times,pairs=len(pairs),queries=len(queries),
             comparison_ms=ms,matched_release=True,inventory_modified=False),indent=2))
    print(output)

if __name__=='__main__':
    run()
