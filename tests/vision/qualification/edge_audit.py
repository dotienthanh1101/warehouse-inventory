"""Replay saved proposals. No detector timing or identity scoring."""
import json
from uuid import uuid4
from hashlib import sha256
import parcel2d
import parcel_audit
from overlap_audit import bench,combined_candidate,Hybrid,cv2,np,torch,pair,measure,summarize
from edge_preview import EdgePreview


def main():
    cv2.setNumThreads(1)
    torch.set_num_threads(1)
    data = json.loads((pair.REPORTS/'parcel2d_e31f08df68/report.json').read_bytes())
    model = EdgePreview(Hybrid(combined_candidate.verified_model()))
    totals = []
    overlaps = []
    per_image = []
    for row,(im,raw,ann) in zip(data['rows'],parcel2d.samples(),strict=True):
        if row['sha256']!=sha256(raw).hexdigest() or row['image']!=im['id']:
            raise ValueError('Source mismatch')
        frame = cv2.imdecode(np.frombuffer(raw,np.uint8),1)
        truth = [np.asarray(label['segmentation'][0],np.int32).reshape(-1,2) for label in ann]
        boxes,matches = row['trial']['predicted'],row['trial']['matches']
        regions = model.predict(frame,boxes)
        metrics,counts = bench.stats(truth,regions,frame.shape,matches)
        totals.append((metrics,counts,0))
        per_image.append(dict(image=im['id'],metrics=metrics,reasons=counts))
        overlaps.extend(measure(frame,truth,boxes,matches,model,regions=regions))
    summary = bench.summarize(dict(all=totals))['all']
    for field in ('median_ms','p95_ms'):
        summary['metrics'].pop(field)
    out = pair.REPORTS/('edge_'+uuid4().hex[:10]+'.json')
    result = dict(summary=summary,overlap=summarize(overlaps),images=per_image)
    out.write_text(json.dumps(result,indent=2,allow_nan=False))
    print(out,summary,result['overlap'])


if __name__=='__main__':
    main()
