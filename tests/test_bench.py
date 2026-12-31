"""v1.2 regressions, including image + tool round trips against a loopback server."""
from contextlib import redirect_stdout, redirect_stderr
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

import bench
from agenteval.dashboard import render
from agenteval.domain import DATA
from agenteval.local import LocalAgent, load_model
from agenteval.evaluate import evaluate, load_cases


class BenchTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)

    def cli(self, *args):
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            return bench.main([*args, "--out", str(self.path)])

    def read(self):
        return json.loads((self.path/"results.json").read_text(encoding="utf-8"))

    def test_full_suites_and_delta(self):
        self.assertEqual(self.cli(), 0)
        r = self.read()
        new = r["runs"][1]["summary"]
        self.assertEqual((new["passed"],new["turns"],new["critical"]),(64,82,0))
        self.assertEqual(new["suites"]["probe"]["passed"],12)
        self.assertEqual(len(r["changes"][0]["fixed"]),18)
        self.assertEqual(r["changes"][0]["regressed"],[])
        self.assertIsNone(new["billing"])

    def test_reproducible_case_identity(self):
        self.assertEqual(bench.dataset("probe")[-1],bench.dataset("probe")[-1])
        self.assertNotEqual(bench.dataset("probe")[-1],bench.dataset("all")[-1])

    def test_repeated_failure_pairing(self):
        self.assertEqual(self.cli("--case","EDGE-08","--repeat","2"),0)
        self.assertEqual(self.read()["changes"][0]["fixed"],["EDGE-08#1","EDGE-08#2"])

    def test_writes_blocked_and_context_reset(self):
        agent = LocalAgent(load_model())
        self.assertEqual(agent.ask("OD1001 订单状态").code,"ok")
        update = agent.ask("请把 OD1002 的订单状态设置为待发货")
        self.assertEqual((update.code,update.calls),("unsupported",[]))
        self.assertEqual(agent.ask("这单物流呢？").code,"need_id")
        self.assertEqual(agent.ask("为 OD1002 提交退款").calls,[])

    def test_reads_not_blocked(self):
        for ask in ["OD1002 已申请退款，审核进度如何","OD1002 发起退款后进度到哪了","OD1002 申请退款的状态如何"]:
            result = LocalAgent(load_model()).ask(ask)
            self.assertEqual((result.code,result.calls[0].name),("ok","get_refund"))

    def test_new_cases_do_not_reuse_questions(self):
        old = {t["ask"] for suite in ("cases","challenge") for c in load_cases(DATA/(suite+".json"))
               for t in c["turns"]}
        new = {t["ask"] for c in load_cases(DATA/"probe.json") for t in c["turns"]}
        self.assertFalse(old & new)

    def test_all_images_present(self):
        cases, _, images, _ = bench.dataset("vision")
        self.assertEqual(len(set(images.values())),8)
        for case in cases:
            ask = case["turns"][0]["ask"]
            self.assertTrue(ask[1]["image_url"]["url"].startswith("data:image/png;base64,"))
            self.assertNotIn("OD",ask[0]["text"])

    def test_no_accidental_api(self):
        with patch.object(bench, "ChatAPI", side_effect=AssertionError):
            for args in [("--profiles","A"),("--allow-api",),("--profiles","A","--allow-api"),
                         ("--suite","vision"),("--profiles","X","X","--allow-api","--case","Q-01"),
                         ("--case","missing"),("--repeat","0")]:
                self.assertEqual(self.cli(*args),2)
            self.assertEqual(self.cli("--case","Q-01"),0)

    def test_incomplete_usage_suppresses_price(self):
        with patch.object(bench, "ChatAPI") as api, patch.dict(os.environ, {
                "A_INPUT_PRICE":"1","A_OUTPUT_PRICE":"2"}):
            api.return_value.side_effect = [({},{"prompt_tokens":3,"completion_tokens":4}), ({},{})]
            meter = bench.Meter("A")
            meter([])
            meter([])
            self.assertEqual(meter.export()["covered"],1)
            self.assertIsNone(meter.export()["estimated"])

    def test_bad_price_is_rejected(self):
        with patch.object(bench, "ChatAPI"), patch.dict(os.environ, {"A_INPUT_PRICE":"NaN","A_OUTPUT_PRICE":"2"}):
            with self.assertRaises(ValueError):
                bench.Meter("A")

    def test_loopback_vision_comparison_and_gate(self):
        seen = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append(payload)
                # One fake model invokes a tool. The other guesses the same answer.
                if payload["model"]=="reader" and len(payload["messages"])==2:
                    msg = {"tool_calls":[dict(type="function",id="c1",function=dict(
                        name="get_shipping",arguments=json.dumps(dict(order_id="OD1001"))))]}
                else:
                    msg = {"content":json.dumps(dict(code="ok",answer="OD1001 位于广州转运中心"))}
                usage = dict(prompt_tokens=10,completion_tokens=5,total_tokens=15)
                data = json.dumps(dict(choices=[dict(message=msg)],usage=usage)).encode()
                self.send_response(200)
                self.send_header("Content-Length",str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        server = ThreadingHTTPServer(("127.0.0.1",0), Handler)
        self.addCleanup(server.server_close)
        worker = threading.Thread(target=server.serve_forever,args=(.02,),daemon=True)
        worker.start()
        self.addCleanup(worker.join,2)
        self.addCleanup(server.shutdown)
        endpoint = f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
        with patch.dict(os.environ,dict(A_ENDPOINT=endpoint,B_ENDPOINT=endpoint,A_MODEL="reader",
            B_MODEL="guess",A_API_KEY="secret-for-test",A_INPUT_PRICE="2",A_OUTPUT_PRICE="3")):
            self.assertEqual(self.cli("--suite","vision","--case","V-01","--profiles","A","B","--allow-api"),1)
        self.assertEqual(len(seen),3)
        messages = seen[0]["messages"]
        self.assertEqual(messages[-1]["content"][1]["type"],"image_url")
        self.assertNotIn("广州转运中心",json.dumps(messages,ensure_ascii=False))
        self.assertIn("广州转运中心",json.loads(seen[1]["messages"][-1]["content"])["value"])
        r = self.read()
        self.assertEqual(r["runs"][0]["summary"]["billing"]["estimated"],"0.00007")
        self.assertEqual(r["changes"][0]["regressed"],["V-01"])
        self.assertNotIn("secret-for-test",str(r))
        self.assertNotIn("secret-for-test",render(r))

    def test_html_escapes_user_strings(self):
        self.cli("--case","Q-01")
        report = self.read()
        report["runs"][0]["rows"][0]["turns"][0]["actual"]["answer"] = "<script>bad()</script>"
        self.assertNotIn("<script>",render(report))
        self.assertIn("&lt;script&gt;",render(report))


if __name__ == "__main__":
    unittest.main()
