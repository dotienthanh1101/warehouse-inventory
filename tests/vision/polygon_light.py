"""Offline CPU mask model for Package-seg, conditioned on an existing bounding rectangle."""
from collections import Counter,defaultdict
from hashlib import sha256
import json
from time import perf_counter
from uuid import uuid4
from zipfile import ZipFile

import cv2
import numpy as np
import torch
from torch import nn
from safetensors.torch import save_file,load_file

import paired_audit as pair
import parcel_probe as probe
import polygon_benchmark as bench
from polygon_regions import region_from_mask,rect

SIZE = 32
AXIS = np.linspace(-1,1,SIZE,dtype=np.float32)
POSITION = np.stack(np.meshgrid(AXIS,AXIS),axis=0)


def network():
    return nn.Sequential(nn.Conv2d(8,16,3,padding=1),nn.BatchNorm2d(16),nn.ReLU(),
                         nn.Conv2d(16,16,3,dilation=2,padding=2),nn.BatchNorm2d(16),nn.ReLU(),
                         nn.Conv2d(16,16,3,dilation=4,padding=4),nn.BatchNorm2d(16),nn.ReLU(),
                         nn.Conv2d(16,8,3,dilation=2,padding=2),nn.ReLU(),nn.Conv2d(8,1,1))


def crop(frame,box):
    x,y,r,b = rect(box,frame.shape)
    image = cv2.resize(frame[y:b,x:r],(SIZE,SIZE),interpolation=cv2.INTER_AREA)
    raw = image.transpose(2,0,1).astype(np.float32)/128.-1
    center = raw[:,10:22,10:22].mean((1,2),keepdims=True)
    return np.concatenate((raw,raw-center,POSITION))


def read(z,rows):
    for name,_ in rows:
        raw = z.read(name)
        image = cv2.imdecode(np.frombuffer(raw,np.uint8),1)
        truth = bench.labels(z,name,image.shape)
        boxes = []
        for poly in truth:
            x,y,w,h = cv2.boundingRect(poly)
            boxes.append([x,y,x+w,y+h])
        yield sha256(raw).hexdigest(),image,truth,boxes


def prepare(z,rows):
    xs,ys = [],[]
    for _,image,truth,boxes in read(z,rows):
        for poly,box in zip(truth,boxes,strict=True):
            x,y,r,b = box
            mask = np.zeros((b-y,r-x),np.uint8)
            cv2.fillPoly(mask,[poly],255,offset=(-x,-y))
            xs.append(crop(image,box))
            ys.append(cv2.resize(mask,(SIZE,SIZE),interpolation=cv2.INTER_AREA))
    return torch.from_numpy(np.stack(xs)),torch.from_numpy(np.stack(ys)).float().div_(255)


def train(z,groups,folder):
    torch.manual_seed(417)
    net = network()
    x,y = prepare(z,groups['train'])
    val,target = prepare(z,groups['val'])
    print('train',len(x),'validation',len(val),flush=True)
    opt = torch.optim.AdamW(net.parameters(),lr=.003)
    for epoch in range(6):
        net.train()
        for idx in torch.randperm(len(x)).split(64):
            features = x[idx]
            labels = y[idx]
            if torch.rand(())<.5:
                features = features.flip(-1)
                features[:,6].neg_()
                labels = labels.flip(-1)
            loss = nn.functional.binary_cross_entropy_with_logits(net(features)[:,0],labels)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
        print('epoch',epoch+1,round(float(loss.detach()),4),flush=True)
    net.eval()
    with torch.no_grad():
        scores = torch.cat([net(v)[:,0].sigmoid() for v in val.split(64)])
    truth = target>=.5
    candidates = []
    for step in range(1,11):
        threshold = step*.05
        mask = scores>=threshold
        hit = (truth & mask).sum().item()
        recall = hit/truth.sum().item()
        iou = hit/(truth|mask).sum().item()
        candidates.append(dict(threshold=threshold,retained=recall,iou=iou))
    eligible = [r for r in candidates if r['retained']>=.98]
    best = max(eligible,key=lambda r:r['iou']) if eligible else dict(threshold=0,retained=1.)
    save_file(net.state_dict(),str(folder/'mask.safetensors'))
    info = dict(train=len(x),validation=len(val),sweep=candidates,selected=best,seed=417,
                archive_sha256=probe.ARCHIVE,scope='Calibration on 32x32 validation masks only')
    (folder/'config.json').write_text(json.dumps(info,indent=2))
    print(best,flush=True)


class LightSegmenter:
    def __init__(self,folder):
        config = json.loads((folder/'config.json').read_bytes())
        self.threshold = config['selected']['threshold']
        self.net = network()
        self.net.load_state_dict(load_file(str(folder/'mask.safetensors')))
        self.net.eval()

    @torch.inference_mode()
    def predict(self,frame,boxes,markers=()):
        if not boxes:
            return []
        x = torch.from_numpy(np.stack([crop(frame,b) for b in boxes]))
        scores = self.net(x)[:,0].sigmoid().numpy()
        result = []
        for bounds,score in zip(boxes,scores,strict=True):
            l,t,r,b = rect(bounds,frame.shape)
            mask = np.zeros(frame.shape[:2],np.uint8)
            mask[t:b,l:r] = cv2.resize(score,(r-l,b-t))>=self.threshold
            # Mean certainty of foreground/background classification; not a SAM IoU estimate.
            confidence = float(np.maximum(score,1-score).mean())
            out = region_from_mask(bounds,mask,confidence,markers)
            out['score_kind'] = 'mean_pixel_confidence'
            result.append(out)
        return result


def main():
    torch.set_num_threads(1)
    cv2.setNumThreads(1)
    folder = pair.REPORTS/('polygon_light_'+uuid4().hex[:10])
    archive = pair.REPORTS/'package-seg.zip'
    if sha256(archive.read_bytes()).hexdigest()!=probe.ARCHIVE:
        raise ValueError('Unexpected data')
    folder.mkdir()
    print(folder,flush=True)
    previous = {}
    for line in (pair.REPORTS/'polygon_30cd6b4724/rows.jsonl').read_bytes().splitlines():
        row = json.loads(line)
        if row['group']=='detector':
            previous[row['sha256']] = row
    if len(previous)!=40:
        raise ValueError('Wrong control size')
    with ZipFile(archive) as z:
        groups = probe.splits(z)
        train(z,groups,folder)
        model = LightSegmenter(folder)
        stats = defaultdict(list)
        for key,image,truth,boxes in read(z,groups['test']):
            cases = [('annotated',boxes,[(j,j) for j in range(len(boxes))])]
            if key in previous:
                old = previous.pop(key)
                cases.append(('detector',[r['bounds'] for r in old['regions']],old['matches']))
            for group,prompts,matches in cases:
                start = perf_counter()
                regions = model.predict(image,prompts)
                elapsed = (perf_counter()-start)*1000
                values,counts = bench.stats(truth,regions,image.shape,matches)
                stats[group].append((values,counts,elapsed))
        if previous:
            raise ValueError('Missing test images')
        report = bench.summarize(stats)
        report['scope'] = 'CPU only. Timing includes crop, inference and polygon creation.'
        (folder/'summary.json').write_text(json.dumps(report,indent=2,allow_nan=False))
        print('Done')


if __name__=='__main__':
    main()
