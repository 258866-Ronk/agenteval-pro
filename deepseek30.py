"""Windows-friendly opt-in DeepSeek evaluator. Python 3.9+, standard library only."""
from datetime import datetime
import getpass
import hashlib
import json
from pathlib import Path
import sys
import warnings
import webbrowser
from http.client import HTTPException
from urllib import error, request

from agenteval.domain import ROOT, DATA
from agenteval.evaluate import load_cases, evaluate
from agenteval.llm import LLMAgent, NoRedirect, SCHEMA
from agenteval.ds_metrics import annotate, summary, usage_record, PRICES
from agenteval.ds_report import publish
from agenteval.ds_compare import compare

URL='https://api.deepseek.com/chat/completions'
MODEL='deepseek-flash'
OUT=ROOT/'reports'/'deepseek30-v211'
HINT={400:'请求格式异常',401:'请核对 DeepSeek 密钥',402:'DeepSeek API 余额不足',
      403:'请求被拒绝',404:'模型或接口不可用',422:'请求参数有误',429:'请求受限，请稍后再试',
      500:'服务器异常',503:'服务繁忙，请稍后再试'}
class Pause(Exception):
    pass

def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')

def dataset():
    items=load_cases(DATA/'deepseek30.json')
    if len(items)!=30 or sum(len(c['turns']) for c in items)!=37:
        raise ValueError('请恢复原始的 30 条用例。')
    return items

def fingerprint():
    h=hashlib.sha256()
    for f in [DATA/'deepseek30.json',DATA/'orders.json',Path(__file__)]+[
            ROOT/'agenteval'/(x+'.py') for x in ['domain','llm','evaluate','ds_metrics']]:
        h.update(f.read_bytes().replace(b'\r\n',b'\n'))
    return h.hexdigest()

def save(out,state):
    out.mkdir(exist_ok=True,parents=True)
    state['updated']=now()
    tmp=out/'progress.tmp'
    tmp.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf-8')
    tmp.replace(out/'progress.json')

def restore(out,cases):
    path=out/'progress.json'
    if not path.is_file():
        return dict(version='2.1.1',model=MODEL,endpoint=URL,created=now(),digest=fingerprint(),
                    rows=[],attempts=[],paused='',planned=len(cases),prices=PRICES)
    s=json.loads(path.read_text(encoding='utf-8'))
    if (s['digest']!=fingerprint() or s['model']!=MODEL or s['endpoint']!=URL or
        [r['id'] for r in s['rows']]!=[c['id'] for c in cases[:len(s['rows'])]]):
        raise ValueError('已有记录与本版不同，请先备份并重命名 reports/deepseek30-v211 文件夹。')
    return s

class Transport:
    def __init__(self,key,record):
        self.key=key
        self.record=record
        self.opener=request.build_opener(NoRedirect())

    def __call__(self,messages,*,tools=True):
        payload=dict(model=MODEL,messages=messages,tools=SCHEMA,tool_choice='auto',
                     max_tokens=512,stream=False,temperature=0,thinking={'type':'disabled'})
        if not tools:
            payload.pop('tools')
            payload.pop('tool_choice')
        req=request.Request(URL,data=json.dumps(payload).encode(),
                headers={'Content-Type':'application/json','Authorization':'Bearer '+self.key})
        attempt=dict(time=now(),tools_enabled=tools,usage={},status='未确认')
        self.record(attempt)
        try:
            with self.opener.open(req,timeout=60) as resp:
                data=json.loads(resp.read(2000000))
        except error.HTTPError as exc:
            exc.close()
            attempt['status']=f'HTTP {exc.code}'
            raise Pause(attempt['status']+' '+HINT.get(exc.code,'请检查接口状态')) from None
        except (OSError,HTTPException,ValueError,RecursionError) as exc:
            attempt['status']=type(exc).__name__
            raise Pause('网络或接口响应异常 '+attempt['status']) from None
        if not isinstance(data,dict):
            raise Pause('响应结构异常')
        usage=data.get('usage') if isinstance(data.get('usage'),dict) else {}
        attempt.update(usage=usage_record(usage),status='收到响应')
        try:
            msg=data['choices'][0]['message']
            if not isinstance(msg,dict):
                raise TypeError
        except (KeyError,TypeError,IndexError):
            raise Pause('接口未返回消息') from None
        # Never log credentials, headers, raw bodies, or reasoning fields.
        if self.key in json.dumps(msg,ensure_ascii=False):
            raise Pause('返回内容异常，已阻止保存。')
        return msg,usage

def execute(cases,out,state,key):
    def record(a):
        a.update(case_id=case['id'])
        state['attempts'].append(a)
        save(out,state)
    api=Transport(key,record)
    state['paused']=''
    start=len(state['rows'])
    save(out,state)
    try:
        for case in cases[start:]:
            n=len(state['rows'])+1
            print(f"[{n:02}/{len(cases)}] {case['id']}  {case['title']}", end='  ',flush=True)
            row=evaluate([case],lambda:LLMAgent(api,guarded=True),MODEL)['rows'][0]
            annotate(row)
            state['rows'].append(row)
            save(out,state)
            print('通过' if row['passed'] else '未通过',round(row['ms']),'ms',flush=True)
    except (Pause,KeyboardInterrupt) as exc:
        state['paused']=str(exc) if isinstance(exc,Pause) else '用户暂停'
        print('\n已暂停。',state['paused'],'再次启动将从未完成的场景开始。')
    finally:
        api.key=''
        save(out,state)
    return state

def export(out,state):
    report=dict(state,summary=summary(state['rows'],state['attempts']),
                complete=len(state['rows'])==state['planned'])
    baseline=ROOT/'reports'/'baseline.json'
    if baseline.is_file():
        try:
            report['comparison']=compare(json.loads(baseline.read_text(encoding='utf-8')), report, dataset())
        except (ValueError,TypeError,KeyError,OSError,AttributeError):
            print('基线文件与本次评测不匹配，跳过前后比较。')
    publish(out,report)
    return report

def main():
    cases=dataset()
    s=restore(OUT,cases)
    n=len(s['rows'])
    print('AgentEval Pro 2.1.1   /   DeepSeek Flash   /   模拟订单')
    print(f'已完成 {n}/30 个场景。 每个场景独立，所有对话共 37 轮。')
    if n<30 and '--report' not in sys.argv:
        count=sum(len(c['turns']) for c in cases[n:])
        print('仅向',URL,'发送合成问题、工具定义和模拟工具结果。')
        print(f'本次最多 {3*count} 次请求，每次至多输出 512 tokens。按量计费，中断后续跑可能重复当前场景用量。')
        print('按 Ctrl+C 暂停。不要同时打开两份程序。')
        if not sys.stdin.isatty():
            print('请用本机终端运行以保证输入隐藏。')
            return 2
        if input('输入 1 并回车启动，直接回车退出 > ').strip()!='1':
            return 0
        with warnings.catch_warnings():
            warnings.simplefilter('error',getpass.GetPassWarning)
            key=getpass.getpass('仅输入 DeepSeek 密钥（粘贴后不显示，回车确认）> ').strip()
        if not key:
            return 0
        if len(key)<16 or not key.isascii() or not key.isprintable() or ' ' in key or key.startswith(('sk-proj-','sk-svcacct-','sk-admin-')):
            print('输入格式异常，未发出请求。')
            return 2
        try:
            execute(cases,OUT,s,key)
        finally:
            del key
    elif not n and not s['attempts']:
        print('尚无本地记录。')
        return 0
    report=export(OUT,s)
    stat=report['summary']
    print('已完成',len(s['rows']),'/ 30   通过',stat['cases']['correct'],'  需复核',stat['review_turns'],'轮')
    print('报告目录',OUT)
    print('再次启动会跳过已完成的场景。')
    if '--no-open' not in sys.argv:
        webbrowser.open((OUT/'index.html').resolve().as_uri())
    return 0 if report['complete'] else 2

if __name__=='__main__':
    try:
        sys.exit(main())
    except (EOFError,KeyboardInterrupt,getpass.GetPassWarning):
        sys.exit('已取消，请在支持隐藏输入的终端运行。')
    except (ValueError,OSError,KeyError,TypeError):
        sys.exit('无法读取数据或写入进度。请完整解压到可写文件夹，关闭已打开的 Excel，并检查 progress.json。')
