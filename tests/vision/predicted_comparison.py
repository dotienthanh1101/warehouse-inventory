"""Compare stored automatic boxes rather than annotated crops, without writing inventory."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
import sys
from uuid import uuid4

import cv2

import audit_summary as audit
import markerless_20261117 as markerless
import paired_audit as pair
import reference_order as ranking
import small_code_trial
import parallel_codes
import late_codes


def read_rows(folder, group):
    summary = json.loads((folder/'summary.json').read_bytes())
    rows = [json.loads(line) for line in (folder/'rows.jsonl').read_bytes().splitlines()]
    selected = [r for r in rows if r['group']==group]
    if summary[group]!=audit.summarize(selected):
        raise ValueError('Unexpected detection summary')
    return {r['sha256']:r for r in selected}


def replace_boxes(image, detection):
    if len(detection['matches'])!=len(image['boxes']):
        raise ValueError('Missing query or reference object')
    changed = deepcopy(image)
    used = set()
    for i,j in detection['matches']:
        changed['boxes'][i].update(bounds=detection['predicted'][j],marker_id=detection['assigned'][j])
        used.add(j)
    changed['unmatched'] = [dict(box_id='extra-'+str(j),bounds=box)
                            for j,box in enumerate(detection['predicted']) if j not in used]
    return changed


def measure(group, data, raws, rows, engine, vs, name,regions=None):
    images = []
    remaining = dict(rows)
    expected = {}
    for im in data['images']:
        raw = raws[im['image_id']]
        if group=='camera':
            digest = sha256(raw).hexdigest()
        else:
            import numpy as np
            digest = sha256(cv2.imdecode(np.frombuffer(raw,np.uint8),1).tobytes()).hexdigest()
        row = remaining.pop(digest)
        if row['expected']!=json.loads(json.dumps(im['boxes'])):
            raise ValueError('Image labels changed')
        det = row[name]
        expected[im['image_id']] = len(det['marker_ids'])
        image = replace_boxes(im,det)
        if regions is not None:
            indexed = {box['box_id']:j for i,j in det['matches'] for box in [im['boxes'][i]]}
            for box in image['boxes']:
                box['polygon'] = regions[digest][indexed[box['box_id']]]['polygon']
            for box in image['unmatched']:
                box['polygon'] = regions[digest][int(box['box_id'].split('-')[1])]['polygon']
        images.append(image)
    if remaining:
        raise ValueError('Missing images')

    def masks(frame,original,im):
        markers = list(original)
        if name=='trial':
            for _,pts in parallel_codes.read_extra(frame):
                if not any(late_codes.overlap(pts,m['corners']) for m in original):
                    markers.append(dict(corners=pts.tolist()))
        if len(markers)!=expected[im['image_id']]:
            raise ValueError('Inconsistent marker masks')
        return markers

    pairs = ranking.alternate(dict(images=images),raws,vs,engine,forward=True,marker_provider=masks)
    lookup = {tuple(r['pair']):r for r in pairs}
    queries = []
    for q in pair.harness.make_queries(images):
        q['image'] = dict(q['image'],boxes=q['image']['boxes']+q['image']['unmatched'])
        queries.append(pair.harness.query_result(q,lookup))
    result = dict(order=ranking.score(pairs),
                  false_auto_new=sum(q['false_auto_new'] for q in queries),
                  manual=sum(q['manual_review'] for q in queries),
                  unmatched=sum(len(im['unmatched']) for im in images),
                  same_suspected=sum(r['same_physical'] and r['outcome']=='suspected_duplicate' for r in pairs),
                  different_suspected=sum(not r['same_physical'] and r['outcome']=='suspected_duplicate' for r in pairs))
    return result, pairs


def main():
    sys.path.insert(0,str(pair.ROOT))
    pair.harness.ensure_backend_stopped()
    sources = pair.check_sources()
    target = pair.REPORTS/('predicted_comparison_'+uuid4().hex[:10])
    target.mkdir()
    print(target,flush=True)
    datasets = pair.HERE/'datasets'
    camera = markerless.validate(datasets/'real_camera_20261117.json',pair.harness,False)
    control = pair.harness.validate_dataset(datasets/'synthetic_20261113.json')
    small = dict(images=[])
    variants = {}
    for group,frame,im,_ in small_code_trial.cases():
        if group=='small':
            small['images'].append(im)
            ok,raw = cv2.imencode('.png',frame)
            if not ok:
                raise ValueError('Unable to preserve frame')
            variants[im['image_id']] = raw.tobytes()
    report = dict(scope='Fixed gallery with predicted boxes and codes. Unmatched boxes excluded from identity scoring.')
    with pair.harness.offline_models():
        from backend.app.comparison import visual_similarity as vs
        with vs.comparison_engine() as engine:
            for group,(data,raws,_) in [('camera',camera),('control',control),('small',(small,variants,None))]:
                folder = 'verify_parallel_81804c6e31' if group=='camera' else 'small_code_1c196ee16e'
                rows = read_rows(pair.REPORTS/folder,group)
                report[group] = {}
                for name in ('original','trial'):
                    result,pairs = measure(group,data,raws,rows,engine,vs,name)
                    report[group][name] = result
                    (target/(group+'_'+name+'.json')).write_text(json.dumps(pairs,allow_nan=False))
                    print(group,name,result,flush=True)
    if sources!=pair.check_sources():
        raise ValueError('Source changed')
    (target/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))


if __name__=='__main__':
    main()
