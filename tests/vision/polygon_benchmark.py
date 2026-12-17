"""Offline Package-seg mask and actual proposal benchmark. Attribution in README."""
from collections import Counter,defaultdict
from hashlib import sha256
import json
from time import perf_counter
from uuid import uuid4
from zipfile import ZipFile

import cv2
import numpy as np

import paired_audit as pair
import audit_summary
from polygon_regions import Segmenter,raster


def stats(truth,regions,shape,pairs):
    result = Counter(images=1,objects=len(truth),predicted=len(regions),matched=len(pairs),
                     extra=len(regions)-len(pairs),missed=len(truth)-len(pairs))
    counts = Counter(r.get('fallback') or 'polygon' for r in regions)
    for i,j in pairs:
        gt = np.zeros(shape[:2],np.uint8)
        cv2.fillPoly(gt,[truth[i]],1)
        box = raster(dict(bounds=regions[j]['bounds']),shape)
        mask = raster(regions[j],shape)
        values = []
        for key,m in [('box',box),('mask',mask)]:
            hit = int(np.count_nonzero(m & gt))
            excess = int(np.count_nonzero(m))-hit
            lost = int(np.count_nonzero(gt))-hit
            iou = hit/(hit+excess+lost)
            result[key+'_iou'] += iou
            result[key+'_background'] += excess
            result[key+'_lost'] += lost
            result[key+'_hit'] += hit
            result[key+'_above_50'] += int(iou>=.5)
            values.append(iou)
        result['improved'] += int(values[1]>values[0])
        result['worse'] += int(values[1]<values[0])
        result['lost_50'] += int(values[1]<.5<=values[0])
        result['gained_50'] += int(values[0]<.5<=values[1])
    return result,counts


def summarize(groups):
    report = {}
    for group,entries in groups.items():
        totals,counts = Counter(),Counter()
        for metrics,reasons,ms in entries:
            totals.update(metrics)
            counts.update(reasons)
        for kind in ('box','mask'):
            totals[kind+'_iou'] /= max(1,totals['matched'])
            hit = totals[kind+'_hit']
            totals[kind+'_retained'] = hit/max(1,hit+totals[kind+'_lost'])
        totals['background_reduction'] = 1-totals['mask_background']/max(1,totals['box_background'])
        totals['median_ms'],totals['p95_ms'] = np.percentile([v[2] for v in entries],[50,95]).tolist()
        report[group] = dict(metrics=totals,regions=counts)
    return report


def labels(archive,name,shape):
    h,w = shape[:2]
    path = name.replace('images/','labels/').replace('.jpg','.txt')
    polygons = []
    for line in archive.read(path).splitlines():
        if not line.strip():
            continue
        points = np.asarray(line.split()[1:],np.float64).reshape(-1,2)
        polygons.append(np.rint(points*[w-1,h-1]).astype(np.int32))
    return polygons


def run():
    pair.harness.ensure_backend_stopped()
    sources = pair.check_sources()
    folder = pair.REPORTS/('polygon_'+uuid4().hex[:10])
    folder.mkdir()
    print(folder,flush=True)
    archive = pair.REPORTS/'package-seg.zip'
    from parcel_probe import ARCHIVE,splits
    if sha256(archive.read_bytes()).hexdigest()!=ARCHIVE:
        raise ValueError('Wrong archive')
    previous = {}
    for path,group in [('paired_audit_58837cf5a5','external'),('frame_review_b22becc146','additional')]:
        for line in (pair.REPORTS/path/'rows.jsonl').read_bytes().splitlines():
            r = json.loads(line)
            if r['group']==group:
                audit_summary.score(r,'original')
                previous[r['sha256']] = r
    if len(previous)!=40:
        raise ValueError('Incomplete original predictions')
    groups = defaultdict(list)
    with pair.harness.offline_models(),ZipFile(archive) as z,(folder/'rows.jsonl').open('x') as stream:
        import torch
        torch.set_num_threads(2)
        cv2.setNumThreads(2)
        segmenter = Segmenter()
        test = sorted(splits(z)['test'],key=lambda a:sha256(a[0].encode()).digest())
        for i,(name,_) in enumerate(test):
            if i%25==0:
                pair.harness.ensure_backend_stopped()
                print(i,flush=True)
            raw = z.read(name)
            key = sha256(raw).hexdigest()
            frame = cv2.imdecode(np.frombuffer(raw,np.uint8),1)
            truth = labels(z,name,frame.shape)
            prompts = []
            for contour in truth:
                x,y,w,h = cv2.boundingRect(contour)
                prompts.append([x,y,x+w,y+h])
            cases = [('annotated',prompts,[(j,j) for j in range(len(truth))])]
            if key in previous:
                old = previous.pop(key)
                if len(truth)!=len(old['expected']) or old['size']!=list(frame.shape[1::-1]):
                    raise ValueError('Image or annotation drift')
                cases.append(('detector',old['original']['predicted'],old['original']['matches']))
            if i==0:
                segmenter.predict(frame,prompts[:1])
                torch.cuda.reset_peak_memory_stats()
            for group,boxes,matches in cases:
                torch.cuda.synchronize()
                start = perf_counter()
                regions = segmenter.predict(frame,boxes)
                torch.cuda.synchronize()
                elapsed = (perf_counter()-start)*1000
                values,reasons = stats(truth,regions,frame.shape,matches)
                groups[group].append((values,reasons,elapsed))
                stream.write(json.dumps(dict(group=group,sha256=key,metrics=values,regions=regions,
                                             matches=matches,ms=elapsed),allow_nan=False)+'\n')
                stream.flush()
        if previous or len(test)!=292 or sources!=pair.check_sources():
            raise ValueError('Partial audit')
        report = summarize(groups)
        report.update(peak_mib=torch.cuda.max_memory_allocated()/2**20,gpu=torch.cuda.get_device_name(),
                      source={n:sha256((pair.HERE/n).read_bytes()).hexdigest() for n in
                              ('polygon_regions.py','polygon_benchmark.py')},
                      scope='Package-seg test. IoU over matched objects only. Timing is extra segmentation cost.')
        (folder/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
        print('Completed',len(test))


if __name__=='__main__':
    run()
