"""Check supplemental reads on the integration path and ensure original masks survive."""
from pathlib import Path
import json
import sys
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from identity import pair,combined_audit


def run():
    sys.path.insert(0,str(pair.ROOT))
    pair.harness.ensure_backend_stopped()
    rows = {r['sha256']:r for r in map(json.loads,
        (pair.REPORTS/'combined_a8ab73f732/rows.jsonl').read_bytes().splitlines()) if r['group']=='small'}
    assert len(rows)==15
    results = []
    with pair.harness.offline_models():
        import torch
        from backend.app.inventory import review_api
        engine = combined_audit.Capture(review_api)
        for group,frame,image,key in combined_audit.samples():
            if group!='small':
                continue
            pair.harness.ensure_backend_stopped()
            row = rows.pop(key)
            if not results:
                pair.measure(engine,frame.copy(),torch)
            actual = pair.evaluate(engine,frame,row['expected'],row['expected_codes'],torch)
            combined_audit.extra(actual,engine.last)
            assert actual['masks']==row['original']['masks']
            for field,value in actual.items():
                if field not in ('ms','peak_extra_bytes') and json.loads(json.dumps(value))!=row['trial'][field]:
                    raise ValueError((key,field,value,row['trial'][field]))
            results.append(actual)
            print(image['image_id'],len(actual['marker_ids']),flush=True)
            if not rows:
                break
    assert not rows
    output = pair.REPORTS/('integrated_small_'+uuid4().hex[:10]+'.json')
    output.write_text(json.dumps(results,indent=2,allow_nan=False))
    print(output)

if __name__=='__main__':
    run()
