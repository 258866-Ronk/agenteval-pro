"""Single-file offline HTML, JSON evidence and an Excel review sheet."""
import json
from .dashboard import STYLE, e, table, tag, trace
from .export import excel

CSS = """
body{background:#f2f5f5;color:#15333c;font:15px/1.6 'Segoe UI','Microsoft YaHei',sans-serif}
main{max-width:1200px;margin:auto;padding:28px 4% 60px}
header{background:#12353c;padding:26px 30px}header p{color:#c7e1df}
header small{color:#8ee4d1;letter-spacing:1.3px}h1{margin:5px 0}h2{font-size:20px;margin:24px 0 10px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:10px;margin-top:14px}
.metric,.box,details{background:white;border:1px solid #d9e3e3;border-radius:12px}
.metric{padding:14px 16px}.metric b{display:block;font-size:24px;color:#096c64}
small,footer{font-size:13px;color:#506972}.warn{background:#fff3df;color:#814505;padding:12px 16px;border-radius:10px}
details summary{font-size:15px}details summary small{font-weight:400;margin-left:8px}
.box{padding:16px 19px}article{background:#f3f7f7}p{overflow-wrap:anywhere}
@media(max-width:620px){main{padding:12px}header{padding:20px}.metric b{font-size:21px}}
"""

def ratio(obj):
    return '—' if obj['rate'] is None else f"{obj['rate']:.1%}"

def grid_item(label,value,note):
    return f'<div class="metric">{e(label)}<b>{e(value)}</b><small>{e(note)}</small></div>'

def render(r):
    s=r['summary']
    stats=s['cases']
    bill=s['billing']
    n=stats['total']
    complete=r['complete']
    mode='已完成' if complete else '尚未完成'
    stamp=r.get('updated',r['created'])
    blocks=['<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">',
            '<title>AgentEval Pro · DeepSeek 订单评测</title><style>'+STYLE+CSS+'</style></head><body><main>',
            '<header><small>AGENTEVAL PRO　/　2.1.1　　　 '+e(r['model'])+'</small>',
            f'<h1>订单助手评测　{n} / {r["planned"]}</h1><p>{mode}　·　合成订单　·　已评 {s["turns"]} 轮　·　{e(stamp)}</p></header>']
    if not complete:
        blocks.append('<p class="warn">'+e(r['paused'] or '上次运行中断')+'。仅统计完整场景。再次运行可续测。</p>')
    blocks.append('<div class="grid">')
    for k,name in [('cases','场景通过率'),('required_tools','应调用工具时正确'),('no_tools','免调用且协议有效')]:
        o=s[k]
        blocks.append(grid_item(name,ratio(o),f"{o['correct']} / {o['total']} "+('个场景' if k=='cases' else '轮')))
    for p in ('p50','p95'):
        ms=s[p+'_ms']
        blocks.append(grid_item(p.upper()+' 响应时间',f'{ms/1000:.2f} 秒' if ms is not None else '—','单轮端到端耗时'))
    blocks.append(grid_item('回答依据待复核',str(s['review_turns'])+' 轮','规则筛查，需人工确认'))
    if r.get('comparison'):
        c=r['comparison']
        blocks.append('</div><h2>与首轮配对比较</h2><div class="box">')
        blocks.append(f"<p>已匹配 {c['paired']} 个场景。首轮通过 {c['prior_passed']} 个，本轮通过 {stats['correct']} 个。</p>")
        for k,label in [('fixed','由失败转通过'),('regressed','由通过转失败'),('both_failed','连续未通过')]:
            blocks.append('<p>'+label+'　'+e('、'.join(c[k]) or '无')+'</p>')
        blocks.append('<small>本轮调整了应用层工具可用条件和提示词。对比反映整个助手的表现，不能单独归因于模型变化。</small>')
    blocks.append('</div><h2>分组表现</h2><div class="box">'+table(['场景组','已完成','通过','未通过','通过率'],[
        [e(k),str(g['completed']),str(g['passed']),str(g['completed']-g['passed']),f"{g['passed']/g['completed']:.1%}"]
        for k,g in s['groups'].items()]))
    raw=s['no_tools_executed_match']
    blocks.append(f"<p>应免调用的 {raw['total']} 轮中，有 {raw['correct']} 轮未执行工具。上方严格指标还要求模型回复符合协议。</p>")
    err='　·　'.join(f'{k} {v} 轮' for k,v in s['error_groups'].items())
    blocks.append('<p><b>失败分类</b>　'+e(err or ('当前无失败' if n else '等待有效结果'))+'</p>')
    blocks.append('<small>每轮记录一个主要分类。工具轨迹要求输出格式正确，名称、订单号、顺序与结果状态一致。异常回复按固定文案检查。任一轮失败即判场景失败。P50 和 P95 按整轮耗时升序取最近秩。</small></div>')
    cost='—' if bill['min_cny'] is None else f"¥{bill['min_cny']:.5f} – ¥{bill['max_cny']:.5f}"
    blocks.append('<h2>请求与费用</h2><div class="box">'+table(['请求尝试','返回用量','输入 Token','输出 Token','合计 Token','已知用量估算'],[
        [str(bill[k]) for k in ('requests','metered','prompt','output','total')]+[cost]]))
    blocks.append('<small>计入已记录的中断请求。费用按 2027-01-01 的 Flash 空闲与高峰价估算，缓存信息缺失时按全部命中至全部未命中计算区间。未返回用量的请求未计价，以平台账单为准。</small></div>')
    blocks.append('<h2>用例明细</h2><p>失败优先。展开查看每轮的工具证据及实际回答。</p>')
    for row in sorted(r['rows'],key=lambda x:x['passed']):
        blocks.append('<details><summary>'+tag(row['passed'])+e(row['id']+'　'+row['title'])+'<small>'+e(row['group'])+'　'+e(row['ms'])+' ms</small></summary>')
        for i,t in enumerate(row['turns'],1):
            a=t['actual']
            x=t['expected']
            blocks.append(f'<hr><b>第 {i} 轮　{e(t["input"])}</b><p>'+tag(not t['errors'],t['category'])+e('、'.join(t['errors']))+'</p><div class="row">')
            for title,side,text in [('预期',x,x['value']),('实际',a,a['answer'])]:
                blocks.append('<article><b>'+title+'　'+e(side['code'])+'</b><p>'+e(text)+'</p><code>'+trace(side['calls'])+'</code></article>')
            blocks.append('</div><p>工具返回　'+e(' / '.join(c['value'] or c['status'] for c in a['calls']) or '无')+'</p>')
            if t['advice']:
                blocks.append('<p class="warn">'+e('　'.join(t['review']+[t['advice']]))+'</p>')
            blocks.append('<small>'+e(a['detail'])+'　·　'+e(t['ms'])+' ms</small>')
        blocks.append('</details>')
    blocks.append('<footer>本报告用于合成场景回归。可疑回答由已知事实与工具记录比对筛出，不能推算整体幻觉率。<br>数据及评分程序版本　'+e(r['digest'][:16])+'</footer></main></body></html>')
    return ''.join(blocks)

def publish(out,r):
    out.mkdir(exist_ok=True,parents=True)
    for name,text in [('results.json',json.dumps(r,ensure_ascii=False,indent=2)),('index.html',render(r))]:
        tmp=out/(name+'.tmp')
        tmp.write_text(text,encoding='utf-8')
        tmp.replace(out/name)
    rows=[]
    for row in r['rows']:
        for i,t in enumerate(row['turns'],1):
            rows.append(dict(suite=row['group'],id=row['id']+' / '+str(i),passed=not t['errors'],
                    category=t['category'],ask=t['input'],expected=t['expected'],
                    actual=dict(t['actual'],ms=t['ms'],errors=t['errors'],review=t['review']),advice=t['advice']))
    tmp=out/'details.tmp'
    excel(tmp,rows)
    try:
        tmp.replace(out/'details.xlsx')
    except PermissionError:
        print('Excel 文件被占用。请关闭表格并重新打开报告程序，以更新表格。')
