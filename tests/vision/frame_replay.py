"""Replay box deferral on frozen outputs and verify the affected cases against a fresh run."""
import argparse
from collections import defaultdict
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

import audit_summary as audit
import check_frame_review as check
import frame_review
import run


def rescore(row):
    result = deepcopy(row)
    out = result['trial']
    index = frame_review.envelope(out['predicted'], out['marker_ids'], *row['size'])
    if index is not None and all(mid is None for mid in out['assigned']):
        result['deferred'] = out['predicted'].pop(index)
        out['assigned'].pop(index)
        out['matches'] = [list(pair) for pair in run.maximum_matches(
            result['expected'], [dict(bounds=b) for b in out['predicted']])]
    return result


def replay(folder):
    audit.report(check.SOURCE)
    meta = json.loads((folder/'summary.json').read_bytes())
    if sha256(Path(frame_review.__file__).read_bytes()).hexdigest()!=meta['rule_sha256']:
        raise ValueError('Different deferral rule')
    records = [json.loads(line) for line in (folder/'rows.jsonl').read_bytes().splitlines()]
    fresh = {r['sha256']:r for r in records}
    if len(fresh)!=len(records):
        raise ValueError('Duplicate samples')
    groups = defaultdict(list)
    previous = defaultdict(list)
    deferred = []
    for line in (check.SOURCE/'rows.jsonl').read_bytes().splitlines():
        row = json.loads(line)
        new = rescore(row)
        key = row['sha256']
        if 'deferred' in new:
            deferred.append(key)
            if key not in fresh:
                raise ValueError('No new inference for changed output')
        if key in fresh:
            measured = fresh.pop(key)
            if measured['expected']!=row['expected'] or measured['group']!=row['group']:
                raise ValueError('Label mismatch')
            for name in ('original','trial'):
                for field in ('predicted','matches','assigned','marker_ids'):
                    if new[name][field]!=measured[name][field]:
                        raise ValueError('Replay mismatch: '+field)
        groups[row['group']].append(new)
        previous[row['group']].append(dict(new,original=row['trial']))
    if len(fresh)!=24 or any(row['group']!='additional' for row in fresh.values()):
        raise ValueError('Wrong additional control set')
    results = {}
    for group,rows in groups.items():
        stats = audit.summarize(rows)
        stats['vs_previous_trial'] = audit.summarize(previous[group])['changes']
        for name in ('trial','original'):
            for field in ('median_ms','p95_ms','peak_extra_mib'):
                del stats[name][field]
        del stats['regressions']
        results[group] = stats
    return dict(scope='Geometry replay only. For fresh timing see summary.json.',
                verified_deferred=deferred, cohorts=results)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    args = parser.parse_args()
    results = replay(args.folder)
    with (args.folder/'replay.json').open('x',encoding='utf8') as f:
        json.dump(results,f,indent=2)
    print('Verified deferred regions',len(results['verified_deferred']))
