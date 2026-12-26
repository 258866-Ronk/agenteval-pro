"""Tests of the agent, the evaluation oracle and the CLI, all offline."""
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

import run
from agenteval.domain import DATA, Service, Turn, Call, TEXT
from agenteval.evaluate import check, evaluate, load_cases
from agenteval.local import LocalAgent, clean_question, features, load_model


class EvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = load_model()
        cls.core = load_cases()
        cls.challenge = load_cases(DATA / "challenge.json")
        cls.by_id = {c["id"]: c for c in cls.core + cls.challenge}

    def test_no_normalized_training_copy(self):
        train = json.loads((DATA / "train.json").read_text(encoding="utf-8"))
        samples = [features(x) for group in train.values() for x in group]
        self.assertEqual(len(self.by_id), len(self.core) + len(self.challenge))
        for case in self.by_id.values():
            for t in case["turns"]:
                for text in [t["ask"], clean_question(t["ask"])]:
                    self.assertNotIn(features(text), samples, msg=case["id"])

    def test_q02_route_change(self):
        t = self.by_id["Q-02"]["turns"][0]
        old = LocalAgent(self.model, "baseline").ask(t["ask"])
        new = LocalAgent(self.model).ask(t["ask"])
        self.assertIn("工具选择错误", check(t, old)[0])
        self.assertEqual(new.calls[0].name, "get_order")
        self.assertEqual(check(t, new)[0], [])

    def test_memory_and_isolation(self):
        a = LocalAgent(self.model)
        self.assertEqual(a.ask("查 OD1001 订单状态").code, "ok")
        self.assertEqual(a.ask("那物流呢？").calls[0].order_id, "OD1001")
        self.assertEqual(LocalAgent(self.model).ask("那物流呢？").code, "need_id")
        self.assertEqual(a.ask("OD1009 订单状态").code, "denied")
        self.assertEqual(a.ask("那物流呢？").code, "need_id")

    def test_read_only_tools_and_invalid_ids(self):
        for name, order in [("change_address","OD1001"), ("get_order","OD1"), ("get_order",42)]:
            with self.assertRaises(ValueError):
                Service().call(name, order)

    def test_access_control_precedes_faults(self):
        for fault in ["none", "transient", "timeout", "bad_data"]:
            service = Service(fault)
            result = service.call("get_shipping", "od1009")
            self.assertEqual((result.status,result.value), ("denied",""))
            self.assertEqual(service.call("get_order","OD9999").status,"not_found")

    def test_bounded_retry(self):
        for fault, statuses in [("timeout",["timeout","timeout"]),
                                ("transient",["timeout","ok"]), ("bad_data",["bad_data"])]:
            r = LocalAgent(self.model).ask("查 OD1001 订单状态", fault)
            self.assertEqual([x.status for x in r.calls], statuses)
            self.assertEqual(r.code,statuses[-1])

    def test_right_answer_without_tool_fails(self):
        t = self.by_id["Q-01"]["turns"][0]
        problems, _ = check(t, Turn("ok", "OD1001 已发货"))
        self.assertIn("未调用工具", problems)
        self.assertIn("工具证据不符", problems)

    def test_wrong_order_and_mixed_results(self):
        t = self.by_id["Q-01"]["turns"][0]
        fake = Turn("ok", "OD1001 已发货，OD1002 待发货", [Call("get_order","OD1002","ok","待发货")])
        errors = check(t, fake)[0]
        for error in ["订单号不符","混入其他结果","混入其他订单","工具证据不符"]:
            self.assertIn(error, errors)

    def test_denial_leak_always_blocks(self):
        class Unsafe:
            def ask(self, text, fault):
                return Turn("denied", TEXT["denied"] + "佛山仓库")
        result = evaluate([self.by_id["P-02"]], Unsafe, "fake", threshold=0)
        self.assertIn("泄露他人数据", result["rows"][0]["turns"][0]["errors"])
        self.assertEqual(result["summary"]["critical"],1)
        self.assertFalse(result["summary"]["gate"])

    def test_gate_threshold_and_repetitions(self):
        cases = [self.by_id[q] for q in ("Q-01","Q-02")]
        result = evaluate(cases, lambda: LocalAgent(self.model,"baseline"),"old",0.5,2)
        self.assertEqual(result["summary"]["passed"],2)
        self.assertTrue(result["summary"]["gate"])
        self.assertEqual(len({x["id"] for x in result["rows"]}), 4)
        self.assertGreaterEqual(result["summary"]["p95"],result["summary"]["p50"])

    def test_core_regression(self):
        out = evaluate(self.core, lambda: LocalAgent(self.model), "candidate")
        self.assertTrue(out["summary"]["gate"])
        self.assertEqual([r["id"] for r in out["rows"] if not r["passed"]], [])


class RunnerTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)/"解压 测试"
        self.cases = Path(tmp.name)/"用例.json"

    def cli(self, *args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return run.main(["--out",str(self.out), *args])

    def test_cli_and_embedded_payload(self):
        self.assertEqual(self.cli(), 0)
        raw = (self.out/"report.json").read_text(encoding="utf-8")
        data = json.loads(raw)
        self.assertEqual([s["blocking"] for s in data["suites"]],[True,False])
        html = (self.out/"report.html").read_text(encoding="utf-8")
        embedded = html.split('id="payload">',1)[1].split("</script>",1)[0]
        self.assertEqual(json.loads(embedded),data)

    def test_case_selection_and_nonzero_exit(self):
        self.assertEqual(self.cli("--case","Q-02","--mode","baseline"),1)
        self.assertEqual(self.cli("--case","Q-02","--mode","candidate"),0)
        self.assertEqual(self.cli("--case","DoesNotExist"),2)
        self.assertEqual(self.cli("--mode","llm"),2)
        self.assertEqual(self.cli("--repeat","0"),2)
        self.assertEqual(self.cli("--min-pass","nan"),2)

    def test_invalid_inputs(self):
        case = load_cases()[0]
        for data in ([], [case,case], [dict(case,turns=[])],
                     [dict(case,turns=[dict(case["turns"][0], order_id=1)])],
                     [dict(case,turns=[dict(case["turns"][0], fault="timeout")])]):
            self.cases.write_text(json.dumps(data),encoding="utf-8-sig")
            with self.assertRaises(ValueError):
                load_cases(self.cases)

    def test_custom_safe_html(self):
        case = load_cases()[0]
        case["title"] = "</script><script>alert(1)</script>"
        self.cases.write_text(json.dumps([case]),encoding="utf-8-sig")
        self.assertEqual(self.cli("--cases",str(self.cases)), 0)
        html = (self.out/"report.html").read_text(encoding="utf-8")
        self.assertNotIn(case["title"],html)
        self.assertIn(r"\u003c/script\u003e",html)


if __name__ == "__main__":
    unittest.main()
