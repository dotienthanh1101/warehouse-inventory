"""Create a self-contained local review page. Images are only embedded on explicit export."""
import argparse
from itertools import combinations
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
import sys
from time import perf_counter
from uuid import uuid4

import cv2
import numpy as np

import paired_audit as pair
from polygon_regions import Segmenter,raster


def package(frame,regions):
    h,w = frame.shape[:2]
    ok,png = cv2.imencode('.png',frame)
    if not ok:
        raise ValueError('PNG failure')
    return dict(format='warehouse-polygon-v1',height=h,width=w,regions=regions,
                image='data:image/png;base64,'+b64encode(png).decode('ascii'))


def export(folder,data):
    template = (pair.HERE/'polygon_review.html').read_text(encoding='utf8')
    content = json.dumps(data,allow_nan=False).replace('<',r'\u003c')
    html = template.replace('application/json">null</script>', 'application/json">'+content+'</script>')
    if html==template:
        raise ValueError('Missing JSON slot')
    with (folder/'review.html').open('x',encoding='utf8') as output:
        output.write(html)
    with (folder/'review.json').open('x',encoding='utf8') as output:
        output.write(content)


def validate_rings(rings):
    if not isinstance(rings,list) or len(rings)>24 or sum(map(len,rings))>320:
        raise ValueError('Excessive complexity')
    edges = []
    for ring in rings:
        if (len(ring)<3 or any(len(p)!=2 or any(type(n) is not int for n in p) for p in ring)
                or len({tuple(p) for p in ring})!=len(ring)):
            raise ValueError('Invalid vertices')
        if not sum(p[0]*q[1]-p[1]*q[0] for p,q in zip(ring,ring[1:]+ring[:1])):
            raise ValueError('Zero area')
        edges.extend(zip(ring,ring[1:]+ring[:1]))

    def orientation(a,b,c):
        return (b[0]-a[0])*(c[1]-a[1])-(c[0]-a[0])*(b[1]-a[1])

    for (a,b),(c,d) in combinations(edges,2):
        if a is c or a is d or b is c or b is d:
            continue
        if any(max(a[k],b[k])<min(c[k],d[k]) or max(c[k],d[k])<min(a[k],b[k]) for k in (0,1)):
            continue
        if (orientation(a,b,c)*orientation(a,b,d)<=0 and orientation(c,d,a)*orientation(c,d,b)<=0):
            raise ValueError('Crossing edges')


def validate_edit(source,edited):
    if any(edited[k]!=source[k] for k in ('image','width','height','format')):
        raise ValueError('Different image')
    masks = []
    for before,after in zip(source['regions'],edited['regions'],strict=True):
        if before['bounds']!=after['bounds']:
            raise ValueError('Original box changed')
        validate_rings(after['polygon'])
        mask = raster(after,(source['height'],source['width']))
        if not np.any(mask):
            raise ValueError('Empty edit')
        masks.append(mask)
    return masks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image',type=Path,nargs='?')
    parser.add_argument('--edit',type=Path)
    parser.add_argument('--source',type=Path)
    parser.add_argument('--light',type=Path,help='Local directory from polygon_light.py')
    args = parser.parse_args()
    folder = pair.REPORTS/('polygon_demo_'+uuid4().hex[:10])
    if args.edit:
        if not args.source:
            parser.error('--source required with --edit')
        masks = validate_edit(json.loads(args.source.read_bytes()),json.loads(args.edit.read_bytes()))
        folder.mkdir()
        for i,mask in enumerate(masks):
            ok,encoded = cv2.imencode('.png',mask*255)
            if not ok:
                raise ValueError('PNG failure')
            (folder/f'mask_{i+1}.png').write_bytes(encoded.tobytes())
        print(folder)
        return
    sys.path.insert(0,str(pair.ROOT))
    pair.harness.ensure_backend_stopped()
    pair.check_sources()
    if args.image:
        raw = args.image.read_bytes()
    else:
        _,raws,_ = pair.harness.validate_dataset(pair.HERE/'datasets/synthetic_20261113.json')
        raw = raws['img-03']
    frame = cv2.imdecode(np.frombuffer(raw,np.uint8),1)
    if frame is None:
        raise ValueError('Cannot decode input')
    with pair.harness.offline_models():
        import torch
        from backend.app.vision import box_analysis
        if not torch.cuda.is_available():
            raise RuntimeError('CUDA required')
        elapsed,result = pair.measure(box_analysis,frame,torch)
        boxes = [b['bounds'] for b in result['boxes']]
        if not args.light:
            if getattr(box_analysis,'_model',None) is not None:
                box_analysis._model.to('cpu')
            torch.cuda.empty_cache()
        start = perf_counter()
        if args.light:
            from polygon_light import LightSegmenter
            segmenter = LightSegmenter(args.light)
        else:
            segmenter = Segmenter()
        regions = segmenter.predict(frame,boxes,result['markers'])
        for region in regions:
            try:
                validate_rings(region['polygon'])
            except ValueError:
                region.update(polygon=[],fallback='topology')
        ms = (perf_counter()-start)*1000
    folder.mkdir()
    export(folder,package(frame,regions))
    (folder/'summary.json').write_text(json.dumps(dict(sha256=sha256(raw).hexdigest(),
        original_boxes=boxes,source='user' if args.image else 'synthetic img-03',
        detection_cold_ms=elapsed,segmentation_cold_ms=ms,
        model='local_cnn' if args.light else 'SlimSAM',
        polygons=sum(bool(r['polygon']) for r in regions)),indent=2))
    print(folder)


if __name__=='__main__':
    main()
