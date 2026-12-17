"""Independent paired screening. Never imports labels into detector or inventory."""
from collections import Counter
from hashlib import sha256
from statistics import median
import sys
from time import monotonic,sleep
import json
from uuid import uuid4
import cv2
import numpy as np

import warehouse
import independent
import nested
from warehouse import pair,combined_audit as combined,identity


def guidance(images,rows,pairs):
    inputs = [identity.replay.replace_boxes(im,rows[im['image_id']]['trial']) for im in images]
    index = {tuple(r['pair']):r for r in pairs}
    counts = Counter()
    for query in pair.harness.make_queries(inputs):
        if query['truth']!='repeat':
            continue
        box = query['box']
        candidates = [index[query['image']['image_id'],box['box_id'],ref['image_id'],old['box_id']]
                      for ref,old in query['references']]
        codes = [old.get('marker_id') for ref,old in query['references']]
        first = identity.rank.order(candidates)[0]
        suggestion = nested.review_reference(first,box.get('marker_id'),codes)
        before,after = candidates[first]['same_physical'],candidates[suggestion]['same_physical']
        counts.update(repeat=1,visual=int(before),with_type_hint=int(after),lost=int(before and not after))
    return counts


def compare(engine,vs,group,rows):
    images,raws,_ = group
    if not all(len(row[k]['matches'])==len(row['expected']) for row in rows.values()
               for k in ('original','trial')):
        return {}
    args = images,raws,rows
    baseline = identity.evaluate(*args,'trial',vs,engine)
    results = {}
    for name in ('original','trial','trial','original'):
        pair.harness.ensure_backend_stopped()
        pairs,queries,ms = identity.evaluate(*args,name,vs,engine,cached=name=='trial')
        print(name,ms,flush=True)
        if name=='trial' and (pairs,queries)!=baseline[:2]:
            raise ValueError('Cache changed decisions')
        if name in results and (pairs,queries)!=(results[name]['pairs'],results[name]['queries']):
            raise ValueError('Repeat instability')
        times = results.get(name,{}).get('ms',[])+[ms]
        results[name] = dict(pairs=pairs,queries=queries,ms=times,gallery_ms=median(times),
                             combined_ms=median(times)+sum(r[name]['ms'] for r in rows.values()))
    return results


def cohorts(wait_seconds):
    yield 'parcel2d',independent.load('parcel2d')['parcel2d']
    deadline = monotonic()+wait_seconds
    for i,(item,*_) in enumerate(independent.tampar_entries()):
        path = pair.REPORTS/f'tampar_independent{i}.bin'
        while not path.exists() or path.stat().st_size<item.compress_size+256:
            if monotonic()>=deadline:
                raise ValueError('Incomplete TAMPAR file '+path.name)
            sleep(2)
    yield 'tampar',independent.load('tampar')['tampar']


def run(wait_seconds=0):
    pair.harness.ensure_backend_stopped()
    sys.path.insert(0,str(pair.ROOT))
    sources = warehouse.sources()
    groups = {}
    folder = pair.REPORTS/('independent_'+uuid4().hex[:10])
    folder.mkdir()
    print(folder,flush=True)
    rows = {}
    with pair.harness.offline_models(),combined.combined.candidate() as base:
        import torch
        from backend.app.vision import box_analysis
        if not torch.cuda.is_available():
            raise RuntimeError('CUDA required')
        engines = [combined.Capture(box_analysis),combined.Capture(nested.Candidate(base))]
        with (folder/'rows.jsonl').open('x') as stream:
            for group,(images,raws,meta) in cohorts(wait_seconds):
                groups[group] = images,raws,meta
                for i,im in enumerate(images):
                    pair.harness.ensure_backend_stopped()
                    key = im['image_id']
                    frame = cv2.imdecode(np.frombuffer(raws[key],np.uint8),1)
                    if not rows:
                        for engine in engines:
                            pair.measure(engine,frame.copy(),torch)
                    row = dict(image=key,group=group,expected=im['boxes'],**meta[key],
                               expected_codes=None if group=='parcel2d' else [im['boxes'][0]['marker_id']])
                    for k in (i%2,1-i%2):
                        name = ('original','trial')[k]
                        row[name] = pair.evaluate(engines[k],frame,row['expected'],row['expected_codes'],torch)
                        combined.extra(row[name],engines[k].last)
                        row[name]['review'] = engines[k].last.get('scene_review',[])
                    rows[key] = row
                    print(key,len(row['expected']),len(row['trial']['matches']),warehouse.regression(row),flush=True)
                    stream.write(json.dumps(row,allow_nan=False)+'\n')
                    stream.flush()
        for detector in (box_analysis,base.detector):
            if getattr(detector,'_model',None) is not None:
                detector._model.to('cpu')
        torch.cuda.empty_cache()
        from backend.app.comparison import visual_similarity as vs
        subset = {k:r for k,r in rows.items() if r['group']=='tampar'}
        with vs.comparison_engine() as engine:
            results = compare(engine,vs,groups['tampar'],subset)
    if sources!=warehouse.sources():
        raise ValueError('Sources changed during audit')
    report = warehouse.assess(list(rows.values()),results)
    report.update(sources=sources,inventory_modified=False,comparison=results,
                  rows_sha256=sha256((folder/'rows.jsonl').read_bytes()).hexdigest(),
                  groups={k:warehouse.audit.summarize([r for r in rows.values() if r['group']==k]) for k in groups})
    if results:
        report['hint'] = guidance(groups['tampar'][0],subset,results['trial']['pairs'])
        report['identity'] = identity.compare(results['original']['queries'],results['trial']['queries'])
    if len({r['sha256'] for r in rows.values()})!=28:
        raise ValueError('Repeated public image')
    for group,summary in report['groups'].items():
        for problem in summary['regressions']:
            report['failures'][group+'_'+problem] += 1
    if report['failures']:
        report['status'] = 'hold'
    print(report['status'],report['failures'],report.get('identity'),report.get('hint'))
    (folder/'report.json').write_text(json.dumps(report,allow_nan=False,indent=2))


if __name__=='__main__':
    run()
