"""Deterministic comparisons. The first divergence is a triage hint, not a proven root cause."""
from collections import Counter
from copy import deepcopy
from math import sqrt
import re

from .ads import Sandbox


def diagnosis(expected, actual, changed=False):
    if changed:
        return "Data", "对照写入前后的活动快照，核查金额、对象与无关字段"
    if expected["code"] != actual["code"]:
        if {expected["code"],actual["code"]} & {"need_id","ambiguous","clarify","confirm"}:
            return "Interaction", "检查缺失参数、澄清与确认步骤"
        return "Skill", "核对业务意图、只读约束和动作路由"
    if expected["calls"] != actual["calls"]:
        return "Tool", "检查工具、参数、调用顺序与重试次数"
    return "Data", "复核返回值、引用证据及最终回答"


def record(key, suite, ask, expected, actual, passed, category="", advice=""):
    return dict(id=key, suite=suite, ask=ask, expected=expected, actual=actual,
                passed=passed, category=category, advice=advice)


def order_rows(run, suite):
    for case in run["rows"]:
        turns = case["turns"]
        failure = next((t for t in turns if t["errors"]), None)
        label = ()
        if failure:
            ex, got = failure["expected"], failure["actual"]
            trace = [{k:c[k] for k in ("name","order_id","status")} for c in got["calls"]]
            label = diagnosis(ex,dict(code=got["code"], calls=trace))
        yield record(case["id"],suite,[t["input"] for t in turns],
                     [t["expected"] for t in turns],[t["actual"] for t in turns],
                     case["passed"],*label)


def ad_rows(cases):
    for c in cases:
        service = Sandbox()
        expected = deepcopy(c["expected"])
        wanted = service.state()
        wanted["A"].update(c["change"])
        actual = service.ask(c["ask"],**c["params"])
        observed = service.state()
        changed = observed != wanted
        passed = expected == actual and not changed
        label = () if passed else diagnosis(expected,actual,changed)
        expected["state_A"] = wanted["A"]
        actual["state_A"] = observed["A"]
        if changed:
            actual["changed_campaigns"] = [k for k in wanted if observed[k] != wanted[k]]
        yield record(c["id"],"广告模拟",dict(text=c["ask"],**c["params"]),
                     expected,actual,passed,*label)


def vector(s):
    parts = re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", s.lower())
    return Counter(t for p in parts for t in
                   ([p] if p.isascii() else [p[i:i+2] for i in range(len(p)-1)]))


def rank(query, docs):
    q = vector(query)
    def similarity(doc):
        v = vector(doc)
        denom = sqrt(sum(x*x for x in q.values()) * sum(x*x for x in v.values()))
        return sum(n*v[k] for k,n in q.items())/denom if denom else 0
    scores = [(k,similarity(v)) for k,v in docs.items()]
    return [k for k,score in sorted(scores,key=lambda pair:-pair[1]) if score > 0]


def retrieval_rows(data):
    for i,(query,target) in enumerate(data["queries"],1):
        if target not in data["docs"]:
            raise ValueError("未知参考文档 " + target)
        hits = rank(query, data["docs"])
        position = hits.index(target)+1 if target in hits else 0
        actual = dict(top3=hits[:3],rank=position,rr=1/position if position else 0)
        label = () if position == 1 else ("Data","检查分词、文档覆盖和相似度排序")
        yield record(f"RAG-{i:02}","检索",query,target,actual,position==1,*label)
