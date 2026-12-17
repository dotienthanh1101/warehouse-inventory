"""Paired validation on a new labelled warehouse collection. No automatic deployment."""
from collections import Counter
from hashlib import sha256
import argparse
import json
from pathlib import Path
from statistics import median
import sys
from uuid import uuid4

import cv2
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import audit_summary as audit
import combined_audit
import combined_candidate
import paired_audit as pair
import run_real
import identity
from check import regression


def sources():
    files = combined_audit.sources()
    for path in Path(__file__).parent.glob('*.py'):
        files['qualification/'+path.name] = sha256(path.read_bytes()).hexdigest()
    return files


def pixels(raw):
    image = cv2.imdecode(np.frombuffer(raw,np.uint8),1)
    if image is None:
        raise ValueError('Unreadable image')
    return image.shape,sha256(image).digest()


def reject_reuse(raws,previous):
    current = {pixels(raw) for raw in raws}
    if len(current)!=len(raws) or any(pixels(raw) in current for raw in previous):
        raise ValueError('Duplicate or previously used image pixels')


def validate(path):
    config = run_real.manifest()
    run_real.vision_guard(pair.ROOT,config['vision_sources'])
    runner = run_real.load_harness(config['harness'])
    original = run_real.raw_hash(path)
    data,raws,coverage = run_real.validate_real(path,runner.validate_dataset,config)
    reject_reuse(raws.values(),(raw for _,raw,*_ in pair.samples(Counter())))
    import parcel2d
    if all((parcel2d.ROOT/f'parcel2d_{k}.bin').exists() for k in parcel2d.RANGES):
        reject_reuse(raws.values(),(raw for _,raw,_ in parcel2d.samples()))
    if all((parcel2d.ROOT/f'tampar_{k}.bin').exists()
           for k in ['index','labels',*(f'img{i}' for i in range(12))]):
        import tampar
        reject_reuse(raws.values(),(raw for *_,raw in tampar.samples()))
    if original!=run_real.raw_hash(path):
        raise ValueError('Dataset changed during validation')
    return data,raws,coverage,original


def assess(rows,results):
    review = audit.summarize(rows)
    failures = Counter(reason for row in rows for reason in regression(row))
    failures.update(review['regressions'])
    old,new = review['original'],review['trial']
    # A perfect localization baseline can still improve by removing false
    # proposals or by fixing a missing assignment. Never trade a previous hit.
    if not (new['matched']>old['matched'] or new['exact']>old['exact']
            or any(new[k]<old[k] for k in ('extra','wrong_assignment','missing_codes'))):
        failures['no_strict_detection_gain'] += 1
    if not results:
        failures['incomplete_identity_measurement'] += 1
    else:
        a,b = results['original'],results['trial']
        checks = identity.compare(a['queries'],b['queries'])
        for field in ['lost','false_auto_new']:
            if checks[field]:
                failures[field] += checks[field]
        for p,q in zip(a['pairs'],b['pairs'],strict=True):
            if p['pair']!=q['pair'] or p['same_physical']!=q['same_physical']:
                raise ValueError('Different reference pairs')
            if p['same_physical'] and p['outcome']=='suspected_duplicate' and q['outcome']!=p['outcome']:
                failures['missed_duplicate_warning'] += 1
            if not p['same_physical'] and q['outcome']=='suspected_duplicate' and p['outcome']!=q['outcome']:
                failures['new_false_duplicate_warning'] += 1
        if b['combined_ms']>=a['combined_ms']:
            failures['analysis_and_comparison_not_faster'] += 1
    return dict(analysis=review,failures=failures,
                status='hold' if failures else 'eligible_for_release_review')


def run(path,validate_only):
    data,raws,coverage,fingerprint = validate(path)
    if validate_only:
        print(json.dumps(coverage))
        return
    pair.harness.ensure_backend_stopped()
    sys.path.insert(0,str(pair.ROOT))
    initial = sources()
    folder = pair.REPORTS/('warehouse_candidate_'+uuid4().hex[:10])
    folder.mkdir()
    print(folder,flush=True)
    rows = []
    by_image = {}
    with pair.harness.offline_models(),combined_candidate.candidate() as candidate:
        import torch
        from backend.app.vision import box_analysis
        if not torch.cuda.is_available():
            raise RuntimeError('CUDA required')
        engines = [combined_audit.Capture(box_analysis),combined_audit.Capture(candidate)]
        for index,image in enumerate(data['images']):
            key = image['image_id']
            frame = cv2.imdecode(np.frombuffer(raws[key],np.uint8),1)
            if frame is None or frame.shape[:2]!=(image['height'],image['width']):
                raise ValueError('Unexpected resolution')
            if index==0:
                for engine in engines:
                    pair.measure(engine,frame.copy(),torch)
            pair.harness.ensure_backend_stopped()
            row = dict(image=key,sha256=sha256(raws[key]).hexdigest(),expected=image['boxes'],
                       expected_codes=image['expected_markers'])
            for k in (index%2,1-index%2):
                name = ('original','trial')[k]
                row[name] = pair.evaluate(engines[k],frame,row['expected'],row['expected_codes'],torch)
                combined_audit.extra(row[name],engines[k].last)
            rows.append(row)
            by_image[key] = row
            print(index+1,len(data['images']),flush=True)
        for engine in [box_analysis,candidate.detector]:
            if getattr(engine,'_model',None) is not None:
                engine._model.to('cpu')
        torch.cuda.empty_cache()
        results = {}
        if all(len(row[name]['matches'])==len(row['expected']) for row in rows for name in ('original','trial')):
            from backend.app.comparison import visual_similarity as vs
            with vs.comparison_engine() as engine:
                args = data['images'],raws,by_image
                reference = identity.evaluate(*args,'trial',vs,engine)
                for name in ('original','trial','trial','original'):
                    pairs,queries,ms = identity.evaluate(*args,name,vs,engine,cached=name=='trial')
                    if name=='trial' and (pairs,queries)!=reference[:2]:
                        raise ValueError('Cached results changed')
                    if name in results and (queries!=results[name]['queries'] or pairs!=results[name]['pairs']):
                        raise ValueError('Unstable repeat decisions')
                    times = results.get(name,{}).get('runs_ms',[])+[ms]
                    results[name] = dict(pairs=pairs,queries=queries,runs_ms=times,gallery_ms=median(times),
                                         combined_ms=median(times)+sum(row[name]['ms'] for row in rows))
    if initial!=sources() or fingerprint!=run_real.raw_hash(path):
        raise ValueError('Inputs changed during audit')
    report = assess(rows,results)
    report.update(coverage=coverage,source_sha256=initial,dataset_sha256=fingerprint,
                  rows=rows,comparison=results,inventory_modified=False)
    (folder/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print(report['status'])


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file',type=Path)
    parser.add_argument('--validate-only',action='store_true')
    args = parser.parse_args()
    try:
        run(args.file,args.validate_only)
    except (ValueError,OSError) as exc:
        parser.error(str(exc))
