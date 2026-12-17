"""Recheck saved paired measurements and distinguish proposals from pending regions."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import release_audit as audit


def verify(folder):
    report = json.loads((folder/'report.json').read_bytes())
    data = (folder/'rows.jsonl').read_bytes()
    if sha256(data).hexdigest()!=report['rows_sha256'] or report['sources']!=audit.warehouse.sources():
        raise ValueError('Inputs or detector changed')
    rows = [json.loads(line) for line in data.splitlines()]
    groups = audit.independent.load()
    if len(rows)!=28 or len({v['sha256'] for v in rows})!=28:
        raise ValueError('Missing or duplicate images')
    by_id = {r['image']:r for r in rows}
    for group,(images,_,meta) in groups.items():
        for im in images:
            k = im['image_id']
            r = by_id[k]
            if (r['group']!=group or r['expected']!=im['boxes'] or r['sha256']!=meta[k]['sha256']
                    or r['expected_codes']!=([im['boxes'][0]['marker_id']] if group=='tampar' else None)):
                raise ValueError('Ground truth mismatch')
        summary = audit.warehouse.audit.summarize([r for r in rows if r['group']==group])
        if summary!=report['groups'][group]:
            raise ValueError('Summary mismatch')
    answers = report['comparison']
    assessment = audit.warehouse.assess(rows,answers)
    issues = assessment['failures']
    if assessment['analysis']!=report['analysis']:
        raise ValueError('Analysis mismatch')
    for group,summary in report['groups'].items():
        for reason in summary['regressions']:
            issues[group+'_'+reason] += 1
    counts = {}
    for name in ('original','trial'):
        counts[name] = Counter()
        for r in rows:
            d = r[name]
            if len(d['review'])!=d['pending_regions']:
                raise ValueError('Incomplete manual queue')
            counts[name].update(proposals=len(d['predicted']),pending=len(d['review']),
                                total=len(d['predicted'])+len(d['review']))
        if not answers:
            continue
        ans = answers[name]
        elapsed = sum(r[name]['ms'] for r in rows if r['group']=='tampar')
        if (len(ans['ms'])!=2 or median(ans['ms'])!=ans['gallery_ms'] or
                elapsed+ans['gallery_ms']!=ans['combined_ms']):
            raise ValueError('Timing mismatch')
        images = [audit.identity.replay.replace_boxes(im,by_id[im['image_id']][name])
                  for im in groups['tampar'][0]]
        pairs = ans['pairs']
        if len(pairs)!=44 or audit.identity.decisions(pairs,images)!=ans['queries']:
            raise ValueError('Missing comparison')
        for pair in pairs:
            a,_,b,_ = pair['pair']
            same = by_id[a]['expected'][0]['physical_id']==by_id[b]['expected'][0]['physical_id']
            if same!=pair['same_physical']:
                raise ValueError('Identity label mismatch')
            if pair['outcome']=='suspected_duplicate':
                counts[name]['same_warned' if same else 'different_warned'] += 1
    if dict(issues)!=report['failures'] or report['status']!=('hold' if issues else 'eligible_for_release_review'):
        raise ValueError('Decision mismatch')
    return dict(status=report['status'],issues=issues,counts=counts)


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    print(json.dumps(verify(parser.parse_args().folder),indent=2))
