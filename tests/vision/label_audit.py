"""Assess independence and provenance of the historical regression labels."""
from collections import Counter
import json
from pathlib import Path
from hashlib import sha256
import base64
import cv2
import numpy as np
import history
import run as harness


def review_labels():
    excluded = {sha256(base64.b64decode(row['data_base64'],validate=True)).digest()
                for p in (Path(__file__).parent/'datasets').glob('*.json')
                for row in json.loads(p.read_text(encoding='utf-8-sig'))['images']}
    root = harness.ROOT/'data/warehouses'
    if root.resolve() != root or not root.is_dir():
        raise ValueError('Invalid warehouse root')
    skipped = Counter()
    samples = history.collect(root,excluded,skipped)
    counts = Counter()
    hashes = []
    labels = {}
    for digest,(image,w,h,boxes) in samples.items():
        raw = image.read_bytes()
        if sha256(raw).digest() != digest:
            raise ValueError('Historical evidence changed')
        frame = cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_GRAYSCALE)
        if frame is None or frame.shape != (h,w):
            raise ValueError('Unexpected image dimensions')
        thumb = cv2.resize(frame,(32,32),interpolation=cv2.INTER_AREA)
        coeffs = cv2.dct(thumb.astype(np.float32))[:8,:8].ravel()[1:]
        hashes.append(int(''.join('1' if v>np.median(coeffs) else '0' for v in coeffs),2))
        counts.update(images=1,objects=len(boxes),duplicate_labels=len(boxes)-len(set(boxes)))
        labels[image] = Counter(boxes)
    counts['near_pairs_phash_distance_le_5'] = sum((a^b).bit_count()<=5
        for i,a in enumerate(hashes) for b in hashes[i+1:])
    for path in sorted(root.glob('*/data/reviews/*.json')):
        warehouse = path.parents[2]
        if not history.inside(warehouse,root) or not history.inside(path,warehouse):
            continue
        try:
            doc = json.loads(path.read_text(encoding='utf-8-sig'))
            name = Path(doc['image_url']).name
            image = warehouse/'captures'/name
            if image not in labels or doc.get('inventory_recorded') is not True:
                continue
            human = doc.get('human_review') or {}
            corrected = Counter(tuple(b['bounds']) for b in human['boxes'])
            if corrected != labels[image] or human.get('excluded_regions'):
                continue
            initial = Counter(tuple(b['bounds']) for b in doc['analysis']['boxes'])
            shared = sum((corrected & initial).values())
            counts.update(checked_images=1,exact_original_coordinates=shared,
                          identical_image_geometry=int(initial == corrected))
            del labels[image]
        except (KeyError,TypeError,ValueError,OSError,AttributeError):
            continue
    counts['unknown_provenance_images'] = len(labels)
    return dict(eligible=counts,skipped=skipped,
                scope='Reviewed boxes may retain model proposals. Similar hashes are screening flags, not identity labels.')


if __name__ == '__main__':
    print(json.dumps(review_labels(),indent=2))
