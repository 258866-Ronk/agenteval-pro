"""Regression tests for tool eligibility and precise protocol diagnostics."""

import unittest
from copy import deepcopy
from agenteval.domain import TEXT
from agenteval.llm import LLMAgent
from agenteval.ds_metrics import annotate, summary
from agenteval.evaluate import evaluate
from test_llm import tool, answer

def guarded(*replies):
    seen=[]
    it=iter(replies)
    def send(messages,*,tools):
        seen.append((deepcopy(messages),tools))
        return next(it),{}
    return LLMAgent(send,guarded=True),seen

def denied():
    return tool("get_order","OD1009"),answer("denied",TEXT["denied"])

class GuardedTests(unittest.TestCase):
    def test_only_new_id_restores_access(self):
        a,seen=guarded(tool(),answer(),*denied(),answer("need_id",TEXT["need_id"]),tool(),answer())
        a.ask("查 OD1001")
        self.assertEqual(a.ask("然后 OD1009 呢").code,"denied")
        self.assertEqual(len(a.history),1)
        self.assertEqual(a.ask("再看看物流").code,"need_id")
        self.assertFalse(seen[-1][1])
        self.assertNotIn("OD1009",str(seen[-1]))
        self.assertEqual(seen[-1][0][1:], [{"role":"user","content":"再看看物流"}])
        self.assertEqual(a.ask("查询订单 od1001").code,"ok")
        self.assertTrue(seen[-1][1])

    def test_denied_followup_cannot_dispatch(self):
        a,_=guarded(*denied(),tool("get_shipping","OD1009"))
        a.ask("OD1009 的状态")
        r=a.ask("那物流呢")
        self.assertEqual((r.calls,r.detail),([], "protocol_error/tool_blocked"))

    def test_denied_then_malformed_also_clears_context(self):
        a,_=guarded(tool(),answer(),denied()[0],{"content":"bad"})
        a.ask("OD1001")
        self.assertEqual(a.ask("OD1009").detail,"protocol_error/answer_json")
        self.assertTrue(a.after_denial)
        self.assertEqual(len(a.history),1)

    def test_bad_identifiers_are_not_padded(self):
        for bad in ("OD12","od133","OD100011","OD18AB","OD-55"):
            with self.subTest(bad=bad):
                a,seen=guarded(tool())
                r=a.ask("查询 "+bad+" 的快递")
                self.assertFalse(seen[0][1])
                self.assertEqual((r.calls,r.code),([], "protocol_error"))

    def test_protocol_categories_no_private_output(self):
        for msg,stage in [({"content":"not-json"},"answer_json"),({"content":"{}"},"answer_fields"),
                          (answer("unknown"),"answer_code"),(answer("ok",""),"answer_text"),
                          (tool("unknown"),"tool_name"),(tool(order_id="OD1"),"order_id"),
                          (tool(extra="ignored"),"argument_fields")]:
            a,_=guarded(msg)
            self.assertEqual(a.ask("查 OD1001").detail,"protocol_error/"+stage)

    def test_correct_answer_not_injected(self):
        a,_=guarded(answer("need_id",TEXT["need_id"]))
        self.assertEqual(a.ask("查询 OD12").code,"need_id")

    def test_metric_keeps_original_failure(self):
        cases=[dict(id='X',group='guard',title='invalid',turns=[dict(ask='查 OD12',code='invalid_id')])]
        row=annotate(evaluate(cases,lambda:guarded({"content":"bad"})[0],"mock")['rows'][0])
        s=summary([row],[])
        self.assertEqual(s["no_tools_executed_match"]["correct"],1)
        self.assertEqual(s["no_tools"]["correct"],0)
        self.assertFalse(row['passed'])

    def test_repeated_omission_after_denial(self):
        a,seen=guarded(*denied(),answer("need_id",TEXT["need_id"]),tool())
        a.ask("查 OD1009")
        a.ask("快递？")
        self.assertEqual(a.ask("那退款呢").calls,[])
        self.assertFalse(seen[-1][1])

    def test_paired_comparison(self):
        from agenteval.ds_compare import suite_id,compare
        cases=[dict(id=x) for x in 'ABCD']
        before=dict(model='demo',suite_id=suite_id(cases),passed=dict(A=False,B=True,C=False,D=True))
        after=dict(model='demo',rows=[dict(id=k,passed=k in 'AD') for k in 'ABCD'])
        diff=compare(before,after,cases)
        self.assertEqual((diff['fixed'],diff['regressed'],diff['both_failed']),(['A'],['B'],['C']))
        with self.assertRaises(ValueError):
            compare(before,after,cases[::-1])
