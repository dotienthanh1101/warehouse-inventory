"""Check paired offline measurements. Emits a decision, never deploys."""
from collections import Counter,defaultdict
from hashlib import sha256
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import combined_audit as combined
import audit_summary as audit


def regression(row):
    old,new = row['original'],row['trial']
    reasons = []
    if new['optional_fallback']:
        reasons.append('optional_failure')
    if old['masks']!=new['masks']:
        reasons.append('changed_comparison_masks')
    if Counter(old['marker_ids'])-Counter(new['marker_ids']):
        reasons.append('lost_code')
    for name in ('original','trial'):
        if len(row[name]['states'])!=len(row[name]['predicted']):
            raise ValueError('Incomplete proposal states')
    _,a,wrong_a = audit.score(row,'original')
    _,b,wrong_b = audit.score(row,'trial')
    if a-b:
        reasons.append('lost_object')
    if wrong_b-wrong_a:
        reasons.append('new_assignment_error')
    if len(new['predicted'])-len(b)>len(old['predicted'])-len(a):
        reasons.append('added_false_region')
    if row['expected_codes'] is not None:
        labels = Counter(row['expected_codes'])
        if (Counter(new['marker_ids'])-labels)-(Counter(old['marker_ids'])-labels):
            reasons.append('new_false_code')
    for which in ('original','trial'):
        d = row[which]
        matched = {j for _,j in d['matches']}
        if which=='trial' and any(j not in matched and state=='proposed'
                                  for j,state in enumerate(d['states'])):
            reasons.append('clear_unmatched_box')
    return reasons


def check(folder):
    summary = json.loads((folder/'summary.json').read_bytes())
    identities = json.loads((folder/'identity.json').read_bytes())
    raw = (folder/'rows.jsonl').read_bytes()
    if (summary['rows_sha256']!=sha256(raw).hexdigest() or identities['source']!=summary['rows_sha256']
            or summary['sources']!=combined.sources()):
        raise ValueError('Invalid provenance')
    groups = defaultdict(list)
    seen = set()
    for line in raw.splitlines():
        row = json.loads(line)
        if row['sha256'] in seen:
            raise ValueError('Duplicate')
        groups[row['group']].append(row)
        seen.add(row['sha256'])
    if {k:len(v) for k,v in groups.items()}!={'history_stress':12,'small':15,'control':16,'camera':14}:
        raise ValueError('Missing group')
    issues = {}
    for group,rows in groups.items():
        data = audit.summarize(rows)
        if summary[group]!=data:
            raise ValueError('Mismatched metrics')
        problems = Counter(reason for row in rows for reason in regression(row))
        problems.update(data['regressions'])
        if group!='history_stress':
            scores = identities[group]
            old,new = scores['original'],scores['trial']
            if old.keys()!=new.keys() or not old:
                raise ValueError('Incomplete identity results')
            problems.update({k:scores['stats'][k] for k in
                ('lost','false_auto_new','lost_suspicions','new_false_suspicions') if scores['stats'][k]})
            for k,v in old.items():
                if v['correct'] and not new[k]['correct']:
                    problems['lost_first_reference'] += 1
                if v['manual'] and not new[k]['manual']:
                    problems['changed_manual_decision'] += 1
        issues[group] = dict(problems)
    limits = ['reused_datasets','no_independent_labeled_warehouse_holdout',
              'gallery_time_not_paired_per_frame']
    if not any(summary[g]['trial']['matched']>summary[g]['original']['matched'] for g in groups):
        issues['global'] = {'no_localization_gain':1}
    status = 'regression' if any(issues.values()) else 'ready_for_independent_validation'
    return dict(issues=issues,limits=limits,status=status,inventory_modified=False)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    folder = parser.parse_args().folder
    outcome = check(folder)
    with (folder/'decision.json').open('x',encoding='utf8') as f:
        json.dump(outcome,f,indent=2)
    print(outcome)
