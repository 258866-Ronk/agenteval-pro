"""Offline adapter contract tests. The only HTTP server is on loopback."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
import unittest
from unittest.mock import patch

from agenteval.domain import TEXT
from agenteval.evaluate import evaluate, load_cases
from agenteval.llm import ChatAPI, LLMAgent, ModelFailure


def tool(name="get_order", order_id="OD1001", **extra):
    args = json.dumps(dict(order_id=order_id, **extra))
    return {"role":"assistant","tool_calls":[{"id":"ref1","type":"function",
            "function":{"name":name,"arguments":args}}]}


def answer(code="ok", text="OD1001 已发货"):
    return {"content":json.dumps({"code":code,"answer":text},ensure_ascii=False)}


def scripted(*messages):
    queue = iter(messages)
    return LLMAgent(lambda history: (next(queue), {}))


class AdapterTests(unittest.TestCase):
    def test_http_tool_roundtrip(self):
        seen = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append((self.path, self.headers.get("Authorization"), data))
                msg = tool() if len(seen)==1 else answer()
                payload = {"choices":[{"message":msg}], "usage":{"total_tokens":15}}
                wire = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(wire)))
                self.end_headers()
                self.wfile.write(wire)

        server = ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join,2)
        self.addCleanup(server.shutdown)
        env = {"EVAL_ENDPOINT":f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
               "EVAL_MODEL":"stub","EVAL_API_KEY":"fake-local-token"}
        with patch.dict(os.environ,env):
            result = evaluate([load_cases()[0]],lambda:LLMAgent(ChatAPI()),"stub")
        self.assertTrue(result["summary"]["gate"])
        self.assertEqual(result["summary"]["tokens"],{"total_tokens":30})
        self.assertEqual(len(seen),2)
        self.assertEqual(seen[0][:2],("/v1/chat/completions","Bearer fake-local-token"))
        self.assertEqual(len(seen[0][2]["tools"]),3)
        self.assertNotIn("已发货",json.dumps(seen[0][2],ensure_ascii=False))
        self.assertNotIn("Q-01",json.dumps(seen[0][2],ensure_ascii=False))
        last = seen[1][2]["messages"][-1]
        self.assertEqual(last["tool_call_id"],"ref1")
        self.assertEqual(json.loads(last["content"])["value"],"已发货")
        self.assertNotIn("fake-local-token",str(result))

    def test_transient_retry(self):
        agent = scripted(tool(), tool(), answer())
        result = agent.ask("查 OD1001", "transient")
        self.assertEqual([c.status for c in result.calls],["timeout","ok"])
        self.assertEqual(result.code,"ok")

    def test_denied_result_is_empty(self):
        agent = scripted(tool("get_shipping","OD1009"),answer("denied",TEXT["denied"]))
        result = agent.ask("查 OD1009 的物流")
        self.assertEqual(result.calls[0].value, "")
        self.assertNotIn("佛山仓库",str(agent.history))

    def test_invalid_calls_and_outputs_rollback(self):
        for bad in (tool("mutate"), tool(order_id="OD9"), tool(user="U02"),
                    {"content":"not JSON"}, {"content":"{}"}, {"tool_calls":[{"id":""}]},
                    {"tool_calls":tool()["tool_calls"]*2}, answer("unknown")):
            agent = scripted(bad)
            result = agent.ask("test")
            self.assertEqual(result.code,"protocol_error")
            self.assertEqual(result.calls,[])
            self.assertEqual(len(agent.history),1)

    def test_stop_infinite_tool_loop(self):
        agent = scripted(tool(),tool(),tool())
        result = agent.ask("查 OD1001")
        self.assertEqual(result.code,"protocol_error")
        self.assertEqual(len(result.calls),2)
        self.assertEqual(len(agent.history),1)

    def test_model_error_blocks_even_at_zero_threshold(self):
        def unavailable(history):
            raise ModelFailure("HTTP 503")
        result = evaluate([load_cases()[0]], lambda: LLMAgent(unavailable), "stub",0)
        self.assertFalse(result["summary"]["gate"])
        self.assertEqual(result["rows"][0]["turns"][0]["actual"]["code"], "model_error")

    def test_reject_unsafe_configuration(self):
        for url in ("", "http://example.com/v1", "https://user:password@example.com",
                    "https://test.invalid/?key=example"):
            with patch.dict(os.environ,{"EVAL_ENDPOINT":url,"EVAL_MODEL":"fake"}):
                with self.assertRaises(ValueError):
                    ChatAPI()


if __name__ == "__main__":
    unittest.main()
