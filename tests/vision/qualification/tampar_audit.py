"""Independent identity audit. Use the base scene as the reference for each parcel."""
from hashlib import sha256
import json
import sys
from uuid import uuid4
import cv2
import numpy as np

import tampar
import identity
from identity import pair,combined_audit as combined
from check import regression


def load():
    images,raws,meta = [],{},{}
    for physical,scene,im,ann,data in tampar.samples():
        frame = cv2.imdecode(np.frombuffer(data,np.uint8),cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
        if frame.shape[:2]!=(im['height'],im['width']) or frame.shape[:2]!=(3024,4032):
            raise ValueError('Incorrect image size')
        frame = cv2.resize(frame,(1280,960),interpolation=cv2.INTER_AREA)
        ok,png = cv2.imencode('.png',frame)
        if not ok:
            raise ValueError('Conversion failed')
        x,y,w,h = ann['bbox']
        bounds = [round(v*1280/4032) for v in (x,y,x+w,y+h)]
        key = str(im['id'])
        images.append(dict(image_id=key,width=1280,height=960,scene=scene,
                           boxes=[dict(box_id='1',physical_id=physical,marker_id=None,bounds=bounds)]))
        raws[key] = png.tobytes()
        meta[key] = dict(file=im['file_name'],sha256=sha256(data).hexdigest())
    images.sort(key=lambda im:im['scene']!='base')
    if len(images)!=12 or len(raws)!=12:
        raise ValueError('Incorrect image count')
    return images,raws,meta


def run():
    pair.harness.ensure_backend_stopped()
    sys.path.insert(0,str(pair.ROOT))
    images,raws,meta = load()
    folder = pair.REPORTS/('tampar_'+uuid4().hex[:10])
    folder.mkdir()
    print(folder,flush=True)
    rows = {}
    with pair.harness.offline_models(),combined.combined.candidate() as trial:
        import torch
        from backend.app.vision import box_analysis
        if not torch.cuda.is_available():
            raise RuntimeError('CUDA required')
        engines = [combined.Capture(box_analysis),combined.Capture(trial)]
        for index,im in enumerate(images):
            pair.harness.ensure_backend_stopped()
            k = im['image_id']
            frame = cv2.imdecode(np.frombuffer(raws[k],np.uint8),1)
            if not index:
                for engine in engines:
                    pair.measure(engine,frame.copy(),torch)
            row = dict(image=k,expected=im['boxes'],expected_codes=None,**meta[k])
            for i in (index%2,1-index%2):
                name = ('original','trial')[i]
                row[name] = pair.evaluate(engines[i],frame,im['boxes'],None,torch)
                combined.extra(row[name],engines[i].last)
            row['failures'] = regression(row)
            rows[k] = row
            print(k,row['failures'],flush=True)
        for engine in [box_analysis,trial.detector]:
            if getattr(engine,'_model',None) is not None:
                engine._model.to('cpu')
        torch.cuda.empty_cache()
        report = dict(rows=rows,source=tampar.SOURCE,inventory_modified=False,
                      detection=combined.audit.summarize(list(rows.values())))
        (folder/'detection.json').write_text(json.dumps(report,indent=2,allow_nan=False))
        predicted = all(row[name]['matches'] for row in rows.values() for name in ('original','trial'))
        report['identity_input'] = 'predictions' if predicted else 'annotated_bounds'
        inputs = rows if predicted else {
            k:{name:dict(row[name],predicted=[row['expected'][0]['bounds']],assigned=[None],matches=[[0,0]])
               for name in ('original','trial')} for k,row in rows.items()}
        from backend.app.comparison import visual_similarity as vs
        with vs.comparison_engine() as engine:
            args = images,raws,inputs
            baseline = identity.evaluate(*args,'trial',vs,engine)
            a,old,_ = identity.evaluate(*args,'original',vs,engine)
            b,new,_ = identity.evaluate(*args,'trial',vs,engine,cached=True)
            if (b,new)!=baseline[:2] or len(a)!=44 or len(b)!=44:
                raise ValueError('Pair checks failed')
            stats = identity.compare(old,new)
            for name,pairs in [('original',a),('trial',b)]:
                stats[name+'_same_warned'] = sum(p['same_physical'] and p['outcome']=='suspected_duplicate' for p in pairs)
                stats[name+'_different_warned'] = sum(not p['same_physical'] and p['outcome']=='suspected_duplicate' for p in pairs)
            report.update(stats=stats,original=a,trial=b,queries=[old,new])
            (folder/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False))
            print(report['identity_input'],stats)


if __name__=='__main__':
    run()
