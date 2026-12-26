"""AgentEval Pro: offline first. Run python run.py --help for commands."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
import webbrowser
import hashlib

from agenteval.domain import DATA, ROOT
from agenteval.evaluate import evaluate, load_cases
from agenteval.local import load_model, LocalAgent
from agenteval.llm import ChatAPI, LLMAgent


def options():
    p = argparse.ArgumentParser(description="订单助手的离线回归测试、挑战集与可选大模型评测")
    p.add_argument("--mode", choices=["compare","baseline","candidate","llm"],default="compare")
    p.add_argument("--suite", choices=["core","challenge"],help="单独运行指定用例集并应用质量门禁")
    p.add_argument("--case", help="只运行一个场景，如 M-01 或 H-05")
    p.add_argument("--cases", type=Path, help="外部用例文件，格式同 data/cases.json")
    p.add_argument("--out", type=Path, default=ROOT/"reports",help="报告目录")
    p.add_argument("--repeat",type=int,default=1,help="每个场景的独立重复次数，1–100")
    p.add_argument("--min-pass",type=float,default=0.95,help="场景通过率门槛，默认 0.95")
    p.add_argument("--open",action="store_true",help="运行后在默认浏览器打开本地报告")
    p.add_argument("--chat",action="store_true",help="离线对话，输入 /reset 清空会话，/quit 退出")
    return p


def interactive():
    model = load_model()
    bot = LocalAgent(model)
    print("离线订单助手 · 试试「查 OD1001 订单状态」然后问「那物流呢？」\n/reset 重置  /quit 退出")
    while True:
        try:
            question = input("你 > ").strip()
        except (EOFError,KeyboardInterrupt):
            return 0
        if question == "/quit":
            return 0
        if question == "/reset":
            bot = LocalAgent(model)
            print("会话已清空")
        elif question:
            actual = bot.ask(question)
            print("助手 >",actual.answer)
            print("推理 >",actual.detail)
            for c in actual.calls:
                print(f"工具 > {c.name}({c.order_id}) → {c.status} {c.value}")


def plan(args):
    if not 1 <= args.repeat <= 100 or not 0 <= args.min_pass <= 1:
        raise ValueError("repeat 应在 1–100 之间，min-pass 应在 0–1 之间")
    if args.cases and args.suite:
        raise ValueError("--cases 与 --suite 只能选一个")
    if args.mode == "llm" and not any([args.case,args.cases,args.suite]):
        raise ValueError("模型请求可能计费，请显式选择 --case、--suite 或 --cases。首次建议 --case M-01")
    paths = {"core":DATA/"cases.json","challenge":DATA/"challenge.json"}
    if args.cases:
        paths = {"custom":args.cases}
    if args.suite:
        paths = {args.suite:paths[args.suite]}
    suites = []
    for key, path in paths.items():
        cases = load_cases(path)
        if args.case:
            cases = [c for c in cases if c["id"] == args.case]
        if cases:
            digest = hashlib.sha256(json.dumps(cases, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            suites.append((key,cases,digest))
    if not suites or args.case and len(suites) != 1:
        raise ValueError("未找到唯一的用例，请检查 --case 和 --suite")
    return suites


def show_progress(row, n, total):
    print(f"  {n}/{total} {row['id']} {'PASS' if row['passed'] else 'FAIL'}",flush=True)


def run(args):
    suites = plan(args)
    is_llm = args.mode == "llm"
    if is_llm:
        client = ChatAPI()
        def remote():
            return LLMAgent(client)
        modes = [("llm",remote)]
    else:
        model = load_model()
        versions = ("baseline","candidate") if args.mode=="compare" else (args.mode,)
        modes = [(v,lambda v=v:LocalAgent(model,v)) for v in versions]
    report = {"schema":1, "created":datetime.now().astimezone().isoformat(timespec="seconds"),
              "engine":client.model if is_llm else "TF-IDF · 3-NN","remote":is_llm,"suites":[]}
    for key,cases,digest in suites:
        blocking = len(suites)==1 or key=="core"
        suite = {"key":key, "blocking":blocking, "digest":digest, "runs":[]}
        for version,factory in modes:
            print(f"\n[{key} / {version}]  {'门禁' if blocking else '观察集'}",flush=True)
            result = evaluate(cases,factory,version,args.min_pass,args.repeat,
                              show_progress if is_llm else None)
            s = result["summary"]
            print(f"  场景 {s['passed']}/{s['total']}  ·  工具轨迹 {s['correct_traces']}/{s['turns']}  ·  "
                  f"P95 {s['p95']} ms  ·  {'达标' if s['gate'] else '未达标'}")
            for row in result["rows"]:
                if not row["passed"]:
                    first = next(t for t in row["turns"] if t["errors"])
                    print("  FAIL",row["id"],row["title"],"→",first["errors"][0])
            suite["runs"].append(result)
        report["suites"].append(suite)
    passed = all(s["runs"][-1]["summary"]["gate"] for s in report["suites"] if s["blocking"])
    report["exit_code"] = 0 if passed else 1
    args.out.mkdir(parents=True,exist_ok=True)
    raw = json.dumps(report,ensure_ascii=False,indent=2)
    template = (ROOT/"agenteval"/"report.html").read_text(encoding="utf-8")
    embedded = raw.replace("<",r"\u003c").replace(">",r"\u003e").replace("&",r"\u0026")
    (args.out/"report.json").write_text(raw+"\n", encoding="utf-8")
    html = args.out/"report.html"
    html.write_text(template.replace("__EMBEDDED_RESULTS__",embedded), encoding="utf-8")
    print(f"\n报告已生成 → {html}\n退出码 {report['exit_code']} · "
          "比较模式仅用新版判定；默认双套运行时，挑战集只观察，单独运行时参与门禁。")
    if args.open:
        webbrowser.open(html.resolve().as_uri())
    return report["exit_code"]


def main(argv=None):
    args = options().parse_args(argv)
    try:
        if args.chat:
            if args.mode=="llm":
                raise ValueError("--chat 仅用于本地助手")
            return interactive()
        return run(args)
    except (OSError,TypeError,ValueError) as exc:
        print("运行参数或文件异常：",exc,file=sys.stderr)
        return 2


if __name__=="__main__":
    sys.exit(main())
