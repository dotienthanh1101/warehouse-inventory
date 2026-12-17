"""Use instance masks on both DINOv2 crops and LoFTR endpoints in an offline process."""
import argparse
from pathlib import Path
from collections import Counter
from hashlib import sha256
import json
import sys
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

import cv2
import numpy as np

import markerless_20261117 as markerless
import paired_audit as pair
import predicted_comparison as comparison
from polygon_regions import Segmenter,covers,raster
from polygon_support import visible_region


def mask_filter(original):
    def exclude(mask,scene,box,left=0,top=0):
        boxes = scene.get('comparison_boxes',[])
        if not isinstance(box,dict) or not any(b.get('polygon') for b in boxes):
            return original(mask,scene,box,left,top)
        height,width = mask.shape
        valid = scene.setdefault('_polygon_support',{})
        key = box['box_id']
        if key not in valid:
            shape = scene['image'].shape
            valid[key] = visible_region(box,[b for b in boxes if b['box_id']!=key],shape)
        mask[valid[key][top:top+height,left:left+width]==0] = 0
        return mask
    return exclude


def markers(frame):
    settings = cv2.aruco.DetectorParameters()
    settings.maxErroneousBitsInBorderRate = 0.
    detector = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250),settings)
    pts,ids,_ = detector.detectMarkers(cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY))
    return [] if ids is None else [dict(marker_id=int(mid),corners=points.reshape(4,2).tolist())
                                   for mid,points in zip(ids.flatten(),pts,strict=True)]


def owners(frame,regions,found,det,labels):
    masks = [raster(r,frame.shape) for r in regions]
    assigned = [[] for _ in regions]
    for marker in found:
        matches = [j for j,mask in enumerate(masks) if covers(mask,marker['corners'])]
        if len(matches)==1:
            assigned[matches[0]].append(marker['marker_id'])
    proposed = [v[0] if len(set(v))==1 else None for v in assigned]
    totals = Counter()
    for i,j in det['matches']:
        target = labels[i].get('marker_id')
        if target is not None:
            totals.update(checked=1,original_correct=int(det['assigned'][j]==target),
                          polygon_correct=int(proposed[j]==target),
                          polygon_wrong=int(proposed[j] is not None and proposed[j]!=target),
                          pending=int(proposed[j] is None))
    valid = {j for _,j in det['matches']}
    totals['assigned_extra'] = sum(v is not None and j not in valid for j,v in enumerate(proposed))
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--light',type=Path)
    args = parser.parse_args()
    sys.path.insert(0,str(pair.ROOT))
    pair.harness.ensure_backend_stopped()
    sources = pair.check_sources()
    dest = pair.REPORTS/('polygon_compare_'+uuid4().hex[:10])
    dest.mkdir()
    print(dest,flush=True)
    fixtures = pair.HERE/'datasets'
    tests = dict(camera=markerless.validate(fixtures/'real_camera_20261117.json',pair.harness,False),
                 control=pair.harness.validate_dataset(fixtures/'synthetic_20261113.json'))
    groups = {}
    report = dict(scope='Predicted boxes, original marker decisions. Polygon ownership scored separately.',
                  model='local_cnn' if args.light else 'SlimSAM')
    with pair.harness.offline_models():
        import torch
        torch.set_num_threads(2)
        cv2.setNumThreads(2)
        if args.light:
            from polygon_light import LightSegmenter
            segmenter = LightSegmenter(args.light)
        else:
            segmenter = Segmenter()
        for group,(data,raws,_) in tests.items():
            path = 'verify_parallel_81804c6e31' if group=='camera' else 'small_code_1c196ee16e'
            rows = comparison.read_rows(pair.REPORTS/path,group)
            regions = {}
            stats = Counter()
            times = []
            for raw in raws.values():
                frame = cv2.imdecode(np.frombuffer(raw,np.uint8),1)
                key = sha256(raw if group=='camera' else frame.tobytes()).hexdigest()
                row = rows[key]
                det = row['original']
                found = markers(frame)
                if Counter(m['marker_id'] for m in found)!=Counter(det['marker_ids']):
                    raise ValueError('Different marker IDs')
                torch.cuda.synchronize()
                start = perf_counter()
                output = segmenter.predict(frame,det['predicted'],found)
                torch.cuda.synchronize()
                times.append(1000*(perf_counter()-start))
                regions[key] = output
                stats.update(owners(frame,output,found,det,row['expected']))
                stats.update(boxes=len(output),polygons=sum(bool(r['polygon']) for r in output))
            groups[group] = rows,regions
            (dest/(group+'_regions.json')).write_text(json.dumps(regions))
            report[group] = dict(markers=stats,median_extra_ms=float(np.median(times)))
            print(group,stats,flush=True)
        del segmenter
        torch.cuda.empty_cache()
        from backend.app.comparison import visual_similarity as vs
        with vs.comparison_engine() as engine:
            for group,(data,raws,_) in tests.items():
                rows,regions = groups[group]
                baseline = json.loads((pair.REPORTS/'predicted_comparison_a82d78ff35'/(
                                      group+'_original.json')).read_bytes())
                with patch.object(vs,'exclude_shared',mask_filter(vs.exclude_shared)):
                    result,pairs = comparison.measure(group,data,raws,rows,engine,vs,'original',regions)
                if [r['pair'] for r in baseline]!=[r['pair'] for r in pairs]:
                    raise ValueError('Different reference order')
                lost = [a['pair'] for a,b in zip(baseline,pairs) if a['same_physical']
                        and a['outcome']=='suspected_duplicate' and b['outcome']!='suspected_duplicate']
                report[group].update(trial=result,lost_suspicions=lost,
                    original=json.loads((pair.REPORTS/'predicted_comparison_a82d78ff35/summary.json').read_bytes())[group]['original'])
                (dest/(group+'_pairs.json')).write_text(json.dumps(pairs,allow_nan=False))
                print(group,result,flush=True)
    if sources!=pair.check_sources():
        raise ValueError('Source changed')
    (dest/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))


if __name__=='__main__':
    main()
