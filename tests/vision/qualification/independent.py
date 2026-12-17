"""Frozen public validation cohorts, separate from development images."""
from hashlib import sha256
import json
from zipfile import ZipFile
import cv2
import numpy as np

import parcel2d as p
import tampar as t


def parcel_entries():
    with ZipFile(p.part('index')) as z,p.part('labels').open('rb') as labels:
        meta = json.loads(p.read(labels,z.getinfo('parcel2d_real/parcel2d_real_validation.json'),
                                 p.RANGES['labels'][0]))
        by_name = {'parcel2d_real/'+r['file_name']:r for r in meta['images']}
        prior = {im['id'] for im,_,_ in p.samples()}
        for item in z.infolist():
            if item.filename in by_name:
                im = by_name[item.filename]
                if im['id'] not in prior:
                    yield item,im,[r for r in meta['annotations'] if r['image_id']==im['id']]


def tampar_entries():
    index = t.index()
    meta = json.loads(t.member(index['tampar/tampar_test.json'],'labels'))
    for code in range(14,18):
        for scene in ('base','floor','table'):
            prefix = f'tampar/test/{scene}/id_{code}_'
            path = min(s for s in index if s.startswith(prefix) and s.endswith('.jpg'))
            im, = [r for r in meta['images'] if 'tampar/'+r['file_name']==path]
            ann, = [r for r in meta['annotations'] if r['image_id']==im['id']]
            yield index[path],im,ann,code


def load(cohort=None):
    known = {sha256(raw).digest() for *_,raw in t.samples()}
    known.update(sha256(raw).digest() for _,raw,_ in p.samples())
    groups = {}
    for name,entries in [('parcel2d',list(parcel_entries())[:16]),('tampar',list(tampar_entries()))]:
        if cohort and name!=cohort:
            continue
        images,raws,source = [],{},{}
        for i,entry in enumerate(entries):
            item,im = entry[:2]
            if name=='parcel2d':
                offset = item.header_offset+p.RANGES['index'][0]
                with (p.ROOT/f'parcel2d_independent{i}.bin').open('rb') as stream:
                    raw = p.read(stream,item,offset)
                annotations,code = entry[2],None
            else:
                raw = t.member(item,'independent'+str(i))
                annotations,code = [entry[2]],entry[3]
            digest = sha256(raw)
            if digest.digest() in known:
                raise ValueError('Repeated source')
            known.add(digest.digest())
            frame = cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR|cv2.IMREAD_IGNORE_ORIENTATION)
            w,h = im['width'],im['height']
            if frame.shape[:2]!=(h,w) or w*3!=h*4:
                raise ValueError('Image mismatch')
            if w!=1280:
                frame = cv2.resize(frame,(1280,960),interpolation=cv2.INTER_AREA)
            ok,png = cv2.imencode('.png',frame)
            if not ok:
                raise ValueError('Image conversion failed')
            boxes = []
            for j,a in enumerate(annotations):
                if a['iscrowd'] or a.get('bbox_mode',1)!=1:
                    raise ValueError('Unsupported label')
                x,y,bw,bh = a['bbox']
                bounds = [round(v*1280/w) for v in (x,y,x+bw,y+bh)]
                boxes.append(dict(box_id=str(j+1),physical_id=str(code) if code else None,
                                  marker_id=code,bounds=bounds))
            key = name+'-'+str(im['id'])
            images.append(dict(image_id=key,width=1280,height=960,boxes=boxes))
            raws[key] = png.tobytes()
            source[key] = dict(file=item.filename,sha256=digest.hexdigest())
        if name=='tampar':
            images.sort(key=lambda im:'/base/' not in source[im['image_id']]['file'])
        groups[name] = images,raws,source
    if not groups or any(len(v[1])!={'parcel2d':16,'tampar':12}[name] for name,v in groups.items()):
        raise ValueError('Incomplete data')
    return groups
