"""Compare a shorter ArUco threshold sweep against the installed defaults offline."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
import argparse
from time import perf_counter
from uuid import uuid4

import cv2
import numpy as np

import marker_stress as stress
import paired_audit as pair


def examples(*, challenge=False):
    if challenge:
        from marker_challenge import challenge as layouts
        yield from layouts()
    for split, mode, frame, labels in stress.cases():
        yield split, frame, labels, [t[0] for t in labels]
        if split=='check' and mode!='empty':
            # Fresh stress case with different noise, illumination and blur.
            seed = int.from_bytes(sha256(frame.tobytes()).digest()[:4],'big')
            rng = np.random.default_rng(seed)
            grey = cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
            shading = np.linspace(.45,1.0,grey.shape[1],dtype=np.float32)
            noise = rng.normal(0,4,grey.shape).astype(np.float32)
            image = np.clip(grey*shading+noise,0,255).astype(np.uint8)
            image = cv2.GaussianBlur(image,(3,3),.7)
            yield 'degraded',cv2.cvtColor(image,cv2.COLOR_GRAY2BGR),labels,[t[0] for t in labels]
    for group, raw, _, ids, _ in pair.samples(Counter()):
        if group=='external':
            break
        yield group,cv2.imdecode(np.frombuffer(raw,np.uint8),1),None,ids


def count_hits(labels, ids, found):
    if labels is not None:
        return Counter(stress.score(labels,found))
    return Counter(mid for mid,_,_ in found) & Counter(ids)


def supplemental_read(frame,reader=None):
    """Time both passes. Keep original corners for all existing IDs."""
    import late_codes
    settings = cv2.aruco.DetectorParameters()
    settings.maxErroneousBitsInBorderRate = 0.
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    corners,ids,_ = cv2.aruco.ArucoDetector(dictionary,settings).detectMarkers(
        cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY))
    original = [] if ids is None else [
        dict(marker_id=int(mid),corners=points.reshape(4,2).tolist())
        for mid,points in zip(ids.flatten(),corners,strict=True)]
    result = late_codes.supplement(dict(boxes=[],markers=original,warnings=[],summary={}),
                                   (reader or late_codes.read)(frame))
    return [(m['marker_id'],*np.float32(m['corners']).mean(axis=0)) for m in result['markers']]


def main():
    pair.check_sources()
    cv2.setNumThreads(1)
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--wide', action='store_true')
    options.add_argument('--full', action='store_true')
    options.add_argument('--late', action='store_true')
    options.add_argument('--fine', action='store_true')
    parser.add_argument('--challenge',action='store_true')
    args = parser.parse_args()
    if args.fine:
        args.late = True
    maximum, step = (23,10) if args.full or args.late else (23,20) if args.wide else (13,10)
    readings = [lambda f:stress.read(f,None), supplemental_read if args.late else
                lambda f:stress.read(f,.02,max_window=maximum,window_step=step)]
    if args.fine:
        from parallel_codes import read_extra
        readings[1] = lambda f:supplemental_read(f,read_extra)
    results = {}
    times = defaultdict(list)
    seen = set()
    for i,(group,frame,labels,ids) in enumerate(examples(challenge=args.challenge)):
        digest = sha256(frame.tobytes()).digest()
        if digest in seen:
            raise ValueError('Repeated frame')
        seen.add(digest)
        if i==0:
            for reader in readings:
                reader(frame)
        stats = results.setdefault(group,dict(original=Counter(),trial=Counter(),changes=Counter()))
        predictions = {}
        for k in (i%2,1-i%2):
            name = ('original','trial')[k]
            start = perf_counter()
            found = readings[k](frame)
            times[group,name].append(1000*(perf_counter()-start))
            totals = stats[name]
            totals.update(images=1,read=len(found))
            if ids is None:
                predictions[k] = Counter((mid,float(x),float(y)) for mid,x,y in found)
            else:
                predictions[k] = count_hits(labels,ids,found)
                n = sum(predictions[k].values())
                totals.update(expected=len(ids),matched=n,extra=len(found)-n,missed=len(ids)-n)
        stats['changes'].update(lost=sum((predictions[0]-predictions[1]).values()),
                                gained=sum((predictions[1]-predictions[0]).values()))
    for (group,name),data in times.items():
        results[group][name].update(median_ms=round(float(np.median(data)),3),
                                    p95_ms=round(float(np.percentile(data,95)),3))
    results.update(scope='CPU only. History compares IDs and exact centers without ground truth. Degraded reuses check layouts.',
                   opencv=cv2.__version__,minimum=.02,window_max=maximum,window_step=step,
                   late=args.late,challenge=args.challenge,fine=args.fine)
    output = pair.REPORTS/('marker_windows_'+uuid4().hex[:10]+'.json')
    with output.open('x',encoding='utf8') as f:
        json.dump(results,f,indent=2,allow_nan=False)
    print(output)


if __name__=='__main__':
    main()
