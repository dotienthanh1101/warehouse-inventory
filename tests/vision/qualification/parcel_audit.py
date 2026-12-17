"""Independent box and mask audit. No marker or physical identity ground truth."""
from hashlib import sha256
import json
import sys
from uuid import uuid4
import cv2
import numpy as np

import parcel2d
import identity
from identity import pair,combined_audit as combined
from check import regression
from overlap_audit import measure,summarize,Hybrid,bench


def run():
    pair.harness.ensure_backend_stopped()
    sys.path.insert(0,str(pair.ROOT))
    folder = pair.REPORTS/('parcel2d_'+uuid4().hex[:10])
    folder.mkdir()
    print(folder,flush=True)
    sources = combined.sources()
    rows = []
    overlap = dict(annotated=[],detector=[])
    mask_metrics = []
    with pair.harness.offline_models(),combined.combined.candidate() as trial:
        import torch
        from backend.app.vision import box_analysis
        if not torch.cuda.is_available():
            raise RuntimeError('CUDA required')
        model = Hybrid(combined.combined.verified_model())
        engines = [combined.Capture(box_analysis),combined.Capture(trial)]
        for i,(im,raw,ann) in enumerate(parcel2d.samples()):
            pair.harness.ensure_backend_stopped()
            frame = cv2.imdecode(np.frombuffer(raw,np.uint8),1)
            if frame.shape[:2]!=(im['height'],im['width']) or not ann:
                raise ValueError('Invalid image')
            truth,boxes = [],[]
            for label in ann:
                if label['iscrowd'] or label['bbox_mode']!=1 or len(label['segmentation'])!=1:
                    raise ValueError('Unsupported annotation')
                x,y,w,h = label['bbox']
                boxes.append([x,y,x+w,y+h])
                truth.append(np.asarray(label['segmentation'][0],np.int32).reshape(-1,2))
            if i==0:
                for engine in engines:
                    pair.measure(engine,frame.copy(),torch)
            row = dict(image=im['id'],sha256=sha256(raw).hexdigest(),
                       expected=[dict(bounds=b) for b in boxes],expected_codes=None)
            for k in (i%2,1-i%2):
                name = ('original','trial')[k]
                row[name] = pair.evaluate(engines[k],frame,row['expected'],None,torch)
                combined.extra(row[name],engines[k].last)
            row['failures'] = regression(row)
            rows.append(row)
            trial_boxes = row['trial']['predicted']
            matches = row['trial']['matches']
            regions = model.predict(frame,trial_boxes)
            mask_metrics.append((*bench.stats(truth,regions,frame.shape,matches),0))
            overlap['detector'].extend(measure(frame,truth,trial_boxes,matches,model))
            overlap['annotated'].extend(measure(frame,truth,boxes,[(j,j) for j in range(len(boxes))],model))
            print(i+1,len(boxes),len(matches),row['failures'],flush=True)
    if combined.sources()!=sources:
        raise ValueError('Source changed')
    summary = dict(first16=combined.audit.summarize(rows[:16]),
                   overlap5=combined.audit.summarize(rows[16:]))
    report = dict(source=parcel2d.SOURCE,parts={k:sha256(parcel2d.part(k).read_bytes()).hexdigest()
                   for k in parcel2d.RANGES},rows=rows,summary=summary,
                   overlaps={k:summarize(v) for k,v in overlap.items()},
                   inventory_modified=False,vision=sources,scope='Boxes only, no identity labels')
    masks = bench.summarize(dict(detector=mask_metrics))['detector']
    for field in ('median_ms','p95_ms'):
        masks['metrics'].pop(field)
    report['mask_quality'] = masks
    (folder/'report.json').write_text(json.dumps(report,allow_nan=False,indent=2))
    print(summary,report['overlaps'],report['mask_quality'])


if __name__=='__main__':
    run()
