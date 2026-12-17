"""Offline gallery with bounded, request-local scene reuse and one CPU prefetch."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np


def size(value):
    if isinstance(value,dict):
        return sum(map(size,value.values()))
    if isinstance(value,(list,tuple)):
        return sum(map(size,value))
    return getattr(value,'nbytes',0)


def evaluate(images,raws,masks,vs,engine,queries,budget=192*1024**2):
    def prepare(image):
        key = image['image_id']
        frame = cv2.imdecode(np.frombuffer(raws[key],np.uint8),1)
        if frame is None or frame.shape[:2]!=(image['height'],image['width']):
            raise ValueError('Wrong gallery image')
        # Only the original marker branch from the same analysis is permitted.
        markers = [dict(corners=c) for c in masks[key]]
        scene = vs.prepare_scene(frame,markers,image.get('exclusions',[]))
        vs.prepare_comparison_boxes(scene,image['boxes']+image.get('unmatched',[]))
        return scene

    scenes = OrderedDict()
    features = {}
    used = 0
    rows = []
    pairs = [(q['image'],q['box'],old,ref) for q in queries(images) for old,ref in q['references']]
    images_used = [im for current,_,old,_ in pairs for im in (current,old)]
    pending = {}
    with ThreadPoolExecutor(max_workers=1) as pool:
        def scene(n):
            nonlocal used
            image = images_used[n]
            key = image['image_id']
            for im in images_used[n:n+2]:
                k = im['image_id']
                if k not in scenes and k not in pending:
                    pending[k] = pool.submit(prepare,im)
            if key in scenes:
                scenes.move_to_end(key)
                return scenes[key][0]
            value = pending.pop(key).result()
            if key not in features:
                features[key] = engine.embed(value,image['boxes'])
            count = size(value)
            if count<=budget:
                while used+count>budget:
                    used -= scenes.popitem(last=False)[1][1]
                scenes[key] = value,count
                used += count
            return value

        for n,(current,box,old,ref) in enumerate(pairs):
            a,b = scene(2*n),scene(2*n+1)
            x,y = current['image_id'],old['image_id']
            i,j = box['box_id'],ref['box_id']
            value = vs.compare_regions(a,b,box,ref,features[x][i],features[y][j],engine.match_scenes(a,b))
            if value['outcome']=='new_candidate' and box['marker_id']==ref['marker_id']:
                value['outcome']='not_evaluable'
            rows.append(dict(pair=[x,i,y,j],same_physical=box['physical_id']==ref['physical_id'],
                             runtime_error=False,**{key:value[key] for key in
                             ('outcome','appearance','inliers','evaluation_status')}))
    return rows
