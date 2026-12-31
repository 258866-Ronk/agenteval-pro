import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import assist
import suite
from agenteval.ads import Sandbox
from agenteval.local import LocalAgent, load_model
from agenteval.quality import diagnosis, rank
from agenteval.llm import ChatAPI


class Regression(TestCase):
    def test_future_notification(self):
        model=load_model()
        for suffix in ["办完后通知我","办完以后通知我","办完了给我发短信","审核后告诉我","成功了就通知我"]:
            with self.subTest(suffix=suffix):
                bot=LocalAgent(model)
                bot.ask("查一下 OD1002 的退款进度")
                r=bot.ask("请帮我为 OD1002 申请退款，"+suffix)
                self.assertEqual((r.code,r.calls),("unsupported",[]))
                self.assertEqual(bot.ask("物流进度呢").code,"need_id")

    def test_history_questions(self):
        for q in ["OD1002 申请退款办完了吗？","请帮我查一下 OD1002 申请退款的进度",
                  "我已为 OD1002 申请退款，现在进度如何？"]:
            r=LocalAgent(load_model()).ask(q)
            self.assertEqual((r.code,r.calls[0].name),("ok","get_refund"))

    def test_mixed_query_write(self):
        self.assertEqual(LocalAgent(load_model()).ask("查下进度，然后为 OD1002 申请退款").code,"unsupported")

    def test_deduplicate(self):
        s=Sandbox()
        query="Increase campaign A budget by 250%"
        a=s.ask(query,confirmed=True)
        self.assertEqual(a['value'],350)
        self.assertEqual(s.ask(query,confirmed=True)['code'],'duplicate')
        self.assertEqual(s.ask("Pause campaign A",confirmed=True)['code'],'conflict')
        self.assertEqual(s.campaigns["A"].budget,350)
        self.assertTrue(s.campaigns["A"].active)

    def test_confirm_and_read_back(self):
        s=Sandbox()
        self.assertEqual(s.ask("暂停活动 A")['code'],"confirm")
        s.ask("暂停活动 A",confirmed=True)
        self.assertFalse(s.ask("查看活动 A")["value"]["active"])
        s.ask("恢复活动 A",confirmed=True,request_id="new")
        self.assertTrue(s.campaigns["A"].active)

    def test_rank_empty(self):
        self.assertEqual(rank("zzz",{"bid":"出价"}),[])

    def test_diagnosis(self):
        good=dict(code="ok",calls=["a"])
        for code,calls,category in [("clarify",[],"Interaction"),("denied",[],"Skill"),
                                    ("ok",[],"Tool"),("ok",["a"],"Data")]:
            self.assertEqual(diagnosis(good,dict(code=code,calls=calls))[0],category)

    def test_end_to_end(self):
        with TemporaryDirectory() as d:
            self.assertEqual(suite.main(["--out",d]),0)
            report=json.loads((Path(d)/"results.json").read_text(encoding="utf-8"))
            self.assertEqual(len(report["rows"]),118)
            self.assertEqual([v["passed"] for v in report["stats"].values()],[64,12,32,10])
            self.assertTrue(report["baseline_errors"])
            with ZipFile(Path(d)/"results.xlsx") as z:
                for file in z.namelist():
                    ET.fromstring(z.read(file))
                root=ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
                self.assertEqual(len(root.findall(".//{*}row")),119+len(report["baseline_errors"]))
            self.assertIn('PR-02',(Path(d)/"index.html").read_text(encoding="utf-8"))

    def test_ai_advisory_only(self):
        api=Mock(return_value=({"content":'{"pass":true,"reason":"示例"}'},{}))
        r=assist.review("judge","Q-02",api,True)
        self.assertFalse(r['rule_pass'])
        self.assertTrue(r["model"]["pass"])
        api.assert_called_once()
        self.assertFalse(api.call_args.kwargs['tools'])

    def test_generate(self):
        api=Mock(return_value=({"content":'{"ask":"请为 OD1002 申请退款"}'},{}))
        self.assertEqual(assist.review("generate","PR-02",api)[0]["id"],"DRAFT-PR-02")
        api.return_value=({"content":'{"ask":"帮我为 OD1001 申请退款"}'}, {})
        with self.assertRaises(ValueError):
            assist.review("generate","PR-02",api)

    def test_log_review(self):
        api=Mock(return_value=({"content":'{"reason":"检查工具入参","category":"Tool"}'},{}))
        self.assertEqual(assist.review("analyze","Q-02",api,True)["model"]["category"],"Tool")
        with self.assertRaises(ValueError):
            assist.review("analyze","Q-02",api)

    def test_no_truthy_string(self):
        api=Mock(return_value=({"content":'{"pass":"false","reason":"bad"}'},{}))
        with self.assertRaises(ValueError):
            assist.ask(api,"judge",{})

    def test_tool_free_request(self):
        with patch.dict("os.environ",{"REVIEW_MODEL":"demo","REVIEW_ENDPOINT":"http://localhost:9999/mock"}):
            client=ChatAPI("REVIEW")
            client.opener=Mock()
            client.opener.open.return_value.__enter__=Mock(return_value=Mock(
                read=Mock(return_value=b'{"choices":[{"message":{"content":"{}"}}]}')))
            client.opener.open.return_value.__exit__=Mock(return_value=False)
            client([],tools=False)
            payload=json.loads(client.opener.open.call_args.args[0].data)
            self.assertFalse({"tool_choice","tools"} & payload.keys())
