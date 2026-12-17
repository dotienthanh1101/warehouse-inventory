"""Compare two locally reviewed items with unchanged identity policy. No stock decisions."""
import argparse
from base64 import b64decode
import json
from pathlib import Path
import sys
from unittest.mock import patch

import cv2
import numpy as np

import paired_audit as pair
from polygon_demo import validate_edit
from polygon_comparison import mask_filter,markers
from polygon_regions import covers


def load(path,edited,index):
    source = json.loads(path.read_bytes())
    data = json.loads(edited.read_bytes()) if edited else source
    if data['format']!='warehouse-polygon-v1' or not data['image'].startswith('data:image/png;base64,'):
        raise ValueError('Expected polygon_demo output')
    raw = b64decode(data['image'].split(',',1)[1],validate=True)
    frame = cv2.imdecode(np.frombuffer(raw,np.uint8),1)
    if frame is None or frame.shape[:2]!=(data['height'],data['width']):
        raise ValueError('Resolution differs from review')
    if not 1<=index<=len(data['regions']):
        raise ValueError('Item number outside review')
    masks = validate_edit(source,data)
    found = markers(frame)
    groups = [[] for _ in masks]
    for marker in found:
        matches = [j for j,m in enumerate(masks) if covers(m,marker['corners'])]
        if len(matches)==1:
            groups[matches[0]].append(marker['marker_id'])
    boxes = [dict(box_id=str(i+1),bounds=r['bounds'],polygon=r['polygon'],
                  marker_id=ids[0] if len(set(ids))==1 else None)
             for i,(r,ids) in enumerate(zip(data['regions'],groups,strict=True))]
    return frame,boxes,found,index-1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('current',type=Path)
    parser.add_argument('previous',type=Path)
    for name in ('current','previous'):
        parser.add_argument('--'+name+'-edit',type=Path)
        parser.add_argument('--'+name+'-item',type=int,default=1)
    args = parser.parse_args()
    pair.harness.ensure_backend_stopped()
    pair.check_sources()
    sys.path.insert(0,str(pair.ROOT))
    first = load(args.current,args.current_edit,args.current_item)
    second = load(args.previous,args.previous_edit,args.previous_item)
    with pair.harness.offline_models():
        from backend.app.comparison import visual_similarity as vs
        with patch.object(vs,'exclude_shared',mask_filter(vs.exclude_shared)),vs.comparison_engine() as engine:
            def encode(item):
                frame,boxes,found,index = item
                scene = vs.prepare_scene(frame,found,[])
                vs.prepare_comparison_boxes(scene,boxes)
                box = boxes[index]
                features = engine.embed(scene,[box])[box['box_id']]
                return scene,box,features
            a,box,fa = encode(first)
            b,ref,fb = encode(second)
            result = vs.compare_regions(a,b,box,ref,fa,fb,engine.match_scenes(a,b))
            if result['outcome']=='new_candidate' and box['marker_id']==ref['marker_id']:
                result['outcome']='not_evaluable'
            print(json.dumps(dict(outcome=result['outcome'],appearance=result['appearance'],
                                  inliers=result['inliers'],quality=result['quality'],
                                  suggested_ids=[box['marker_id'],ref['marker_id']],
                                  manual_review=True,inventory_modified=False),indent=2,allow_nan=False))


if __name__=='__main__':
    main()
