"""Replay paired recognition into the unchanged identity scorer using recorded mask coordinates."""
from collections import Counter,defaultdict
from hashlib import sha256
from pathlib import Path
import argparse
import json
import sys
from time import perf_counter

import cv2

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import combined_audit
import predicted_comparison as replay
import reference_order as rank
import paired_audit as pair


def decisions(pairs,images):
    by_pair = {tuple(v['pair']):v for v in pairs}
    output = {}
    for query in pair.harness.make_queries(images):
        image = query['image']
        query['image'] = dict(image,boxes=image['boxes']+image['unmatched'])
        info = pair.harness.query_result(query,by_pair)
        candidates = [by_pair[(image['image_id'],query['box']['box_id'],old['image_id'],box['box_id'])]
                      for old,box in query['references']]
        # The baseline rank is the smaller cosine, followed by geometric support.
        # The experimental tie breaker is deliberately not used.
        first = rank.order(candidates)[0]
        if first is None or info['runtime_error']:
            raise ValueError('Unmeasurable reference')
        output[info['query_id']] = dict(truth=info['truth'],correct=candidates[first]['same_physical'],
            manual=info['manual_review'],false_auto_new=info['false_auto_new'])
    return output


def compare(a,b):
    if a.keys()!=b.keys():
        raise ValueError('Different queries')
    stats = Counter(queries=len(a),repeat=0,novel=0,original_correct=0,trial_correct=0,
                    lost=0,gained=0,manual=0,false_auto_new=0)
    for key,base in a.items():
        new = b[key]
        if base['truth']!=new['truth']:
            raise ValueError('Identity changed')
        stats.update(manual=int(new['manual']),false_auto_new=int(new['false_auto_new']))
        if base['truth']=='repeat':
            stats.update(repeat=1,original_correct=int(base['correct']),trial_correct=int(new['correct']),
                         lost=int(base['correct'] and not new['correct']),
                         gained=int(new['correct'] and not base['correct']))
        else:
            stats['novel'] += 1
    return stats


def evaluate(images,raws,results,name,vs,engine,*,cached=False):
    masks = {}
    inputs = []
    for im in images:
        det = results[im['image_id']][name]
        inputs.append(replay.replace_boxes(im,det))
        masks[im['image_id']] = det['masks']

    def provider(frame,original,im):
        corners = masks[im['image_id']]
        if [m['corners'] for m in original]!=corners:
            raise ValueError('Changed comparison mask')
        return [dict(corners=c) for c in corners]

    vs._FEATURE_CACHE.clear()
    vs._MATCH_CACHE.clear()
    start = perf_counter()
    if cached:
        import gallery
        from backbone import GalleryEngine
        if any(results[k]['original']['masks']!=v for k,v in masks.items()):
            raise ValueError('Changed comparison mask')
        rows = gallery.evaluate(inputs,raws,masks,vs,GalleryEngine(engine),pair.harness.make_queries)
    else:
        rows = rank.alternate(dict(images=inputs),raws,vs,engine,forward=True,marker_provider=provider)
    elapsed = (perf_counter()-start)*1000
    return rows,decisions(rows,inputs),round(elapsed,2)


def main(folder):
    pair.harness.ensure_backend_stopped()
    meta = json.loads((folder/'summary.json').read_bytes())
    raw = (folder/'rows.jsonl').read_bytes()
    if sha256(raw).hexdigest()!=meta['rows_sha256'] or combined_audit.sources()!=meta['sources']:
        raise ValueError('Changed measurements or code')
    by_key = {row['sha256']:row for row in map(json.loads,raw.splitlines())}
    data = defaultdict(list)
    raws = defaultdict(dict)
    results = defaultdict(dict)
    for group,frame,im,key in combined_audit.samples():
        row = by_key.pop(key)
        if row['group']!=group or row['image']!=im['image_id']:
            raise ValueError('Unexpected group')
        if group=='history_stress':
            continue
        ok,png = cv2.imencode('.png',frame)
        if not ok:
            raise ValueError('Lossless encoding failed')
        data[group].append(im)
        raws[group][im['image_id']] = png.tobytes()
        results[group][im['image_id']] = row
    if by_key:
        raise ValueError('Missing samples')
    sys.path.insert(0,str(pair.ROOT))
    report = {}
    with pair.harness.offline_models():
        from backend.app.comparison import visual_similarity as vs
        with vs.comparison_engine() as engine:
            for j,(group,images) in enumerate(data.items()):
                pair.harness.ensure_backend_stopped()
                measures = {}
                for k in (j%2,1-j%2):
                    name = ('original','trial')[k]
                    measures[name] = evaluate(images,raws[group],results[group],name,vs,engine)
                    print(group,name,measures[name][-1],flush=True)
                a,old,ms0 = measures['original']
                b,new,ms1 = measures['trial']
                stats = compare(old,new)
                stats.update(pairs=len(b),lost_suspicions=0,new_false_suspicions=0,
                             same_suspected=0,different_suspected=0)
                for p,q in zip(a,b,strict=True):
                    if p['pair']!=q['pair'] or p['same_physical']!=q['same_physical']:
                        raise ValueError('Pair mismatch')
                    same = p['same_physical']
                    before = p['outcome']=='suspected_duplicate'
                    after = q['outcome']=='suspected_duplicate'
                    stats.update(lost_suspicions=int(same and before and not after),
                                 new_false_suspicions=int(not same and after and not before),
                                 same_suspected=int(same and after),different_suspected=int(not same and after))
                report[group] = dict(stats=stats,original=old,trial=new,
                                     original_gallery_ms=ms0,trial_gallery_ms=ms1)
                print(stats,flush=True)
    report.update(source=meta['rows_sha256'],scope='Fixed offline gallery. Cold startup affects first group. No deployment.')
    with (folder/'identity.json').open('x',encoding='utf8') as out:
        json.dump(report,out,indent=2,allow_nan=False)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    main(parser.parse_args().folder)
