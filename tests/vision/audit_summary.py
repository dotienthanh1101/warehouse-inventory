"""Check and summarize paired_audit outputs without opening original images."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
import statistics
import numpy as np
from run import maximum_matches, iou


def area(b):
    return (b[2]-b[0])*(b[3]-b[1])


def intersection(a,b):
    return max(0,min(a[2],b[2])-max(a[0],b[0])) * max(0,min(a[3],b[3])-max(a[1],b[1]))


def score(example, name):
    out = example[name]
    truth = example['expected']
    pred = out['predicted']
    if len(pred) != len(out['assigned']) or not 0 < out['ms'] < 60000:
        raise ValueError('Incomplete record')
    for b in pred+[q['bounds'] for q in truth]:
        if len(b)!=4 or not all(map(math.isfinite,b)) or b[0]>=b[2] or b[1]>=b[3]:
            raise ValueError('Invalid bounds')
    pairs = maximum_matches(truth,[dict(bounds=b) for b in pred])
    if pairs != [tuple(p) for p in out['matches']]:
        raise ValueError('Mismatched labels')
    hits = {i for i,_ in pairs}
    chosen = {j for _,j in pairs}
    labeled = [(i,j) for i,j in pairs if truth[i].get('marker_id') is not None]
    wrong = {i for i,j in labeled if truth[i]['marker_id'] != out['assigned'][j]}
    n = len(hits)
    values = Counter(images=1,expected=len(truth),predicted=len(pred),matched=n,
        missed=len(truth)-n,extra=len(pred)-n,correct_geometry=int(n==len(pred)==len(truth)),
        assignment_checked=len(labeled),wrong_assignment=len(wrong))
    if example['expected_codes'] is not None:
        desired,found = Counter(example['expected_codes']),Counter(out['marker_ids'])
        values.update(codes_expected=sum(desired.values()),missing_codes=sum((desired-found).values()),
                      extra_codes=sum((found-desired).values()))
    if not any(values[key] for key in ('missed','extra','wrong_assignment','missing_codes','extra_codes')):
        values['exact'] += 1
    # Diagnostic categories describe overlap only, not semantic causes.
    for j,b in enumerate(pred):
        covered = [q for q in truth if intersection(q['bounds'],b)>=.8*area(q['bounds'])]
        values['possible_joined_boxes'] += int(len(covered)>=2)
        if j in chosen:
            continue
        best = max((iou(q['bounds'],b) for q in truth),default=0)
        if best>=.5:
            values['extra_duplicate'] += 1
        elif len(covered)>=2:
            values['extra_enclosing'] += 1
        elif best>=.25:
            values['extra_iou_025_to_05'] += 1
        elif best>0:
            values['extra_low_overlap'] += 1
        else:
            values['extra_disjoint'] += 1
    for i,q in enumerate(truth):
        box = q['bounds']
        values['multiply_detected_objects'] += int(sum(iou(box,b)>=.5 for b in pred)>1)
        if i not in hits:
            best = max((iou(box,b) for b in pred),default=0)
            key = 'miss_unmatched' if best>=.5 else 'miss_near' if best>=.25 else 'miss_low' if best>0 else 'miss_disjoint'
            values[key] += 1
    return values,hits,wrong


def summarize(rows):
    totals = [Counter(),Counter()]
    times = [[],[]]
    peaks = [0,0]
    changes = Counter(gained=0,lost=0,better=0,worse=0,mixed=0,unchanged=0,
                      new_assignment_errors=0,changed_hit_images=0)
    for row in rows:
        stats = []
        for i,name in enumerate(('original','trial')):
            stats.append(score(row,name))
            totals[i].update(stats[-1][0])
            times[i].append(row[name]['ms'])
            peaks[i] = max(peaks[i],row[name]['peak_extra_bytes'])
        (base,old,wrong0),(candidate,new,wrong1) = stats
        lost = old-new
        gain = new-old
        changes.update(gained=len(gain),lost=len(lost),changed_hit_images=int(old!=new),
                       new_assignment_errors=len(wrong1-wrong0))
        keys = ('missed','extra','missing_codes','extra_codes','wrong_assignment')
        improved = bool(gain or wrong0-wrong1 or any(candidate[k]<base[k] for k in keys))
        worse = bool(lost or wrong1-wrong0 or any(candidate[k]>base[k] for k in keys))
        changes['mixed' if improved and worse else 'worse' if worse else 'better' if improved else 'unchanged'] += 1
    for row,ms,peak in zip(totals,times,peaks):
        n = row['matched']
        row.update(precision=round(n/max(1,row['predicted']),5),recall=round(n/max(1,row['expected']),5),
                   f1=round(2*n/max(1,row['predicted']+row['expected']),5),
                   median_ms=round(statistics.median(ms),2),p95_ms=round(float(np.percentile(ms,95)),2),
                   peak_extra_mib=round(peak/2**20,2))
        for k in ('exact','extra_duplicate','extra_enclosing','extra_iou_025_to_05',
                  'extra_low_overlap','extra_disjoint','possible_joined_boxes','multiply_detected_objects'):
            row.setdefault(k,0)
    a,b = totals
    regressions = [k for k in ('lost','worse','mixed','new_assignment_errors') if changes[k]]
    regressions += [k for k in ('median_ms','p95_ms') if b[k]>=a[k]]
    return dict(original=a,trial=b,changes=changes,regressions=regressions)


def report(folder):
    meta = json.loads((folder/'manifest.json').read_bytes())
    raw = (folder/'rows.jsonl').read_bytes()
    if meta['status']!='complete' or sha256(raw).hexdigest()!=meta['rows_sha256']:
        raise ValueError('Partial or changed run')
    groups = defaultdict(list)
    seen = set()
    for line in raw.splitlines():
        row = json.loads(line)
        if row['sha256'] in seen:
            raise ValueError('Repeated image')
        seen.add(row['sha256'])
        groups[row['group']].append(row)
    if (set(groups)!={'history','camera','synthetic','external'} or
            {k:len(v) for k,v in groups.items()}!=meta['counts']):
        raise ValueError('Missing cohort')
    results = {key:summarize(rows) for key,rows in groups.items()}
    reasons = ['no_independent_warehouse_holdout','no_end_to_end_trial']
    reasons.extend(key for key,value in results.items() if value['regressions'])
    base,trial = (results['history'][k] for k in ('original','trial'))
    for key in ('matched','exact'):
        if trial[key]<=base[key]:
            reasons.append('no_gain_'+key)
    return dict(cohorts=results,hold_for=reasons,source_sha256=meta['rows_sha256'])


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    args = parser.parse_args()
    result = report(args.folder)
    with (args.folder/'summary.json').open('x',encoding='utf8') as dest:
        json.dump(result,dest,indent=2,allow_nan=False)
    print(json.dumps(result))
