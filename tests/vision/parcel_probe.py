"""Experimental detector only. Never loaded by the inventory API.

Package-seg, factorypackage (2024), revised masks and splits by Ultralytics,
CC BY 4.0 https://creativecommons.org/licenses/by/4.0/
https://universe.roboflow.com/factorypackage/factory_package
https://github.com/ultralytics/assets/releases/download/v0.0.0/package-seg.zip
Changes: convert instance polygons to axis-aligned boxes and resize images.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import time
import zipfile

import cv2
import numpy as np
import torch
from torch import nn
from torchvision.ops import nms
from safetensors.torch import save_file, load_file
import run as harness

ARCHIVE = 'aa8364832974349fed7d3115adc54a220003bae07e62ffde87b2a80cd5e04fbd'
MODEL = 'facebook/dinov2-small'
GRID = 28
SIDE = GRID * 14
BATCH = 8


def splits(archive):
    seen = set()
    groups = {}
    for split in ('train', 'val', 'test'):
        rows = []
        for name in sorted(archive.namelist()):
            if not name.startswith('images/' + split + '/') or not name.endswith('.jpg'):
                continue
            digest = sha256(archive.read(name)).digest()
            if digest in seen:
                raise ValueError('Duplicate image in archive')
            seen.add(digest)
            label = name.replace('images/', 'labels/').replace('.jpg', '.txt')
            boxes = []
            for line in archive.read(label).splitlines():
                if not line.strip():
                    continue
                category, *coords = line.split()
                points = np.asarray(coords, dtype=np.float32).reshape(-1, 2)
                if category != b'0' or len(points) < 3 or not ((points >= 0) & (points <= 1)).all():
                    raise ValueError('Invalid package label')
                boxes.append(np.r_[points.min(0), points.max(0)].tolist())
            rows.append((name, boxes))
        groups[split] = rows
    return groups


def head():
    return nn.Sequential(nn.Conv2d(384, 96, 1), nn.GroupNorm(8, 96), nn.GELU(),
                         nn.Conv2d(96, 96, 3, padding=1), nn.GroupNorm(8, 96), nn.GELU(),
                         nn.Conv2d(96, 5, 1))


def targets(boxes):
    out = np.zeros((5, GRID, GRID), dtype=np.float32)
    for left, top, right, bottom in boxes:
        x, y = (left + right) * GRID / 2, (top + bottom) * GRID / 2
        w, h = (right - left) * GRID, (bottom - top) * GRID
        if min(w, h) <= 0:
            continue
        for j in range(max(0, int(y)-1), min(GRID, int(y)+2)):
            for i in range(max(0, int(x)-1), min(GRID, int(x)+2)):
                dx, dy = x-i-.5, y-j-.5
                if max(abs(dx), abs(dy)) > .8:
                    continue
                if out[0,j,i] and dx*dx + dy*dy >= np.square(out[1:3,j,i]).sum():
                    continue
                out[:,j,i] = (1, dx, dy, np.log(w), np.log(h))
    return torch.from_numpy(out)


def features(model, frames):
    batch = np.stack([cv2.resize(frame, (SIDE, SIDE), interpolation=cv2.INTER_AREA)
                      for frame in frames])
    x = torch.from_numpy(batch).to('cuda').permute(0,3,1,2).flip(1).float().div_(255)
    x.sub_(x.new_tensor([.485,.456,.406])[None,:,None,None])
    x.div_(x.new_tensor([.229,.224,.225])[None,:,None,None])
    with torch.no_grad(), torch.autocast('cuda', dtype=torch.float16):
        patch = model(pixel_values=x).last_hidden_state[:,1:]
    return patch.transpose(1,2).reshape(len(frames),384,GRID,GRID).half().cpu()


def encode(model, rows, archive):
    x = torch.empty((len(rows),384,GRID,GRID), dtype=torch.float16)
    for i in range(0,len(rows),BATCH):
        frames = [cv2.imdecode(np.frombuffer(archive.read(name), np.uint8), 1)
                  for name,_ in rows[i:i+BATCH]]
        x[i:i+BATCH] = features(model,frames)
        if i % 400 == 0:
            print('Encoded',i,len(rows),flush=True)
    return x


def decode(row, threshold):
    score = row[0].sigmoid()
    j,i = torch.where(score >= threshold)
    center = torch.stack([i,j],1) + .5 + row[1:3,j,i].T
    radius = row[3:5,j,i].T.clamp(-4,4).exp() / 2
    boxes = torch.cat([center-radius,center+radius],1).div(GRID).clamp(0,1)
    confidence = score[j,i]
    keep = nms(boxes,confidence,.4)[:80]
    return [{'bounds': b} for b in boxes[keep].tolist() if b[0]<b[2] and b[1]<b[3]]


def score(rows, outputs, threshold):
    matched = expected = predicted = exact = under = over = 0
    for (_,truth), row in zip(rows,outputs,strict=True):
        boxes = decode(row,threshold)
        hits = len(harness.maximum_matches([{'bounds':b} for b in truth],boxes))
        matched += hits
        expected += len(truth)
        predicted += len(boxes)
        exact += int(hits == len(truth) == len(boxes))
        under += len(boxes) < len(truth)
        over += len(boxes) > len(truth)
    return dict(images=len(rows),expected=expected,predicted=predicted,matched=matched,
                exact=exact,under=under,over=over,f1=2*matched/max(1,expected+predicted))


@torch.no_grad()
def predict(net, x):
    net.eval()
    return torch.cat([net(a.cuda().float()).cpu() for a in x.split(16)])


def train(net, model, groups, archive, out):
    x = encode(model,groups['train'],archive)
    y = torch.stack([targets(b) for _,b in groups['train']])
    val = encode(model,groups['val'],archive)
    opt = torch.optim.AdamW(net.parameters(),lr=.001)
    best = -1
    for epoch in range(1,13):
        net.train()
        for idx in torch.randperm(len(y)).split(24):
            data = x.index_select(0,idx).cuda().float()
            truth = y.index_select(0,idx).cuda()
            pred = net(data)
            mask = truth[:,0]
            error = (pred[:,0].sigmoid()-mask).abs()
            ce = nn.functional.binary_cross_entropy_with_logits(pred[:,0],mask,reduction='none')
            reg = nn.functional.smooth_l1_loss(pred[:,1:],truth[:,1:],reduction='none',beta=.25)
            loss = ((ce*error.square()).sum() + (reg*mask[:,None]).sum()) / mask.sum().clamp_min(1)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
        if epoch % 3 == 0:
            outputs = predict(net,val)
            for threshold in (.25,.35,.45,.55,.65):
                metrics = score(groups['val'],outputs,threshold)
                if metrics['f1'] > best:
                    best = metrics['f1']
                    save_file(net.state_dict(),str(out/'head.safetensors'))
                    meta = dict(model=MODEL,revision=model.config._commit_hash,epoch=epoch,
                                threshold=threshold,validation=metrics,archive_sha256=ARCHIVE)
                    (out/'model.json').write_text(json.dumps(meta,indent=2),encoding='utf8')
            print('Epoch',epoch,'best validation F1',round(best,4),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('out',type=Path)
    args = parser.parse_args()
    if sha256(args.archive.read_bytes()).hexdigest() != ARCHIVE:
        raise ValueError('Archive fingerprint mismatch')
    harness.ensure_backend_stopped()
    torch.manual_seed(42)
    torch.set_num_threads(2)
    with zipfile.ZipFile(args.archive) as archive, harness.offline_models():
        from transformers import AutoModel
        groups = splits(archive)
        model = AutoModel.from_pretrained(MODEL,local_files_only=True,use_safetensors=True).eval().cuda()
        net = head().cuda()
        args.out.mkdir(parents=True,exist_ok=False)
        train(net,model,groups,archive,args.out)
        net.load_state_dict(load_file(str(args.out/'head.safetensors')))
        meta = json.loads((args.out/'model.json').read_text(encoding='utf8'))
        started = time.perf_counter()
        output = predict(net,encode(model,groups['test'],archive))
        elapsed = time.perf_counter()-started
        result = score(groups['test'],output,meta['threshold'])
        result['batch_seconds'] = elapsed
        (args.out/'test.json').write_text(json.dumps(result,indent=2),encoding='utf8')
        print(result)


if __name__ == '__main__':
    main()
