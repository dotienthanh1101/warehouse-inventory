"""Check the frozen edge preview on separate single-parcel images."""
from hashlib import sha256
import json
from uuid import uuid4
import tampar_audit
import tampar
from overlap_audit import bench,combined_candidate,Hybrid,cv2,np,torch,pair
from edge_preview import EdgePreview
from polygon_regions import raster


def main():
    cv2.setNumThreads(1)
    torch.set_num_threads(1)
    images,raws,meta = tampar_audit.load()
    labels = {str(im['id']):ann for _,_,im,ann,_ in tampar.samples()}
    folder = pair.REPORTS/'tampar_35fc499b05'
    saved = json.loads((folder/'report.json').read_bytes())
    model = EdgePreview(Hybrid(combined_candidate.verified_model()))
    rows = []
    for image in images:
        key = image['image_id']
        record = saved['rows'][key]
        if record['sha256']!=meta[key]['sha256']:
            raise ValueError('Image changed')
        trial = record['trial']
        frame = cv2.imdecode(np.frombuffer(raws[key],np.uint8),1)
        truth = np.zeros(frame.shape[:2],np.uint8)
        for ring in labels[key]['segmentation']:
            points = np.rint(np.asarray(ring).reshape(-1,2)*1280/4032).astype(np.int32)
            cv2.fillPoly(truth,[points],1)
        markers = [dict(corners=points) for points in trial['masks']]
        regions = model.predict(frame,trial['predicted'],markers)
        _,j = trial['matches'][0]
        region = regions[j]
        row = dict(image=key,polygon=bool(region.get('polygon')))
        for name,item in [('rectangle',dict(bounds=region['bounds'])),('preview',region)]:
            mask = raster(item,frame.shape)
            row[name] = int((mask & truth).sum())/int((mask | truth).sum())
        rows.append(row)
    result = dict(rows=rows,improved=sum(r['preview']>r['rectangle'] for r in rows),
                  worse=sum(r['preview']<r['rectangle'] for r in rows),
                  means={k:sum(r[k] for r in rows)/len(rows) for k in ('rectangle','preview')})
    path = folder/('edges_'+uuid4().hex[:10]+'.json')
    path.write_text(json.dumps(result,indent=2,allow_nan=False))
    print(path,result['improved'],result['worse'],result['means'])


if __name__=='__main__':
    main()
