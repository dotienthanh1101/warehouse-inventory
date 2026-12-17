"""Offline localization benchmark. No marker classification or deployment."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
import time
from uuid import uuid4
import zipfile

import run as harness
from compare_detector import BASELINE, measure, reject_reasons


def summarize(rows, index):
    totals = Counter(images=len(rows), lost_matches=0, worse_images=0)
    times = []
    for row in rows:
        hits, count, ms = row['runs'][index]
        expected = row['expected']
        n = len(hits)
        original, predicted, _ = row['runs'][0]
        totals.update(expected=expected, predicted=count, matched=n,
                      missed=expected-n, extra=count-n, exact=int(expected == n == count),
                      under=int(count < expected), over=int(count > expected),
                      lost_matches=len(set(original)-set(hits)),
                      worse_images=int(n < len(original) or count-n > predicted-len(original)))
        times.append(ms)
    import numpy as np
    for q, key in [(50, 'median_ms'), (95, 'p95_ms')]:
        totals[key] = round(float(np.percentile(times, q)), 2)
    return totals


def main():
    root = harness.ROOT
    sys.path.insert(0, str(root))
    harness.ensure_backend_stopped()
    harness.source_guard(root)
    if harness.normalized((root/'backend/app/vision/box_analysis.py').read_bytes()) != BASELINE:
        raise ValueError('Original detector required')
    folder = root/'docs/test_reports'
    archive = folder/'package-seg.zip'
    trained = folder/'parcel_dino_01'
    meta = json.loads((trained/'model.json').read_bytes())
    weights = trained/'head.safetensors'
    with harness.offline_models(), zipfile.ZipFile(archive) as source:
        import parcel_probe as probe
        import torch
        import numpy as np
        import cv2
        from transformers import AutoModel
        from backend.app.vision import box_analysis
        if not torch.cuda.is_available():
            raise RuntimeError('CUDA required')
        if not (sha256(archive.read_bytes()).hexdigest() == probe.ARCHIVE == meta['archive_sha256']
                and meta['model'] == probe.MODEL):
            raise ValueError('Unexpected dataset or model')
        groups = probe.splits(source)
        model = AutoModel.from_pretrained(probe.MODEL, revision=meta['revision'],
                                         local_files_only=True, use_safetensors=True).eval().cuda()
        net = probe.head().cuda().eval()
        net.load_state_dict(probe.load_file(str(weights)))

        def trial(frame):
            torch.cuda.synchronize()
            start = time.perf_counter()
            output = probe.predict(net, probe.features(model, [frame]))
            boxes = probe.decode(output[0], meta['threshold'])
            torch.cuda.synchronize()
            ms = (time.perf_counter() - start)*1000
            if ms >= 60000:
                raise TimeoutError('Invalid timing')
            return ms, boxes

        rows = []
        for i, (name, truth) in enumerate(groups['test']):
            raw = source.read(name)
            frame = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
            h, w = frame.shape[:2]
            expected = [{'bounds': b} for b in truth]
            if i == 0:
                measure(box_analysis, frame.copy(), torch)
                trial(frame.copy())
            runs = [None, None]
            for index in (i % 2, 1 - i % 2):
                if index:
                    ms, boxes = trial(frame.copy())
                else:
                    ms, result = measure(box_analysis, frame.copy(), torch)
                    boxes = [{'bounds': [a/w,b/h,c/w,d/h]} for a,b,c,d in
                             (item['bounds'] for item in result['boxes'])]
                hits = harness.maximum_matches(expected, boxes)
                runs[index] = [sorted(j for j, _ in hits), len(boxes), ms]
            rows.append(dict(image_sha256=sha256(raw).hexdigest(), expected=len(truth), runs=runs))
            if len(rows) % 25 == 0:
                print(len(rows), '/', len(groups['test']), flush=True)
        original, candidate = [summarize(rows, i) for i in (0, 1)]
        report = dict(scope='Package-seg test, IoU >= 0.5, warm single images. Full original pipeline vs box-only probe. No deployment.',
                      splits={k: dict(images=len(v), objects=sum(len(b) for _, b in v))
                              for k,v in groups.items()}, gpu=torch.cuda.get_device_name(),
                      original_sha256=BASELINE, weights_sha256=sha256(weights.read_bytes()).hexdigest(),
                      model=meta, original=original, trial=candidate,
                      rejected_for=reject_reasons(original, candidate))
        print(json.dumps(report), flush=True)
        report['rows'] = rows
        with (folder/('parcel_pair_'+uuid4().hex[:10]+'.json')).open('x', encoding='utf8') as out:
            json.dump(report, out, indent=2)


if __name__ == '__main__':
    main()
