"""Review queue order only. Never mark a duplicate, suppress a warning or change inventory."""
from collections import Counter, defaultdict, OrderedDict
from hashlib import sha256
import json
import math
import sys
from uuid import uuid4

import paired_audit as pair


def order(candidates):
    """Return indices of current and experimental first references. No access to identity labels."""
    if not candidates:
        return None,None
    for row in candidates:
        if row.get('runtime_error') or any(not math.isfinite(row['appearance'][k])
                                           for k in ('original','masked')):
            return None,None

    def similarity(i):
        scores = candidates[i]['appearance']
        return min(scores['original'],scores['masked'])

    ranked = sorted(range(len(candidates)),key=lambda i:(similarity(i),candidates[i]['inliers']),reverse=True)
    first = ranked[0]
    close = [i for i in ranked if similarity(first)-similarity(i)<.05]
    if len(close)<2 or any(candidates[i]['evaluation_status']!='usable' or
                           candidates[i]['inliers']<12 or similarity(i)<.60 or
                           candidates[i]['outcome']=='new_candidate' for i in close):
        return first,first
    return first,max(close,key=lambda i:candidates[i]['inliers'])


def score(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row['pair'][:2])].append(row)
    counts = Counter(pairs=len(rows),repeat=0,novel=0,original_correct=0,trial_correct=0,
                     lost=0,gained=0,changed_novel=0,unusable=0)
    for group in groups.values():
        data = [{k:r[k] for k in ('appearance','inliers','evaluation_status','outcome','runtime_error')}
                for r in group]
        before,after = order(data)
        if before is None:
            counts['unusable'] += 1
            continue
        if not any(r['same_physical'] for r in group):
            counts.update(novel=1,changed_novel=int(before!=after))
            continue
        old,new = group[before]['same_physical'],group[after]['same_physical']
        counts.update(repeat=1,original_correct=int(old),trial_correct=int(new),
                      gained=int(new and not old),lost=int(old and not new))
    return counts


def alternate(dataset,raws,vs,engine,*,forward=False,marker_provider=None):
    import numpy as np
    import cv2
    scene_cache = OrderedDict()
    features = {}

    def scene(image):
        key = image['image_id']
        if key not in scene_cache:
            frame = cv2.imdecode(np.frombuffer(raws[key],np.uint8),cv2.IMREAD_COLOR)
            params = cv2.aruco.DetectorParameters()
            params.maxErroneousBitsInBorderRate = 0.
            dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
            corners,_,_ = cv2.aruco.ArucoDetector(dictionary,params).detectMarkers(
                cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY))
            markers = [dict(corners=c.reshape(4,2).tolist()) for c in corners]
            if marker_provider is not None:
                markers = marker_provider(frame,markers,image)
            value = vs.prepare_scene(frame,markers,image.get('exclusions',[]))
            vs.prepare_comparison_boxes(value,image['boxes']+image.get('unmatched',[]))
            scene_cache[key] = value
            if key not in features:
                features[key] = engine.embed(value,image['boxes'])
            while len(scene_cache)>6:
                scene_cache.popitem(last=False)
        scene_cache.move_to_end(key)
        return scene_cache[key]

    rows = []
    images = dataset['images'] if forward else list(reversed(dataset['images']))
    for query in pair.harness.make_queries(images):
        current,box = query['image'],query['box']
        for old,ref in query['references']:
            a,b = scene(current),scene(old)
            x,y = current['image_id'],old['image_id']
            i,j = box['box_id'],ref['box_id']
            value = vs.compare_regions(a,b,box,ref,features[x][i],features[y][j],engine.match_scenes(a,b))
            if value['outcome']=='new_candidate' and box['marker_id']==ref['marker_id']:
                value['outcome']='not_evaluable'
            rows.append(dict(pair=[x,i,y,j],same_physical=box['physical_id']==ref['physical_id'],
                             runtime_error=False,**{key:value[key] for key in
                             ('outcome','appearance','inliers','evaluation_status')}))
    return rows


def main():
    sys.path.insert(0,str(pair.ROOT))
    import markerless_20261117 as markerless
    pair.harness.ensure_backend_stopped()
    sources = pair.check_sources()
    target = pair.REPORTS/('reference_order_'+uuid4().hex[:10])
    target.mkdir()
    print(target,flush=True)
    report = dict(scope='First reference on repeat queries, reviewed regions, unchanged decisions.',
                  script_sha256=sha256((pair.HERE/'reference_order.py').read_bytes()).hexdigest())
    with pair.harness.offline_models():
        from backend.app.comparison import visual_similarity as vs
        with vs.comparison_engine() as engine:
            for group,path,previous in [
                    ('camera','real_camera_20261117.json','20261216_112032_1e2ae4ad'),
                    ('synthetic','synthetic_20261113.json','20261216_112210_15294d22')]:
                fixture = pair.HERE/'datasets'/path
                original = json.loads((pair.ROOT/'docs'/('cv_acceptance_'+previous)/'results.json').read_bytes())
                if (sha256(fixture.read_bytes()).hexdigest()!=original['dataset_sha256'] or
                    original['source_sha256']['backend/app/comparison/visual_similarity.py']!=
                        sources['backend/app/comparison/visual_similarity.py']):
                    raise ValueError('Fixture or comparison source changed')
                data,raws,_ = (markerless.validate(fixture,pair.harness,False) if group=='camera'
                               else pair.harness.validate_dataset(fixture))
                rows = alternate(data,raws,vs,engine)
                (target/(group+'.json')).write_text(json.dumps(rows,indent=2,allow_nan=False))
                report[group] = dict(first=score(original['pairs']),last=score(rows))
                print(group,report[group],flush=True)
    if sources!=pair.check_sources():
        raise ValueError('Source changed during evaluation')
    (target/'summary.json').write_text(json.dumps(report,indent=2))


if __name__=='__main__':
    main()
