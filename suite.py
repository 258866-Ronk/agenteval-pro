"""Complete offline regression entry point for AgentEval Pro 2.0."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
import webbrowser

from agenteval.domain import DATA, ROOT
from agenteval.evaluate import load_cases, evaluate
from agenteval.export import html, excel
from agenteval.local import LocalAgent, load_model
from agenteval.quality import ad_rows, order_rows, retrieval_rows


def build(folder=DATA):
    def read(name):
        return json.loads((folder/name).read_text(encoding='utf-8'))
    model = load_model()
    def orders(cases, version="candidate"):
        return evaluate(cases,lambda: LocalAgent(model,version),version)
    core = sum([load_cases(folder/(name+".json")) for name in ("cases","challenge","probe")],[])
    practice = load_cases(folder/"practice.json")
    rows = list(order_rows(orders(core),"订单"))
    rows += list(order_rows(orders(practice),"退款与异常"))
    rows += list(ad_rows(read('ads.json')))
    rag = list(retrieval_rows(read('retrieval.json')))
    rows += rag
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("用例编号重复")
    stats = {}
    for key in ("订单","退款与异常","广告模拟","检索"):
        subset = [r for r in rows if r["suite"]==key]
        if not subset:
            raise ValueError("缺少用例组 "+key)
        stats[key] = dict(passed=sum(r["passed"] for r in subset),total=len(subset))
    errors = [r for r in order_rows(orders(core,"baseline"),"历史基线") if not r["passed"]]
    return dict(created=datetime.now().astimezone().isoformat(timespec="seconds"),rows=rows,
                stats=stats,gate=all(r["passed"] for r in rows),baseline_errors=errors,
                recall3=sum(1<=r["actual"]["rank"]<=3 for r in rag)/len(rag),
                mrr=sum(r["actual"]["rr"] for r in rag)/len(rag))


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=ROOT/"reports"/"v2")
    parser.add_argument("--open",action="store_true")
    opt=parser.parse_args(argv)
    report=build()
    opt.out.mkdir(parents=True,exist_ok=True)
    page=opt.out/"index.html"
    page.write_text(html(report),encoding="utf-8")
    (opt.out/"results.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    excel(opt.out/"results.xlsx",report["rows"]+report["baseline_errors"])
    for name,stats in report["stats"].items():
        print(name,stats["passed"],"/",stats["total"])
    print(page)
    if opt.open:
        webbrowser.open(page.resolve().as_uri())
    return 0 if report["gate"] else 1


if __name__=="__main__":
    sys.exit(main())
