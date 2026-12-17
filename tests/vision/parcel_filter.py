"""Offline quality filter for the frozen Package-seg experiment. See parcel_probe for attribution."""
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter
from uuid import uuid4
import zipfile

import cv2
import numpy as np
import torch
from torch import nn
from torchvision.ops import roi_align

import parcel_probe as probe
import run
from compare_detector import BASELINE
from compare_parcels import summarize

ROOT = run.ROOT / 'docs/test_reports'
# Validation constraint fixed before looking at test predictions.
MAX_EXTRA_PER_IMAGE = .5


def proposals(encoded, output, threshold):
    boxes = probe.decode(output, threshold)
    if not boxes:
        return boxes, torch.empty((0, 392))
    coords = torch.tensor([b['bounds'] for b in boxes], dtype=torch.float32)
    roi = [coords * probe.GRID]
    pooled = roi_align(encoded[None].float(), roi, 1, sampling_ratio=3, aligned=True).flatten(1)
    scores = roi_align(output[None,:1].sigmoid(), roi, 2, sampling_ratio=2, aligned=True).flatten(1)
    return boxes, torch.cat([pooled, scores, coords], dim=1)


def hits(labels, boxes):
    return run.maximum_matches([dict(bounds=b) for b in labels], boxes)


def extract(rows, archive, model, net, threshold):
    result = []
    for start in range(0, len(rows), probe.BATCH):
        batch = rows[start:start+probe.BATCH]
        frames = [cv2.imdecode(np.frombuffer(archive.read(name), np.uint8), 1) for name,_ in batch]
        x = probe.features(model, frames)
        for (_,labels), features, output in zip(batch, x, probe.predict(net,x), strict=True):
            boxes, vectors = proposals(features, output, threshold)
            result.append((labels, boxes, vectors))
    return result


def fit(samples):
    x = torch.cat([v for _,_,v in samples])
    target = []
    for labels, boxes, _ in samples:
        matched = {j for _,j in hits(labels, boxes)}
        target.extend(float(j in matched) for j in range(len(boxes)))
    y = torch.tensor(target)
    if not 0 < sum(target) < len(target):
        raise ValueError('Both positive and negative proposals required')
    model = nn.Sequential(nn.BatchNorm1d(x.shape[1]), nn.Linear(x.shape[1],64),
                          nn.GELU(), nn.Dropout(.3), nn.Linear(64,1))
    optimizer = torch.optim.AdamW(model.parameters(), lr=.002)
    for _ in range(12):
        model.train()
        for idx in torch.randperm(len(y)).split(128):
            if len(idx) < 2:
                continue
            loss = nn.functional.binary_cross_entropy_with_logits(model(x[idx]).flatten(), y[idx])
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            optimizer.step()
    return model.eval(), dict(positive=int(y.sum()), negative=int(len(y)-y.sum()))


def select(boxes, scores, threshold):
    return [box for box, score in zip(boxes, scores, strict=True) if score >= threshold]


@torch.no_grad()
def calibrate(samples, model):
    scored = [(labels,b,model(v).sigmoid().flatten().tolist()) for labels,b,v in samples]
    sweep = []
    for step in range(0, 101, 2):
        cutoff = step / 100
        correct = extra = 0
        for labels, boxes, scores in scored:
            keep = select(boxes, scores, cutoff)
            n = len(hits(labels, keep))
            correct += n
            extra += len(keep) - n
        sweep.append(dict(cutoff=cutoff, matched=correct, extra=extra))
    valid = [r for r in sweep if r['extra'] <= MAX_EXTRA_PER_IMAGE * len(samples)]
    best = max(valid, key=lambda r:(r['matched'], -r['extra']))
    if not best['matched']:
        raise ValueError('No useful validation threshold')
    return best, sweep


@torch.no_grad()
def test(rows, old, archive, model, net, quality, threshold, cutoff):
    recorded = []
    lost = gained = 0
    def predict(frame):
        x = probe.features(model,[frame])
        boxes, v = proposals(x[0], probe.predict(net,x)[0], threshold)
        return select(boxes, quality(v).sigmoid().flatten().tolist(), cutoff)

    for (name,labels), ref in zip(rows,old,strict=True):
        raw = archive.read(name)
        if sha256(raw).hexdigest()!=ref['image_sha256'] or len(labels)!=ref['expected']:
            raise ValueError('Changed evaluation order or labels')
        frame = cv2.imdecode(np.frombuffer(raw, np.uint8), 1)
        if not recorded:
            predict(frame)
        torch.cuda.synchronize()
        start = perf_counter()
        kept = predict(frame)
        torch.cuda.synchronize()
        ms = (perf_counter()-start)*1000
        current = sorted(i for i,_ in hits(labels, kept))
        earlier = set(ref['runs'][1][0])
        lost += len(earlier-set(current))
        gained += len(set(current)-earlier)
        recorded.append(dict(image_sha256=ref['image_sha256'],expected=len(labels),
                             runs=[ref['runs'][0], [current,len(kept),ms]]))
    return dict(filtered=summarize(recorded,1),lost_vs_probe=lost,gained_vs_probe=gained,rows=recorded)


def main():
    run.ensure_backend_stopped()
    torch.manual_seed(42)
    torch.set_num_threads(2)
    path = ROOT/'package-seg.zip'
    trained = ROOT/'parcel_dino_01'
    weights = trained/'head.safetensors'
    previous = ROOT/'parcel_pair_b51f80684a.json'
    ref = json.loads(previous.read_bytes())
    meta = ref['model']
    if not (sha256(path.read_bytes()).hexdigest()==probe.ARCHIVE==meta['archive_sha256']
            and meta['model']==probe.MODEL and ref['original_sha256']==BASELINE
            and run.source_guard(run.ROOT)['backend/app/vision/box_analysis.py']==BASELINE
            and sha256(weights.read_bytes()).hexdigest()==ref['weights_sha256']):
        raise ValueError('Unexpected source, dataset or weights')
    with run.offline_models(), zipfile.ZipFile(path) as archive:
        from transformers import AutoModel
        groups = probe.splits(archive)
        counts = {k:dict(images=len(v),objects=sum(len(b) for _,b in v)) for k,v in groups.items()}
        if counts != ref['splits']:
            raise ValueError('Changed splits')
        model = AutoModel.from_pretrained(probe.MODEL,revision=meta['revision'],
                                         local_files_only=True,use_safetensors=True).eval().cuda()
        net = probe.head().cuda().eval()
        net.load_state_dict(probe.load_file(str(weights)))
        args = archive, model, net, meta['threshold']
        quality, labels = fit(extract(groups['train'], *args))
        print('Training labels',labels,flush=True)
        best, sweep = calibrate(extract(groups['val'], *args), quality)
        print('Validation',best,flush=True)
        folder = ROOT/('parcel_filter_'+uuid4().hex[:10])
        folder.mkdir()
        probe.save_file(quality.state_dict(),str(folder/'filter.safetensors'))
        config = dict(splits=counts, training_proposals=labels, validation=best, sweep=sweep,
                      extra_per_image_limit=MAX_EXTRA_PER_IMAGE,seed=42,
                      source_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                      reference_sha256=sha256(previous.read_bytes()).hexdigest())
        (folder/'config.json').write_text(json.dumps(config,indent=2),encoding='utf8')
        run.ensure_backend_stopped()
        results = test(groups['test'],ref['rows'],archive,model,net,quality,meta['threshold'],best['cutoff'])
        results.update(original=ref['original'],probe=ref['trial'],
                       scope='Reused Package-seg test. Prior baseline timings. Filter only locates boxes. No deployment.')
        (folder/'test.json').write_text(json.dumps(results,indent=2,allow_nan=False),encoding='utf8')
        print(folder,results['filtered'])


if __name__=='__main__':
    main()
