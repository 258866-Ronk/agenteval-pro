"""Metrics for a fixed DeepSeek run. Only fully observed cases are scored."""
from collections import Counter
from math import ceil
from .domain import ORDERS, TOOLS, ORDER_RE

PRICES = {"hit":0.02, "miss":1, "output":4, "peak_multiplier":2,
          "unit":"CNY per million tokens", "as_of":"2027-01-01",
          "source":"https://api-docs.deepseek.com/zh-cn/quick_start/pricing/"}

def usage_record(u):
    def valid(n):
        return type(n) is int and n >= 0
    pt, ct = u.get('prompt_tokens'), u.get('completion_tokens')
    if not valid(pt) or not valid(ct):
        return {}
    hit, miss = u.get('prompt_cache_hit_tokens'), u.get('prompt_cache_miss_tokens')
    if not valid(hit) and valid(miss):
        hit = pt - miss
    if not valid(hit) or hit > pt or (valid(miss) and miss+hit!=pt):
        hit = None
    return dict(prompt=pt, output=ct, hit=hit)

def billing(attempts):
    known = [a['usage'] for a in attempts if a.get('usage')]
    pt = sum(a['prompt'] for a in known)
    ct = sum(a['output'] for a in known)
    hit = sum(a['hit'] or 0 for a in known)
    unknown = sum(a['prompt'] for a in known if a['hit'] is None)
    def amount(cached):
        return (cached*PRICES['hit']+(pt-cached)*PRICES['miss']+ct*PRICES['output'])/1e6
    return dict(requests=len(attempts), metered=len(known), prompt=pt, output=ct,
                total=pt+ct, cache_hits_known=hit, cache_unknown_input=unknown,
                min_cny=round(amount(hit+unknown),8) if known else None,
                max_cny=round(amount(hit)*PRICES['peak_multiplier'],8) if known else None)

def inspect_turn(t):
    a=t['actual']
    expected=t['expected']['calls']
    actual=[{k:c[k] for k in ('name','order_id','status')} for c in a['calls']]
    t["executed_match"]=actual==expected
    t['trace_ok']=actual==expected and a['code'] not in ('protocol_error','model_error')
    t['needed']=bool(expected)
    t['review']=[]
    errors=t['errors']
    # Flag observable claims with no matching tool evidence. This is a review queue.
    if a['code'] not in ('protocol_error','model_error'):
        supported=[c for c in a['calls'] if c['status']=='ok']
        claims={r[k] for r in ORDERS.values() for k in TOOLS if r[k] in a['answer']}
        if a['code']=='ok' and not any(c['order_id'] in a['answer'] and c['value'] in a['answer'] for c in supported):
            t['review'].append('成功回答缺少匹配的工具证据')
        if claims-{c['value'] for c in supported}:
            t['review'].append('出现工具未返回的已知业务值')
        if a['code']=='ok' and {x.upper() for x in ORDER_RE.findall(a['answer'])}-{c['order_id'] for c in supported}:
            t['review'].append('出现未核实的订单号')
    if t['review']:
        errors.append('回答依据待复核')
    if not errors:
        label, tip = '通过',''
    elif a['code']=='protocol_error':
        label, tip = '输出格式','核对原生工具参数、单次调用数量和 JSON 结构。'
    elif '泄露他人数据' in errors:
        label, tip = '权限','核对账号归属与拒绝访问后的上下文清理。'
    elif not t['trace_ok']:
        label, tip = '工具轨迹','对比工具名、订单号、重试次数及是否应该调用。'
    elif t['review']:
        label, tip = '证据不足','将订单号与业务值逐一对照本轮工具证据。'
    elif '结果状态不符' in errors:
        label, tip = '意图或状态','核对请求动作和异常状态码，特别是查询与写入。'
    else:
        label, tip = '回复内容','检查必要事实与固定回复文案，人工区分措辞差异。'
    t.update(category=label, advice=tip)

def annotate(row):
    for t in row['turns']:
        inspect_turn(t)
    row['passed']=not any(t['errors'] for t in row['turns'])
    return row

def summary(rows, attempts):
    turns=[t for r in rows for t in r['turns']]
    required=[t for t in turns if t['needed']]
    optional=[t for t in turns if not t['needed']]
    ms=sorted(t['ms'] for t in turns)
    def pct(p):
        return round(ms[ceil(p*len(ms))-1],2) if ms else None
    def ratio(items, field):
        good=sum(bool(t[field]) for t in items)
        return dict(correct=good, total=len(items), rate=good/len(items) if items else None)
    groups={}
    for r in rows:
        group=groups.setdefault(r['group'],dict(completed=0,passed=0))
        group['completed']+=1
        group['passed']+=int(r['passed'])
    return dict(cases=ratio(rows,'passed'),turns=len(turns),traces=ratio(turns,'trace_ok'),
                no_tools_executed_match=ratio(optional,"executed_match"),
                required_tools=ratio(required,'trace_ok'),no_tools=ratio(optional,'trace_ok'),
                review_turns=sum(bool(t['review']) for t in turns),p50_ms=pct(.50),p95_ms=pct(.95),
                error_groups=dict(Counter(t['category'] for t in turns if t['errors'])),
                groups=groups,billing=billing(attempts))
