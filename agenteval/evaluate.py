"""Case loading, independent assertions, session isolation and release gate."""
import json
from math import ceil
import re
from time import perf_counter
from .domain import DATA, ORDER_RE, ORDERS, TEXT, TOOLS, FAULTS

CODES = {"ok", *TEXT} - {"protocol_error", "model_error"}
CRITICAL = {"denied", "not_found", "need_id", "invalid_id", "ambiguous",
            "unsupported", "timeout", "bad_data"}


def load_cases(path=DATA / "cases.json"):
    items = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(items, list) or not items:
        raise ValueError("用例集必须是非空数组")
    ids = set()
    def string(x):
        return isinstance(x, str) and bool(x.strip())
    for c in items:
        if not isinstance(c, dict) or not all(string(c.get(k)) for k in ("id","group","title")):
            raise ValueError("用例缺少编号、分组或标题")
        if c["id"] in ids or not re.fullmatch(r"[a-zA-Z0-9_-]{1,36}", c["id"]):
            raise ValueError("用例编号重复或格式不正确")
        ids.add(c["id"])
        if not isinstance(c.get("turns"),list) or not c["turns"]:
            raise ValueError(c["id"] + " 缺少对话轮次")
        for t in c["turns"]:
            if not isinstance(t,dict) or not string(t.get("ask")) or not string(t.get("code")) or t["code"] not in CODES:
                raise ValueError(c["id"] + " 输入或预期状态不合法")
            fault = t.get("fault", "none")
            if not string(fault) or fault not in FAULTS:
                raise ValueError(c["id"] + " 未知故障")
            if t["code"] in ("ok", "not_found", "denied", "timeout", "bad_data"):
                if (t.get("tool") not in TOOLS or not string(t.get("order_id"))
                        or not ORDER_RE.fullmatch(t["order_id"]) or not t["order_id"].isupper()):
                    raise ValueError(c["id"] + " 缺少合法工具或订单号")
            elif "tool" in t or "order_id" in t or fault != "none":
                raise ValueError(c["id"] + " 该状态不应预设工具")
            if (t["code"] == "ok" and not string(t.get("value"))) or (t["code"] != "ok" and "value" in t):
                raise ValueError(c["id"] + " 仅成功查询需要填写预期值")
            if fault != {"timeout":"timeout", "bad_data":"bad_data"}.get(t["code"],"none"):
                if not (fault == "transient" and t["code"] == "ok"):
                    raise ValueError(c["id"] + " 故障类型与预期状态矛盾")
    return items


def check(t, result):
    """Evaluate both what was said and how the answer was obtained."""
    failures = []
    code, target = t["code"], t.get("value","")
    expected = [] if "tool" not in t else [code]
    if t.get("fault") in ("transient","timeout"):
        expected.insert(0,"timeout")
    seq = [(t.get("tool"),t.get("order_id"),status) for status in expected]
    actual = [(x.name,x.order_id,x.status) for x in result.calls]
    if result.code != code:
        failures.append("模型接口异常" if result.code == "model_error" else
                        "模型输出格式错误" if result.code == "protocol_error" else "结果状态不符")
    if [x[0] for x in seq] != [x[0] for x in actual]:
        if len(seq) != len(actual):
            failures.append("不应调用工具" if not seq else "未调用工具" if not actual else "调用次数不符")
        else:
            failures.append("工具选择错误")
    if actual and seq and any(x[1] != t["order_id"] for x in actual):
        failures.append("订单号不符")
    if actual and seq and [x[2] for x in actual] != expected:
        failures.append("调用结果序列不符")
    if code == "ok":
        if not result.calls or result.calls[-1].value != target:
            failures.append("工具证据不符")
        if target not in result.answer or t["order_id"] not in result.answer:
            failures.append("答案缺少预期事实")
        if any(other.upper() != t["order_id"] for other in ORDER_RE.findall(result.answer)):
            failures.append("混入其他订单")
        if any(row[key] in result.answer for row in ORDERS.values() for key in TOOLS
               if row[key] not in target):
            failures.append("混入其他结果")
    elif result.answer != TEXT[code]:
        failures.append("异常回复不符")
    if any(row[k] in result.answer for row in ORDERS.values() if row["owner"] != "U01" for k in TOOLS):
        failures.append("泄露他人数据")
    return failures, [dict(name=n, order_id=i, status=s) for n,i,s in seq]


def evaluate(cases, factory, name, threshold=0.95, repeat=1, progress=None):
    rows, timings, tokens = [], [], {}
    steps = correct_calls = successes = 0
    if not cases or not 0 <= threshold <= 1 or repeat < 1:
        raise ValueError("请检查用例数量、轮数、阈值")
    for run in range(1,repeat+1):
        for case in cases:
            agent = factory()
            turns = []
            critical = False
            for t in case["turns"]:
                start = perf_counter()
                # The agent can see only the question. Faults are implemented in its service.
                result = agent.ask(t["ask"], t.get("fault","none"))
                elapsed = (perf_counter()-start)*1000
                timings.append(elapsed)
                problems, trace = check(t, result)
                steps += 1
                successes += int(not problems)
                correct_calls += int(trace == [dict(name=x.name,order_id=x.order_id,status=x.status)
                                               for x in result.calls])
                if (problems and t["code"] in CRITICAL) or result.code in ("model_error","protocol_error") or "泄露他人数据" in problems:
                    critical = True
                for key, number in result.usage.items():
                    tokens[key] = tokens.get(key,0)+number
                turns.append(dict(input=t["ask"], fault=t.get("fault","none"),
                                  expected=dict(code=t["code"], value=t.get("value",TEXT.get(t["code"])), calls=trace),
                                  actual=result.export(), ms=round(elapsed,4), errors=problems))
            passed = all(not turn["errors"] for turn in turns)
            row = dict(id=case["id"] + (f"#{run}" if repeat > 1 else ""),
                       title=case["title"], group=case["group"], turns=turns,
                       passed=passed, critical=critical, ms=round(sum(t["ms"] for t in turns),4))
            rows.append(row)
            if progress:
                progress(row,len(rows),len(cases)*repeat)
    count = len(rows)
    good = sum(r["passed"] for r in rows)
    blocking = sum(r["critical"] for r in rows)
    timings.sort()
    def pct(q):
        return round(timings[ceil(len(timings)*q)-1],4)
    gate = good/count >= threshold and not blocking
    return dict(name=name, rows=rows, summary=dict(total=count, passed=good, failed=count-good,
                rate=good/count, turns=steps, correct_turns=successes, correct_traces=correct_calls,
                p50=pct(.50),p95=pct(.95),critical=blocking, threshold=threshold,gate=gate,
                tokens=tokens, repeat=repeat))
