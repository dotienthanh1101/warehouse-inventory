"""Time full prompt generation plus mask decoding with alternating warm runs."""
from collections import defaultdict
from hashlib import sha256
import json
import sys
from uuid import uuid4

import cv2
import numpy as np
import paired_audit as pair
import audit_summary
from polygon_regions import Segmenter


class Candidate:
    def __init__(self,detector,segmenter):
        self.detector = detector
        self.segmenter = segmenter

    def analyze_frame(self,frame):
        result = self.detector.analyze_frame(frame)
        regions = self.segmenter.predict(frame,[b['bounds'] for b in result['boxes']],result['markers'])
        for box,region in zip(result['boxes'],regions,strict=True):
            box.update(polygon=region['polygon'],fallback=region['fallback'])
        self.accepted = sum(bool(r['polygon']) for r in regions)
        return result


def main():
    sys.path.insert(0,str(pair.ROOT))
    pair.harness.ensure_backend_stopped()
    sources = pair.check_sources()
    folder = pair.REPORTS/('polygon_timing_'+uuid4().hex[:10])
    folder.mkdir()
    print(folder,flush=True)
    groups = defaultdict(list)
    with pair.harness.offline_models(),(folder/'rows.jsonl').open('x') as out:
        import torch
        from backend.app.vision import box_analysis
        import experimental_detector
        candidate = Candidate(experimental_detector,Segmenter())
        engines = [box_analysis,candidate]
        # Only one detector belongs to the measured pipeline. Keep the other
        # weights off the GPU to avoid spilling both models into shared memory.
        def activate(index):
            models = (box_analysis,experimental_detector)
            other = getattr(models[1-index],'_model',None)
            if other is not None:
                other.to('cpu')
            torch.cuda.empty_cache()
            selected = getattr(models[index],'_model',None)
            if selected is not None:
                selected.to('cuda')
            torch.cuda.synchronize()
        for group,items in pair.control_sets(pair.REPORTS/'package-seg.zip'):
            if group=='external':
                break
            for i,(raw,truth,ids) in enumerate(items):
                if i%7==0:
                    pair.harness.ensure_backend_stopped()
                    print(group,i,flush=True)
                frame = cv2.imdecode(np.frombuffer(raw,np.uint8),1)
                if not groups:
                    for k,engine in enumerate(engines):
                        activate(k)
                        pair.measure(engine,frame.copy(),torch)
                row = dict(sha256=sha256(raw).hexdigest(),group=group,expected=truth,expected_codes=ids)
                for k in (i%2,1-i%2):
                    activate(k)
                    row[('original','trial')[k]] = pair.evaluate(engines[k],frame,truth,ids,torch)
                row['polygons'] = candidate.accepted
                out.write(json.dumps(row,allow_nan=False)+'\n')
                out.flush()
                groups[group].append(row)
    if sources!=pair.check_sources() or {g:len(v) for g,v in groups.items()}!={'camera':14,'synthetic':16}:
        raise ValueError('Incomplete timing')
    results = {g:audit_summary.summarize(rows) for g,rows in groups.items()}
    results.update(scope='Installed detector vs experimental detector + SlimSAM. Geometry scored as original boxes.',
                   gpu=torch.cuda.get_device_name())
    (folder/'summary.json').write_text(json.dumps(results,indent=2,allow_nan=False))
    print('Complete')


if __name__=='__main__':
    main()
