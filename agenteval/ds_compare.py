"""Pair scores by ID against an optional, local, de-identified baseline."""
import hashlib
import json

def suite_id(cases):
    raw=json.dumps(cases,sort_keys=True,ensure_ascii=False,separators=(',',':'))
    return hashlib.sha256(raw.encode()).hexdigest()

def compare(base,run,cases):
    ids=[c['id'] for c in cases]
    flags=base['passed']
    if (base['model']!=run['model'] or base['suite_id']!=suite_id(cases)
            or set(flags)!=set(ids) or not all(type(x) is bool for x in flags.values())
            or [r['id'] for r in run['rows']]!=ids[:len(run['rows'])]):
        raise ValueError('模型或用例集不一致，无法进行配对比较。')
    result={'fixed':[],'regressed':[],'both_failed':[],'both_passed':[]}
    for r in run['rows']:
        before=flags[r['id']]
        after=r['passed']
        label=('both_passed' if after else 'regressed') if before else ('fixed' if after else 'both_failed')
        result[label].append(r['id'])
    result['paired']=len(run['rows'])
    result['prior_passed']=len(result['both_passed'])+len(result['regressed'])
    return result
