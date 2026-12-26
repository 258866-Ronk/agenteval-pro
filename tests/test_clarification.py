"""Regression cases for H-05. Keep the original evaluation questions unchanged."""
import unittest
from agenteval.local import LocalAgent, load_model
from agenteval.evaluate import evaluate, load_cases
from agenteval.domain import DATA


class ClarificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = load_model()

    def pending(self):
        agent = LocalAgent(self.model)
        self.assertEqual(agent.ask("想看一下物流进度呀").code, "need_id")
        return agent

    def test_original_h05(self):
        case = next(c for c in load_cases(DATA / "challenge.json") if c["id"] == "H-05")
        report = evaluate([case],lambda: LocalAgent(self.model),"candidate")
        self.assertTrue(report["summary"]["gate"],report["rows"][0]["turns"][-1]["errors"])

    def test_conversational_id(self):
        for text in ("单号是 OD1001", "我的订单号是 od1001 哦！", "OD1001", "嗯，是 OD1001 呀"):
            with self.subTest(question=text):
                r = self.pending().ask(text)
                self.assertEqual([(c.name,c.order_id,c.value) for c in r.calls],
                                 [("get_shipping","OD1001","广州转运中心")])

    def test_new_intent_overrides_previous(self):
        r = self.pending().ask("改查 OD1001 的退款")
        self.assertEqual([c.name for c in r.calls],["get_refund"])

    def test_no_pending_no_query(self):
        r = LocalAgent(self.model).ask("是 OD1001 哦")
        self.assertEqual(r.calls,[])

    def test_invalid_or_ambiguous(self):
        for text,code in [("是 OD12 哦","invalid_id"),("是 OD1001 和 OD1002 哦","ambiguous"),
                          ("帮我取消 OD1001 订单","unsupported")]:
            r = self.pending().ask(text)
            self.assertEqual(r.code,code)
            self.assertFalse(r.calls)

    def test_authorization_still_required(self):
        r = self.pending().ask("单号是 OD1009")
        self.assertEqual(r.code,"denied")
        self.assertEqual(r.calls[0].value,"")
        self.assertNotIn("佛山仓库",r.answer)
