"""Side-by-side evaluation. The default path never constructs an API client."""
import argparse
import base64
from collections import Counter
from datetime import datetime
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import webbrowser

from agenteval.domain import DATA, ROOT
from agenteval.evaluate import evaluate, load_cases
from agenteval.local import LocalAgent, load_model
from agenteval.llm import ChatAPI, LLMAgent
from agenteval.dashboard import render

FILES = {"core":"cases", "challenge":"challenge", "probe":"probe", "vision":"vision"}


def dataset(suite, case_id=None):
    keys = ("core", "challenge", "probe") if suite == "all" else (suite,)
    cases, images, subsets = [], {}, {}
    for key in keys:
        for case in load_cases(DATA / (FILES[key] + ".json")):
            cid = case["id"]
            if case_id and cid != case_id:
                continue
            if cid in subsets:
                raise ValueError("场景 ID 重复")
            subsets[cid] = key
            cases.append(case)
            if key == "vision":
                if not re.fullmatch(r"V-[0-9]{2}", cid) or len(case["turns"]) != 1:
                    raise ValueError("图像集必须为单轮 V-xx")
                raw = (DATA/"cards"/(cid+".png")).read_bytes()
                if not raw.startswith(b"\x89PNG\r\n\x1a\n") or len(raw) > 1_000_000:
                    raise ValueError("请检查测试图片")
                images[cid] = "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
    if not cases:
        raise ValueError("未找到对应场景")
    serialized = json.dumps([cases, images], sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(serialized.encode()).hexdigest()
    # The model gets pixels and a question only. Keep original prompts for saved results.
    for case in cases:
        if case["id"] in images:
            t = case["turns"][0]
            t["ask"] = [{"type":"text", "text":t["ask"]},
                        {"type":"image_url", "image_url":{"url":images[case["id"]]}}]
    return cases, subsets, images, digest


class Meter:
    """Count all HTTP attempts, including failures, independently of agent rollbacks."""
    def __init__(self, prefix):
        self.api = ChatAPI(prefix)
        self.requests = self.covered = self.input = self.output = 0
        self.prices = None
        prices = [os.getenv(prefix + suffix, "").strip() for suffix in ("_INPUT_PRICE", "_OUTPUT_PRICE")]
        if any(prices):
            try:
                self.prices = tuple(Decimal(x) for x in prices)
                if not all(x.is_finite() and 0 <= x <= 1_000_000 for x in self.prices):
                    raise ValueError
            except (ValueError, InvalidOperation):
                raise ValueError(prefix + " 请同时设置有效的每百万输入、输出 token 单价") from None

    def __call__(self, messages):
        self.requests += 1
        msg, u = self.api(messages)
        if isinstance(u, dict) and all(type(u.get(k)) is int and u[k] >= 0
                                        for k in ("prompt_tokens","completion_tokens")):
            self.covered += 1
            self.input += u["prompt_tokens"]
            self.output += u["completion_tokens"]
        return msg, u

    def export(self):
        estimated = None
        if self.prices and self.requests and self.covered == self.requests:
            a, b = self.prices
            estimated = format((a*self.input + b*self.output)/1_000_000, 'f')
        return dict(requests=self.requests, covered=self.covered, input=self.input,
                    output=self.output, estimated=estimated,
                    prices=list(map(str,self.prices)) if self.prices else None)


def compare(cases, subsets, engines, repeat, threshold):
    runs = []
    for label, factory, meter in engines:
        result = evaluate(cases, factory, label, threshold, repeat)
        errors, by_suite = Counter(), {}
        for row in result["rows"]:
            cid = row["id"].split("#")[0]
            key = subsets[cid]
            bucket = by_suite.setdefault(key, dict(passed=0,total=0,critical=0))
            bucket["total"] += 1
            bucket["passed"] += int(row["passed"])
            bucket["critical"] += int(row["critical"])
            for turn in row["turns"]:
                errors.update(turn["errors"])
                if key == "vision":
                    turn["input"] = turn["input"][0]["text"]
        for b in by_suite.values():
            b["gate"] = b["passed"]/b["total"] >= threshold and not b["critical"]
        s = result["summary"]
        s.update(suites=by_suite, gate=all(b["gate"] for b in by_suite.values()),
                 reasons=dict(errors.most_common()), billing=meter.export() if meter else None)
        runs.append(result)
    return runs


def deltas(runs):
    first = runs[0]["rows"]
    out = []
    for run in runs[1:]:
        changes = {"engine":run["name"], "fixed":[], "regressed":[], "both_failed":[]}
        for a,b in zip(first, run["rows"]):
            if a["passed"] != b["passed"]:
                changes["fixed" if b["passed"] else "regressed"].append(a["id"])
            elif not a["passed"]:
                changes["both_failed"].append(a["id"])
        out.append(changes)
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description="相同用例跨策略或跨模型评测。默认仅离线执行。")
    p.add_argument("--suite", choices=["all", *FILES], default="all")
    p.add_argument("--case", help="如 EDGE-07 或 V-01")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--min-pass", type=float, default=.95)
    p.add_argument("--out", type=Path, default=ROOT/"reports"/"bench")
    p.add_argument("--profiles", nargs="+", help="显式选择一个或多个模型环境变量前缀")
    p.add_argument("--allow-api", action="store_true", help="允许发送合成数据，可能计费")
    p.add_argument("--open", action="store_true")
    args = p.parse_args(argv)
    try:
        if not 1 <= args.repeat <= 100 or not 0 <= args.min_pass <= 1:
            raise ValueError("repeat 取 1–100，min-pass 取 0–1")
        if bool(args.profiles) != args.allow_api:
            raise ValueError("API 模式须同时指定 --profiles 和 --allow-api")
        cases, subsets, images, digest = dataset(args.suite, args.case)
        if args.profiles:
            if args.suite == "all" and not args.case:
                raise ValueError("请明确选择 --suite core/challenge/probe/vision 或 --case，避免意外计费")
            if len(set(args.profiles)) != len(args.profiles) or not all(
                    re.fullmatch(r"[A-Z][A-Z0-9_]{0,31}",x) for x in args.profiles):
                raise ValueError("模型前缀需唯一，使用大写字母、数字或下划线")
            engines = []
            for prefix in args.profiles:
                meter = Meter(prefix)
                engines.append((prefix+" · "+meter.api.model,lambda m=meter: LLMAgent(m),meter))
        else:
            if images:
                raise ValueError("离线文本分类器无法识图。请使用支持图像及工具调用的模型。")
            model = load_model()
            engines = [(v, lambda v=v:LocalAgent(model,v), None) for v in ("baseline","candidate")]
        print("场景数", len(cases), "· 重复", args.repeat, "· 策略/模型", len(engines), flush=True)
        runs = compare(cases, subsets, engines, args.repeat, args.min_pass)
        # In model comparisons each supplied profile is a candidate. In offline mode
        # the historical baseline is informational, just as in run.py.
        blocking = runs if args.profiles else runs[-1:]
        status = int(not all(r["summary"]["gate"] for r in blocking))
        report = dict(schema=2,created=datetime.now().astimezone().isoformat(timespec="seconds"),
                      suite=args.suite, digest=digest, remote=bool(args.profiles), images=images,
                      runs=runs, changes=deltas(runs), exit_code=status)
        args.out.mkdir(exist_ok=True, parents=True)
        html = args.out / "index.html"
        (args.out/"results.json").write_text(json.dumps(report, ensure_ascii=False,indent=2)+"\n", encoding="utf-8")
        html.write_text(render(report), encoding="utf-8")
        for r in runs:
            s = r["summary"]
            print(r["name"], f'{s["passed"]}/{s["total"]}', "P95", s["p95"], "ms", "关键失败", s["critical"])
        print(html)
        if args.open:
            webbrowser.open(html.resolve().as_uri())
        return status
    except (ValueError, OSError, TypeError) as exc:
        print("评测配置或文件错误", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
