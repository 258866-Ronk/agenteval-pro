"""Deterministic offline contract fixtures. Never call a paid API."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from urllib.error import HTTPError
from unittest.mock import patch
import zipfile
import deepseek30 as d
from agenteval.domain import TEXT
from agenteval.ds_metrics import usage_record,billing

KEY='fixture-only-credential'
def messages(cases):
    for c in cases:
        for t in c['turns']:
            if 'tool' in t:
                for i in range(2 if t.get('fault') in ('transient','timeout') else 1):
                    yield {'role':'assistant','tool_calls':[{'id':'tool'+str(i),'type':'function',
                           'function':{'name':t['tool'],'arguments':json.dumps({'order_id':t['order_id']})}}]}
            answer=t['order_id']+' '+t['value'] if t['code']=='ok' else TEXT[t['code']]
            yield {'role':'assistant','content':json.dumps({'code':t['code'],'answer':answer},ensure_ascii=False)}

def stub(sequence):
    seq=iter(sequence)
    def respond(req,timeout):
        assert req.full_url=='https://api.deepseek.com/chat/completions'
        assert req.get_header('Authorization')=='Bearer '+KEY
        body=json.loads(req.data)
        assert body['model']=='deepseek-flash' and body['thinking']=={'type':'disabled'}
        assert KEY not in str(body) and 'expected' not in body and 'Q-01' not in str(body)
        msg=next(seq)
        if isinstance(msg,BaseException):
            raise msg
        return io.BytesIO(json.dumps({'choices':[{'message':msg}],
            'usage':{'prompt_tokens':100,'completion_tokens':20,'prompt_cache_hit_tokens':25}}).encode())
    return respond

def run(out,sequence):
    cases=d.dataset()
    s=d.restore(out,cases)
    with patch('urllib.request.OpenerDirector.open',side_effect=stub(sequence)):
        d.execute(cases,out,s,KEY)
    return d.export(out,s)

class DeepSeekBatch(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out=Path(folder.name)
        self.cases=d.dataset()

    def test_full_contract(self):
        seq=list(messages(self.cases))
        r=run(self.out,seq)
        s=r['summary']
        self.assertEqual((s['cases']['correct'],s['turns'],s['traces']['correct']),(30,37,37))
        self.assertEqual(s['required_tools']['total'],30)
        self.assertEqual(s['no_tools']['total'],7)
        self.assertEqual(s['billing']['requests'],len(seq))
        self.assertEqual(s['billing']['total'],len(seq)*120)
        self.assertEqual(s['review_turns'],0)
        self.assertTrue(r['complete'])
        self.assertTrue(zipfile.is_zipfile(self.out/'details.xlsx'))
        for path in self.out.iterdir():
            self.assertNotIn(KEY.encode(),path.read_bytes())
        self.assertEqual(run(self.out,[])['summary'],s)

    def test_resume(self):
        seq=list(messages(self.cases))
        r=run(self.out,seq[:3]+[HTTPError('',402,'',{},None)])
        self.assertFalse(r['complete'])
        self.assertIn('402',r['paused'])
        self.assertEqual(len(r['rows']),1)
        self.assertEqual(r['summary']['billing']['metered'],3)
        r=run(self.out,seq[2:])
        self.assertTrue(r['complete'])
        self.assertEqual(len(r['attempts']),len(seq)+2)
        self.assertEqual(len(set(row['id'] for row in r['rows'])),30)

    def test_initial_error(self):
        r=run(self.out,[HTTPError('',429,'',{},None)])
        self.assertIsNone(r['summary']['cases']['rate'])
        self.assertIsNone(r['summary']['p95_ms'])
        self.assertIsNone(r['summary']['billing']['min_cny'])
        self.assertEqual(len(r['attempts']),1)

    def test_ungrounded_answer(self):
        r=run(self.out,[{'content':json.dumps({'code':'ok','answer':'OD1001 已发货 <script>1</script>'})},KeyboardInterrupt()])
        self.assertEqual(r['summary']['review_turns'],1)
        self.assertEqual(r['summary']['cases']['correct'],0)
        self.assertNotIn('<script>',(self.out/'index.html').read_text(encoding='utf8'))
        self.assertFalse(r['rows'][0]['turns'][0]['trace_ok'])

    def test_invalid_json(self):
        r=run(self.out,[{'content':'{bad'},KeyboardInterrupt()])
        self.assertEqual(r['summary']['error_groups'],{'输出格式':1})
        self.assertEqual(r['summary']['review_turns'],0)

    def test_cost(self):
        u=usage_record(dict(prompt_tokens=100,completion_tokens=10,prompt_cache_miss_tokens=60))
        b=billing([dict(usage=u),dict(usage={})])
        self.assertEqual((b['min_cny'],b['max_cny']),(0.0001008,0.0002016))
        self.assertEqual((b['metered'],b['requests']),(1,2))
        self.assertEqual(billing([dict(usage=usage_record(dict(prompt_tokens=100,completion_tokens=10)))])['max_cny'],0.00028)

    def test_changed_data(self):
        run(self.out,[KeyboardInterrupt()])
        with patch.object(d,'fingerprint',return_value='different'):
            with self.assertRaises(ValueError):
                d.restore(self.out,self.cases)

    def test_privacy(self):
        r=run(self.out,[{'content':KEY}])
        self.assertFalse(r['complete'])
        self.assertNotIn(KEY,json.dumps(r))
