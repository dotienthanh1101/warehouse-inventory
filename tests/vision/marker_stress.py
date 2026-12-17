"""Offline stress tests for ArUco at 1080p. No camera or inventory access."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter
from uuid import uuid4
import cv2
import numpy as np
from compare_detector import BASELINE
import run as harness


def cases():
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    for split,offset in [('dev',0),('check',125)]:
        for mode in ('normal','angle','low_light','blur','empty'):
            for j in range(10):
                rng = np.random.default_rng(8100+offset+j)
                frame = np.full((1080,1920),210,np.uint8)
                # Non-code distractors including dark rectangular frames.
                for _ in range(40):
                    x,y = int(rng.integers(30,1800)),int(rng.integers(30,230))
                    cv2.rectangle(frame,(x,y),(x+35,y+35),25,3)
                truth = []
                if mode != 'empty':
                    for k,side in enumerate((12,14,16,20,24,36,54,96)):
                        code = offset + j*8 + k
                        marker = cv2.aruco.generateImageMarker(dictionary,code,240)
                        image = cv2.resize(marker,(side,side),interpolation=cv2.INTER_AREA)
                        if mode == 'angle':
                            a = np.float32([[0,0],[side,0],[side,side],[0,side]])
                            b = np.float32([[.2,.08],[.96,.18],[.98,.93],[.02,.99]])*side
                            image = cv2.warpPerspective(image,cv2.getPerspectiveTransform(a,b),
                                                       (side,side),borderValue=210)
                        x = 140+215*k+int(rng.integers(20,90))
                        y = int(rng.integers(360,890))
                        frame[y:y+side,x:x+side] = np.rot90(image,j%4)
                        truth.append((code,x+side/2,y+side/2,side))
                if mode == 'low_light':
                    frame = np.clip(frame.astype(np.float32)*.23 + rng.normal(0,3,frame.shape),0,255).astype(np.uint8)
                if mode == 'blur':
                    frame = cv2.GaussianBlur(frame,(7,7),1.45)
                yield split,mode,cv2.cvtColor(frame,cv2.COLOR_GRAY2BGR),truth


def read(frame,minimum, *, max_window=None, window_step=None):
    # Leave OpenCV defaults unchanged for the production reference.
    params = cv2.aruco.DetectorParameters()
    params.maxErroneousBitsInBorderRate = 0.0
    if minimum is not None:
        params.minMarkerPerimeterRate = minimum
    if max_window is not None:
        params.adaptiveThreshWinSizeMax = max_window
    if window_step is not None:
        params.adaptiveThreshWinSizeStep = window_step
    detector = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250),params)
    corners,ids,_ = detector.detectMarkers(cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY))
    return [(int(mid),*pts.reshape(4,2).mean(axis=0)) for mid,pts in zip(ids.flatten(),corners)] if ids is not None else []


def score(truth,predicted):
    hits = set()
    for code,x,y in predicted:
        for i,(label,cx,cy,side) in enumerate(truth):
            if i not in hits and label==code and abs(x-cx)<=side/2 and abs(y-cy)<=side/2:
                hits.add(i)
                break
    return hits


def main():
    if harness.source_guard(harness.ROOT)['backend/app/vision/box_analysis.py'] != BASELINE:
        raise ValueError('Unexpected detector')
    cv2.setNumThreads(1)
    results = {}
    times = defaultdict(list)
    seen = set()
    for index,(split,mode,frame,truth) in enumerate(cases()):
        key = sha256(frame.tobytes()).digest()
        if key in seen:
            raise ValueError('Repeated synthetic image')
        seen.add(key)
        if index==0:
            read(frame,None)
            read(frame,.02)
        cohort = results.setdefault(split,dict(original=Counter(),trial=Counter(),lost=0,
                                               by_mode={},by_width={}))
        hits = {}
        for k in (index%2,1-index%2):
            name = ('original','trial')[k]
            started = perf_counter()
            found = read(frame,(None,.02)[k])
            times[split,name].append(1000*(perf_counter()-started))
            hits[name] = score(truth,found)
            n = len(hits[name])
            cohort[name].update(images=1,expected=len(truth),matched=n,missed=len(truth)-n,
                                extra=len(found)-n,exact=int(n==len(truth)==len(found)))
            cohort['by_mode'].setdefault(mode,Counter())[name] += n
            for i,(_,_,_,side) in enumerate(truth):
                cohort['by_width'].setdefault(side,Counter())[name] += int(i in hits[name])
        cohort['lost'] += len(hits['original']-hits['trial'])
    for (split,name),values in times.items():
        results[split][name].update(median_ms=round(float(np.median(values)),3),
                                    p95_ms=round(float(np.percentile(values,95)),3))
    results.update(scope='Generated 1080p markers, CPU only. No detector integration.',
                   opencv=cv2.__version__,original_minimum=cv2.aruco.DetectorParameters().minMarkerPerimeterRate,
                   trial_minimum=.02)
    path=harness.ROOT/'docs/test_reports'/('marker_stress_'+uuid4().hex[:10]+'.json')
    with path.open('x',encoding='utf8') as f:
        json.dump(results,f,indent=2)
    print(path,results['check'])


if __name__=='__main__':
    main()
