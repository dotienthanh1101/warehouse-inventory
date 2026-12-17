"""Offline paired test of all three ArUco windows on the experimental detector."""
from collections import Counter, defaultdict
from contextlib import nullcontext
import argparse
from hashlib import sha256
import json
import sys
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import cv2
import numpy as np

import paired_audit as pair
import audit_summary as audit


def parameters():
    settings = cv2.aruco.DetectorParameters()
    settings.minMarkerPerimeterRate = .02
    return settings


def scoped_detector(module):
    # Redirect only the offline detector's local OpenCV reference in this process.
    aruco = SimpleNamespace(**vars(cv2.aruco))
    aruco.DetectorParameters = parameters
    api = SimpleNamespace(**vars(cv2))
    api.aruco = aruco
    return patch.object(module, 'cv2', api)


def smaller_codes(frame, ids, side):
    params = cv2.aruco.DetectorParameters()
    params.maxErroneousBitsInBorderRate = 0.
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    detector = cv2.aruco.ArucoDetector(dictionary,params)
    corners, found, _ = detector.detectMarkers(cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY))
    if found is None or Counter(found.flatten().tolist())!=Counter(ids):
        raise ValueError('Source markers differ from labels')
    output = frame.copy()
    locations = []
    for pts,code in zip(corners,found.flatten(),strict=True):
        polygon = pts.reshape(4,2)
        cx,cy = np.rint(polygon.mean(axis=0)).astype(int)
        x,y = int(cx-side//2),int(cy-side//2)
        if cv2.pointPolygonTest(polygon,(float(cx),float(cy)),True)<side:
            raise ValueError('Insufficient marker margin')
        cv2.fillConvexPoly(output,np.rint(polygon).astype(np.int32),(245,245,245))
        marker = cv2.aruco.generateImageMarker(dictionary,int(code),240)
        output[y:y+side,x:x+side] = cv2.resize(marker,(side,side),interpolation=cv2.INTER_AREA)[:,:,None]
        locations.append([int(code),x,y,side])
    return output,locations


def cases():
    data,raws,_ = pair.harness.validate_dataset(pair.HERE/'datasets/synthetic_20261113.json')
    for i,im in enumerate(data['images']):
        frame = cv2.imdecode(np.frombuffer(raws[im['image_id']],np.uint8),1)
        ids = im['expected_markers']
        yield 'control',frame,im,[]
        if ids:
            modified,locations = smaller_codes(frame,ids,(10,11,12,14)[i%4])
            yield 'small',modified,im,locations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--late', action='store_true')
    options.add_argument('--parallel',action='store_true')
    args = parser.parse_args()
    late = args.late or args.parallel
    sys.path.insert(0,str(pair.ROOT))
    pair.harness.ensure_backend_stopped()
    sources = pair.check_sources()
    folder = pair.REPORTS/('small_code_'+uuid4().hex[:10])
    folder.mkdir()
    print(folder,flush=True)
    rows = defaultdict(list)
    seen = set()
    with pair.harness.offline_models(), (folder/'rows.jsonl').open('x') as stream:
        import torch
        from backend.app.vision import box_analysis
        import experimental_detector
        if not torch.cuda.is_available():
            raise RuntimeError('CUDA required')
        import late_codes
        import parallel_codes
        candidate = parallel_codes if args.parallel else late_codes if late else experimental_detector
        engines = [box_analysis,candidate]
        with nullcontext() if late else scoped_detector(experimental_detector):
            for group,frame,im,locations in cases():
                if len(seen)%8==0:
                    pair.harness.ensure_backend_stopped()
                    print(len(seen),flush=True)
                digest = sha256(frame.tobytes()).hexdigest()
                if digest in seen:
                    raise ValueError('Duplicate frame')
                if not seen:
                    for engine in engines:
                        pair.measure(engine,frame.copy(),torch)
                seen.add(digest)
                h,w = frame.shape[:2]
                row = dict(group=group,sha256=digest,image=im['image_id'],locations=locations,
                           size=[w,h],expected=im['boxes'],expected_codes=im['expected_markers'])
                first = len(rows[group])%2
                for k in (first,1-first):
                    row[('original','trial')[k]] = pair.evaluate(
                        engines[k],frame,im['boxes'],im['expected_markers'],torch)
                rows[group].append(row)
                stream.write(json.dumps(row,allow_nan=False)+'\n')
                stream.flush()
    if sources!=pair.check_sources() or [len(rows[k]) for k in ('control','small')]!=[16,15]:
        raise ValueError('Incomplete or changed run')
    summary = {group:audit.summarize(items) for group,items in rows.items()}
    summary.update(sources=sources,late=late,parallel=args.parallel,
                   helpers={name:sha256((pair.HERE/name).read_bytes()).hexdigest()
                            for name in ('parallel_codes.py','frame_review.py')} if args.parallel else {},
                   late_sha256=sha256((pair.HERE/'late_codes.py').read_bytes()).hexdigest() if late else None,
                   script_sha256=sha256((pair.HERE/'small_code_trial.py').read_bytes()).hexdigest(),
                   gpu=torch.cuda.get_device_name(),opencv=cv2.__version__,threads=cv2.getNumThreads(),
                   scope='Synthetic fixtures and derived small upright markers. Frame analysis only.')
    (folder/'summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False),encoding='utf8')
    print('Completed',len(seen))


if __name__=='__main__':
    main()
