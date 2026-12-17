"""Paired offline detector evaluation. No deployment, image exports or inventory writes."""
import argparse
import base64
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import statistics
import time
from uuid import uuid4
import zipfile

import history
import run as harness

BASELINE = '9678cede18157a6b0ff7e29db25183e44ea8ecdbefa040847f9d982b49304462'


def reject_reasons(original, trial):
    reasons = []
    if not original['images'] or trial['images'] != original['images']:
        reasons.append('incomplete')
    if trial['matched'] <= original['matched'] or trial['exact'] <= original['exact']:
        reasons.append('no_strict_accuracy_gain')
    for key in ('missed', 'extra', 'under', 'over', 'lost_matches'):
        if trial[key] > original[key]:
            reasons.append(key)
    if trial.get('worse_images', 0):
        reasons.append('worse_images')
    for key in ('median_ms', 'p95_ms'):
        if trial[key] >= original[key]:
            reasons.append(key)
    return reasons


def measure(detector, frame, torch):
    torch.cuda.synchronize()
    start = time.perf_counter()
    result = detector.analyze_frame(frame)
    torch.cuda.synchronize()
    elapsed = (time.perf_counter() - start) * 1000
    # A suspended host must not give the other detector an artificial speed win.
    # Reject the entire run instead of silently deleting a slow sample.
    if elapsed >= 60000:
        raise TimeoutError('Inference took at least 60 seconds. No valid paired timing.')
    if result.get('detection_error') or any(
            row.get('general_object') == 'unavailable' or row.get('proposal_review') == 'v5_fallback'
            for row in result['detection_diagnostics']):
        raise RuntimeError('Incomplete inference')
    return elapsed, result


def control_sets(archive):
    """Use the fixed regression sets and a deterministic sample of external scenes."""
    import markerless_20261117 as markerless
    import parcel_probe
    folder = Path(__file__).parent / 'datasets'
    real = markerless.validate(folder/'real_camera_20261117.json', harness, require_protocol=False)
    synthetic = harness.validate_dataset(folder/'synthetic_20261113.json')
    for label, (dataset, raws, _) in [('camera', real), ('synthetic', synthetic)]:
        yield label, [(raws[row['image_id']], row['boxes'], row['expected_markers'])
                      for row in dataset['images']]
    if sha256(archive.read_bytes()).hexdigest() != parcel_probe.ARCHIVE:
        raise ValueError('Package-seg archive mismatch')
    with zipfile.ZipFile(archive) as source:
        rows = parcel_probe.splits(source)['test']
        chosen = sorted(rows, key=lambda item: sha256(item[0].encode()).digest())[:16]
        yield 'external', [(source.read(name), [{'bounds': box} for box in boxes], [])
                           for name, boxes in chosen]


def control_score(boxes, markers, expected_ids, result):
    predicted = result['boxes']
    matched = harness.maximum_matches(boxes, predicted)
    wrong = sum(boxes[i].get('marker_id') is not None and
                boxes[i]['marker_id'] != predicted[j].get('suggested_marker_id')
                for i, j in matched)
    ids = Counter(m['marker_id'] for m in markers)
    expected = Counter(expected_ids)
    return dict(missed=len(boxes)-len(matched), extra=len(predicted)-len(matched),
                wrong_type=wrong, missing_ids=sum((expected-ids).values()),
                extra_ids=sum((ids-expected).values())), {i for i, _ in matched}


def controls(archive):
    harness.ensure_backend_stopped()
    harness.source_guard(harness.ROOT)
    if harness.normalized((harness.ROOT/'backend/app/vision/box_analysis.py').read_bytes()) != BASELINE:
        raise ValueError('Original detector required')
    with harness.offline_models():
        import cv2
        import torch
        import numpy as np
        import experimental_detector
        from backend.app.vision import box_analysis
        if not torch.cuda.is_available():
            raise RuntimeError('CUDA required')
        engines = (box_analysis, experimental_detector)
        report = dict(original_sha256=BASELINE, scope='offline controls, IoU >= 0.5, no deployment',
                      trial_sha256=harness.normalized(Path(experimental_detector.__file__).read_bytes()),
                      gpu=torch.cuda.get_device_name(), rejected_for=[])
        for label, samples in control_sets(archive):
            totals = [Counter(), Counter()]
            times = [[], []]
            lost = worse = 0
            for i, (raw, boxes, ids) in enumerate(samples):
                frame = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
                h, w = frame.shape[:2]
                if label == 'external':
                    boxes = [{'bounds':[a*w,b*h,c*w,d*h]} for a,b,c,d in
                             (box['bounds'] for box in boxes)]
                if i == 0:
                    for engine in engines:
                        measure(engine, frame.copy(), torch)
                scores = [None, None]
                hits = [None, None]
                for index in (i % 2, 1 - i % 2):
                    ms, result = measure(engines[index], frame.copy(), torch)
                    scores[index], hits[index] = control_score(boxes, result['markers'], ids, result)
                    times[index].append(ms)
                    totals[index].update(scores[index])
                    totals[index].update(images=1, matched=len(hits[index]), exact=int(not any(scores[index].values())))
                lost += len(hits[0] - hits[1])
                worse += int(any(scores[1][k] > v for k,v in scores[0].items()))
            for row, values in zip(totals, times):
                row.update(median_ms=round(statistics.median(values),2),
                           p95_ms=round(float(np.percentile(values,95)),2))
            report[label] = dict(original=totals[0], trial=totals[1], lost=lost, worse=worse)
            if lost or worse or any(totals[1][k] >= totals[0][k] for k in ('median_ms','p95_ms')):
                report['rejected_for'].append(label)
            print(label, json.dumps(report[label]), flush=True)
    folder = harness.ROOT/'docs/test_reports'
    folder.mkdir(parents=True, exist_ok=True)
    with (folder/('detector_controls_'+uuid4().hex[:10]+'.json')).open('x', encoding='utf8') as out:
        json.dump(report,out,indent=2)
    return int(bool(report['rejected_for']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--controls', type=Path, metavar='PACKAGE_SEG_ZIP')
    args = parser.parse_args()
    if args.controls:
        return controls(args.controls)
    root = harness.ROOT
    source = root / 'backend/app/vision/box_analysis.py'
    if harness.normalized(source.read_bytes()) != BASELINE:
        raise ValueError('Restore the original detector before comparing')
    harness.ensure_backend_stopped()
    excluded = set()
    for dataset in (Path(__file__).parent / 'datasets').glob('*.json'):
        for image in json.loads(dataset.read_text(encoding='utf-8-sig'))['images']:
            excluded.add(sha256(base64.b64decode(image['data_base64'], validate=True)).digest())
    storage = root / 'data/warehouses'
    if storage.resolve() != storage.absolute() or not storage.is_dir():
        raise ValueError('Expected local warehouse directory')
    skipped = Counter()
    samples = history.collect(storage, excluded, skipped)
    if len(samples) < 2:
        raise ValueError('Insufficient reference images')
    stats = [Counter(lost_matches=0, worse_images=0), Counter(lost_matches=0, worse_images=0)]
    times = [[], []]
    with harness.offline_models():
        import cv2
        import numpy as np
        import torch
        from backend.app.vision import box_analysis
        import experimental_detector
        if not torch.cuda.is_available():
            raise RuntimeError('CUDA required')
        engines = (box_analysis, experimental_detector)
        for i, (digest, (path, w, h, truth)) in enumerate(samples.items()):
            if not history.inside(path, path.parents[1]) or not history.inside(path.parents[1], storage):
                raise ValueError('Unexpected image path')
            raw = path.read_bytes()
            if sha256(raw).digest() != digest:
                raise ValueError('Evidence changed')
            frame = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
            if frame is None or frame.shape[:2] != (h, w):
                raise ValueError('Invalid image')
            if i == 0:
                for engine in engines:
                    measure(engine, frame.copy(), torch)
            hits = [set(), set()]
            errors = [None, None]
            for index in (i % 2, 1 - i % 2):
                ms, result = measure(engines[index], frame.copy(), torch)
                boxes = result['boxes']
                times[index].append(ms)
                matched = harness.maximum_matches([{'bounds': b} for b in truth], boxes)
                hits[index] = {ref for ref, _ in matched}
                n = len(matched)
                errors[index] = (len(truth)-n, len(boxes)-n)
                stats[index].update(images=1, matched=n, missed=len(truth)-n, extra=len(boxes)-n,
                                    exact=int(len(truth)==n==len(boxes)),
                                    under=int(len(truth)>len(boxes)), over=int(len(truth)<len(boxes)))
            stats[1]['lost_matches'] += len(hits[0] - hits[1])
            stats[1]['worse_images'] += int(any(b > a for a, b in zip(*errors)))
            if (i + 1) % 15 == 0:
                print(i+1, '/', len(samples), flush=True)
        for row, values in zip(stats, times):
            row['median_ms'] = round(statistics.median(values), 2)
            row['p95_ms'] = round(float(np.percentile(values, 95)), 2)
        report = dict(scope='history only, IoU >= 0.5, warm, alternating order, no deployment',
                      gpu=torch.cuda.get_device_name(), original=stats[0], trial=stats[1],
                      original_sha256=BASELINE, skipped=skipped,
                      trial_sha256=harness.normalized(Path(experimental_detector.__file__).read_bytes()),
                      rejected_for=reject_reasons(*stats))
    folder = root / 'docs/test_reports'
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ('detector_pair_' + uuid4().hex[:10] + '.json')).open('x', encoding='utf8') as out:
        json.dump(report, out, indent=2)
    print(json.dumps(report))
    return int(bool(report['rejected_for']))


if __name__ == '__main__':
    raise SystemExit(main())
