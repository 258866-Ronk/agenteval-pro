"""Standalone, escaped HTML with native, expandable evidence. No scripts or CDNs."""
from html import escape
import json


def e(value):
    return escape(str(value), quote=True)


STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f4f6fa;color:#142f48;font:15px/1.65 system-ui,'Microsoft YaHei',sans-serif}
main{max-width:1150px;margin:auto;padding:32px 5% 64px}header{background:#122d46;color:white;border-radius:17px;padding:29px 34px}
header p{color:#c7d8e9}h1{font-size:clamp(23px,3vw,35px);margin:12px 0}h2{font-size:20px;margin:30px 0 12px}
small,footer{color:#567186}header small{color:#8ae3d6;letter-spacing:1px}p{margin:6px 0}
.box,details{border:1px solid #dae2eb;border-radius:12px;background:white;padding:15px 18px;margin:10px 0;overflow-wrap:anywhere}
.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;white-space:nowrap;text-align:right}
td,th{padding:11px 12px;border-bottom:1px solid #e6edf1}th{font-size:13px;color:#536e85}th:first-child,td:first-child{text-align:left}
.good,.bad{display:inline-block;font-size:13px;font-weight:650;border-radius:6px;padding:2px 8px;margin-right:5px}
.good{background:#dcf6eb;color:#006b59}.bad{background:#fff0e7;color:#ad421a}
summary{cursor:pointer;font-weight:600}summary small{margin-left:10px}.row{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(280px,100%),1fr));gap:16px}
article{background:#f6f8fc;border-radius:10px;padding:15px;margin-top:14px}code{white-space:pre-wrap;overflow-wrap:anywhere;color:#274864}
hr{border:none;border-top:1px solid #dce3ea;margin:14px 0}img{width:100%;max-width:480px}footer{margin-top:20px;word-break:break-all}
@media(max-width:600px){main{padding:14px}header{padding:18px}.box,details{padding:11px}}
"""


def tag(passed, text=None):
    return '<span class="{}">{}</span>'.format("good" if passed else "bad",
                                             e(text or ("通过" if passed else "未通过")))


def table(headers, rows):
    return ('<div class="scroll"><table><thead><tr>' +
            ''.join('<th>'+e(x)+'</th>' for x in headers) + '</tr></thead><tbody>' +
            ''.join('<tr>'+''.join('<td>'+v+'</td>' for v in row)+'</tr>' for row in rows) +
            '</tbody></table></div>')


def trace(calls):
    return e(" → ".join(f'{c["name"]}({c["order_id"]}) / {c["status"]}' for c in calls) or "无调用")


def render(report):
    runs = report["runs"]
    remote = report["remote"]
    mode = "模型接口" if remote else "离线策略"
    note = ("按模型分别判定，所有模型均需达标。费用以配置单价估算，缺少用量或单价时不估算。"
            if remote else "本地 TF-IDF 与 3 近邻分类器。两版共用训练数据，基线只供对照。耗时不代表线上大模型。")
    pct = runs[0]["summary"]["threshold"]
    chunks = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
              '<title>AgentEval Pro · 评测对比</title><style>'+STYLE+'</style><main><header>',
              '<small>AGENTEVAL PRO　/　1.2　　'+mode+'</small>',
              '<h1>订单助手评测对比</h1><p>'+e(report["created"])+'　·　合成数据　·　每个场景运行 '+
              str(runs[0]["summary"]["repeat"])+' 次</p>',
              tag(report["exit_code"]==0, "门禁通过" if report["exit_code"]==0 else "门禁未通过")+
              f' 每个用例集通过率 ≥ {pct:.2%}，关键失败为零</header>',
              '<h2>表现与耗时</h2><div class="box">']
    names = {"core":"回归","challenge":"挑战","probe":"边界","vision":"图像"}
    summary, costs = [], []
    for r in runs:
        s, label = r["summary"], e(r["name"])
        summary.append([label, f'{s["passed"]}/{s["total"]}',f'{s["rate"]:.1%}',
                        f'{s["correct_traces"]}/{s["turns"]}', str(s["critical"]),
                        f'{s["p50"]:.3f}', f'{s["p95"]:.3f}',tag(s["gate"])])
        b = s["billing"]
        if b:
            costs.append([label,f'{b["covered"]}/{b["requests"]}',str(b["input"]),str(b["output"]),
                          e(" / ".join(b["prices"]) if b["prices"] else "—"),e(b["estimated"] or "—")])
    chunks.append(table(["策略 / 模型","通过场景","通过率","正确轨迹 / 轮","关键失败","P50 ms","P95 ms","门禁"],summary))
    chunks.append('<p><small>'+note+' 延迟按轮统计，重复执行计入分母。</small></p>')
    if costs:
        chunks.append(table(["模型","用量完整 / 请求","已知输入","已知输出","每百万单价（元）","预估（元）"],costs))
    chunks.append('</div><h2>分组结果</h2><div class="box">')
    suites = runs[0]["summary"]["suites"]
    chunks.append(table(["策略 / 模型"]+[names[k] for k in suites], [
        [e(r["name"])]+[tag(b["gate"],f'{b["passed"]}/{b["total"]}') for b in r["summary"]["suites"].values()] for r in runs]))
    for r in runs:
        reasons = r["summary"]["reasons"]
        chunks.append('<p><b>'+e(r["name"])+'</b>　'+e("　".join(f"{k} × {v}" for k,v in reasons.items()) or "未检出错误")+'</p>')
    chunks.append('<small>按断言计数，一轮可能有多项错误。场景中任意一轮失败即判失败。</small></div>')
    for d in report["changes"]:
        chunks.append('<h2>'+e(d["engine"])+' 相对 '+e(runs[0]["name"])+'</h2><div class="box">')
        for key,title in [("fixed","由失败转通过"),("regressed","由通过转失败"),("both_failed","共同失败")]:
            chunks.append('<p>'+title+'　<b>'+str(len(d[key]))+'</b>　'+e(" · ".join(d[key]) or "—")+'</p>')
        chunks.append('</div>')
    chunks.append('<h2>逐条核对</h2><p>优先显示有失败的场景。点击展开工具轨迹和实际回答。</p>')
    cases = list(zip(*(r["rows"] for r in runs)))
    for rows in sorted(cases, key=lambda group:all(r["passed"] for r in group)):
        row = rows[0]
        labels = "".join(tag(x["passed"],r["name"]+(" ✓" if x["passed"] else " ×")) for r,x in zip(runs,rows))
        chunks.append('<details><summary>'+labels+' '+e(row["id"])+'　'+e(row["title"])+'</summary>')
        img = report["images"].get(row["id"].split("#")[0])
        if img:
            chunks.append('<img alt="模拟订单截图" src="'+e(img)+'">')
        for i,t in enumerate(row["turns"]):
            exp = t["expected"]
            chunks.append('<hr><b>第 '+str(i+1)+' 轮　'+e(t["input"])+'</b><p>预期　'+e(exp["code"])+' · '+
                          e(exp["value"])+'　'+trace(exp["calls"])+'</p><div class="row">')
            for r,x in zip(runs,rows):
                a = x["turns"][i]
                act = a["actual"]
                chunks.append('<article>'+tag(not a["errors"],r["name"])+' '+e(act["code"])+'<p>'+e(act["answer"])+'</p><code>'+
                              trace(act["calls"])+'</code><p><small>'+e(act["detail"])+' · '+e(a["ms"])+' ms</small></p>'+
                              e(" / ".join(a["errors"]))+'</article>')
            chunks.append('</div>')
        chunks.append('</details>')
    chunks.append('<footer>用例集 SHA-256　'+e(report["digest"])+'</footer></main></html>')
    return ''.join(chunks)
