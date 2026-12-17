"""Reproducible marker layouts independent of the fixed stress-test grid."""
import cv2
import numpy as np


def challenge(seed=46189):
    rng = np.random.default_rng(seed)
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250)
    for width,height in [(1280,720),(1920,1080)]:
        for index in range(36):
            fade = np.linspace(rng.uniform(.4,.8),1,width,dtype=np.float32)
            scene = np.tile(fade*rng.uniform(160,240),(height,1)).astype(np.uint8)
            for _ in range(80):
                x,y = int(rng.integers(width)),int(rng.integers(height))
                cv2.rectangle(scene,(x,y),(x+35,y+26),int(rng.integers(10,160)),2)
            labels = []
            if index%6:
                ids = rng.integers(0,250,6)
                ids[-1] = ids[0]
                for i,mid in enumerate(ids):
                    cx = int(width*((i%3)+rng.uniform(.32,.68))/3)
                    cy = int(height*((i//3)+rng.uniform(.34,.66))/2)
                    side = int(rng.choice([10,11,12,13,14,16,20,36,48,72]))
                    code = cv2.aruco.generateImageMarker(dictionary,int(mid),240)
                    code = cv2.resize(code,(side,side),interpolation=cv2.INTER_AREA)
                    border = side//2
                    patch = cv2.copyMakeBorder(code,border,border,border,border,cv2.BORDER_CONSTANT,value=255)
                    n = len(patch)
                    matrix = cv2.getRotationMatrix2D(((n-1)/2,(n-1)/2),rng.uniform(-40,40),1.)
                    patch = cv2.warpAffine(patch,matrix,(n,n),borderValue=255)
                    x,y = cx-n//2,cy-n//2
                    scene[y:y+n,x:x+n] = (patch*fade[x:x+n]).astype(np.uint8)
                    labels.append((int(mid),cx,cy,side))
            if index%2:
                scene = cv2.GaussianBlur(scene,(3,3),.65)
            ok,encoded = cv2.imencode('.jpg',scene,[cv2.IMWRITE_JPEG_QUALITY,int(rng.integers(48,93))])
            if not ok:
                raise ValueError('JPEG compression failed')
            yield 'jpeg_'+str(height),cv2.imdecode(encoded,1),labels,[m[0] for m in labels]
