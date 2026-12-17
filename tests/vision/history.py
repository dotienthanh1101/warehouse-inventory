"""Offline regression on recorded, reviewed evidence. Prints aggregate metrics only."""
import argparse
import base64
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import time

import run as harness


def inside(path, root):
    return path.resolve().is_relative_to(root.resolve()) and not path.is_symlink()


def collect(storage, excluded, stats):
    samples = {}
    conflicts = set()
    for path in sorted(storage.glob('*/data/reviews/*.json')):
        try:
            warehouse = path.parents[2]
            if not inside(warehouse, storage) or not inside(path, warehouse):
                raise ValueError('outside warehouse')
            record = json.loads(path.read_text(encoding='utf-8-sig'))
            if record.get('inventory_recorded') is not True:
                continue
            name = Path(record['image_url']).name
            if not name or record['image_url'] != '/api/captures/' + name or ':' in name:
                raise ValueError('invalid image reference')
            image = warehouse / 'captures' / name
            if not inside(image, warehouse):
                raise ValueError('outside warehouse')
            if not image.is_file():
                stats['missing_files'] += 1
                continue
            human = record.get('human_review') or {}
            boxes = human.get('boxes') or []
            if not boxes or human.get('excluded_regions') or not all(
                    box.get('reviewed') is True for box in boxes):
                stats['excluded_reviews'] += 1
                continue
            width, height = record['width'], record['height']
            truth = tuple(sorted(tuple(harness.rectangle(box['bounds'], width, height)) for box in boxes))
            digest = sha256(image.read_bytes()).digest()
            if digest in excluded:
                stats['known_dataset'] += 1
                continue
            sample = (image, width, height, truth)
            if digest in samples:
                stats['duplicate_reviews'] += 1
                if samples[digest][1:] != sample[1:]:
                    conflicts.add(digest)
            else:
                samples[digest] = sample
        except FileNotFoundError:
            stats['missing_files'] += 1
        except (OSError, KeyError, ValueError, TypeError, AttributeError):
            stats['invalid_reviews'] += 1
    for digest in conflicts:
        del samples[digest]
    stats['conflicting_images'] = len(conflicts)
    return samples


def score(stats, truth, predictions):
    matched = len(harness.maximum_matches([{'bounds': box} for box in truth], predictions))
    stats.update(images=1, reference=len(truth), predicted=len(predictions), matches=matched,
                 exact=int(matched == len(truth) == len(predictions)),
                 undercount=int(len(predictions) < len(truth)),
                 overcount=int(len(predictions) > len(truth)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--audit-only', action='store_true')
    args = parser.parse_args()
    stats = Counter()
    excluded = set()
    for file in (Path(__file__).parent / 'datasets').glob('*.json'):
        for row in json.loads(file.read_text(encoding='utf-8-sig'))['images']:
            excluded.add(sha256(base64.b64decode(row['data_base64'], validate=True)).digest())
    storage = harness.ROOT / 'data/warehouses'
    if storage.resolve() != storage.absolute() or not storage.is_dir():
        raise ValueError('Expected local warehouse directory')
    samples = collect(storage, excluded, stats)
    stats['eligible'] = len(samples)
    print(json.dumps(dict(stats)), flush=True)
    if args.audit_only:
        return
    if not samples:
        raise SystemExit('No eligible images')
    harness.ensure_backend_stopped()
    times = []
    with harness.offline_models():
        import cv2
        import numpy as np
        import torch
        from backend.app.vision.box_analysis import analyze_frame
        if not torch.cuda.is_available():
            raise SystemExit('CUDA unavailable')
        for digest, (image, width, height, truth) in samples.items():
            if not inside(image, image.parents[1]) or not inside(image.parents[1], storage):
                raise ValueError('Evidence moved outside warehouse')
            raw = image.read_bytes()
            if sha256(raw).digest() != digest:
                raise ValueError('Evidence changed during measurement')
            frame = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
            if frame is None or frame.shape[:2] != (height, width):
                stats['invalid_images'] += 1
                continue
            started = time.perf_counter()
            result = analyze_frame(frame)
            torch.cuda.synchronize()
            times.append(1000 * (time.perf_counter() - started))
            if result.get('detection_error'):
                stats['errors'] += 1
                continue
            score(stats, truth, result['boxes'])
    print(json.dumps(dict(stats, scope='historical regression only', iou=0.5,
                          warm_p95_ms=round(float(np.percentile(times[1:], 95)), 2) if len(times)>1 else None)))
    if stats['errors'] or stats['invalid_images']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
