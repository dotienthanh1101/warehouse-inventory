"""Known-area occlusion stress test. Generates in-memory fixtures from Package-seg."""
import argparse
from pathlib import Path
from hashlib import sha256
import json
from uuid import uuid4
from zipfile import ZipFile
import cv2
import numpy as np

import paired_audit as pair
from polygon_benchmark import labels
from polygon_regions import Segmenter,raster
from polygon_support import visible_region


def examples(z, test):
    for name,boxes in test:
        if not boxes:
            continue
        image = cv2.imdecode(np.frombuffer(z.read(name),np.uint8),1)
        points = max(labels(z,name,image.shape),key=cv2.contourArea)
        x,y,w,h = cv2.boundingRect(points)
        if min(w,h)<100:
            continue
        valid = np.zeros(image.shape[:2],np.uint8)
        cv2.fillPoly(valid,[points],1)
        image[valid==0] = 110
        side = 320/max(w,h)
        dims = (round(w*side),round(h*side))
        patch = cv2.resize(image[y:y+h,x:x+w],dims)
        mask = cv2.resize(valid[y:y+h,x:x+w],dims,interpolation=cv2.INTER_NEAREST)
        yield patch,mask


def cover(patch,mask,level,slope):
    # Oblique edge of a foreground panel. Choose its offset from true object pixel ranks.
    h,w = mask.shape
    frame = np.full((448,448,3),110,np.uint8)
    y,x = (448-h)//2,(448-w)//2
    frame[y:y+h,x:x+w] = patch
    full = np.zeros((448,448),np.uint8)
    full[y:y+h,x:x+w] = mask
    yy,xx = np.indices(full.shape)
    distance = xx+slope*yy
    front = np.zeros_like(full)
    if level:
        cut = np.quantile(distance[full>0],1-level/100)
        front = (distance>=cut).astype(np.uint8)
        frame[front>0] = (68,145,200)
    return frame,[x,y,x+w,y+h],full,front


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--light',type=Path)
    args = parser.parse_args()
    pair.harness.ensure_backend_stopped()
    from parcel_probe import ARCHIVE,splits
    archive = pair.REPORTS/'package-seg.zip'
    if sha256(archive.read_bytes()).hexdigest()!=ARCHIVE:
        raise ValueError('Unexpected data')
    with pair.harness.offline_models(),ZipFile(archive) as z:
        if args.light:
            import torch
            from polygon_light import LightSegmenter
            torch.set_num_threads(1)
            model = LightSegmenter(args.light)
        else:
            model = Segmenter()
        data = sorted(splits(z)['test'],key=lambda r:sha256(r[0].encode()).digest())
        rows = []
        for i,(patch,mask) in enumerate(examples(z,data)):
            if i==5:
                break
            print(i,flush=True)
            for level in range(0,100,10):
                frame,bounds,full,front = cover(patch,mask,level,.47 if i%2 else -.47)
                target = full & (1-front)
                boxes = [bounds]
                if level:
                    x,y,w,h = cv2.boundingRect(front)
                    boxes.append([x,y,x+w,y+h])
                pred = model.predict(frame,boxes)
                row = dict(level=level,item=i,actual_hidden=1-float(target.sum()/full.sum()),
                           polygons=sum(bool(r['polygon']) for r in pred))
                for kind,regions in [('box',[dict(bounds=b) for b in boxes]),('mask',pred)]:
                    visible = visible_region(regions[0],regions[1:],frame.shape)
                    hit = int((visible & target).sum())
                    row[kind] = dict(iou=hit/int((visible | target).sum()),
                                     retained=hit/int(target.sum()),leak=int((visible & front).sum()))
                rows.append(row)
    if len(rows)!=50:
        raise ValueError('Incomplete fixtures')
    report = {}
    for level in range(0,100,10):
        subset = [r for r in rows if r['level']==level]
        report[level] = {kind:{metric:float(np.mean([r[kind][metric] for r in subset]))
                              for metric in ('iou','retained','leak')} for kind in ('box','mask')}
    dest = pair.REPORTS/('polygon_occlusion_'+uuid4().hex[:10]+'.json')
    with dest.open('x') as f:
        json.dump(dict(scope='5 objects x 10 occlusion levels. Visible area only. Known input boxes.',
                       model='local_cnn' if args.light else 'SlimSAM',
                       summary=report,rows=rows),f,indent=2)
    print(dest)


if __name__=='__main__':
    run()
