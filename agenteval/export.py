"""Offline report generation, including a dependency-free Excel export."""
from collections import Counter
import json
import re
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZIP_DEFLATED

from .dashboard import STYLE, e, table, tag


def string(x):
    return x if isinstance(x,str) else json.dumps(x,ensure_ascii=False,separators=(",",":"))


def details(rows):
    out = []
    for r in sorted(rows,key=lambda x:x['passed']):
        body = "".join(f"<p><b>{k}</b>　<code>{e(string(r[v]))}</code></p>"
                       for k,v in (("输入","ask"),("预期","expected"),("实际","actual")))
        if r['category']:
            body += f"<p>排查建议　{e(r['advice'])}</p>"
        out.append(f'<details><summary>{tag(r["passed"])} {e(r["id"])}　{e(r["suite"])}　'
                   f'{e(r["category"])} <small>{e(string(r["ask"])[:62])}</small></summary>{body}</details>')
    return "".join(out)


def html(report):
    stats = report["stats"]
    progress = table(["分组","通过","总数","通过率"],[
        [e(k),str(v["passed"]),str(v["total"]),f'{v["passed"]/v["total"]:.1%}']
        for k,v in stats.items()])
    labels = Counter(r["category"] for r in report["baseline_errors"])
    return f"""<!doctype html><html lang="zh"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>AgentEval Pro · 离线评测</title>
<style>{STYLE}</style><main><header><small>AGENTEVAL PRO　/　2.0　　{e(report['created'])}</small>
<h1>订单、广告与知识检索</h1><p>合成数据 · 本地规则与分类器 · 全部场景均通过才放行</p>
{tag(report['gate'],'回归通过' if report['gate'] else '存在失败')}</header>
<h2>分组结果</h2><div class="box">{progress}
<p>检索 Recall@3　{report['recall3']:.1%}　 ·　MRR　{report['mrr']:.3f}　 ·　检索通过条件为首位命中</p>
<small>模拟用例已用于调试，数字不代表线上效果。点击下方各行查看预期与实际轨迹。</small></div>
<h2>历史基线错误 · 不计入当前结果</h2><div class="box">{e('　 /　'.join(f'{k}  {v}' for k,v in labels.items()))}
<p>分类按首个偏差推断，需人工核实。基线是原始 baseline 策略，与 1.2 的 candidate 不同。</p></div>
<details><summary>展开历史基线失败样本</summary>{details(report['baseline_errors'])}</details>
<h2>当前版本 · 失败优先</h2>{details(report['rows'])}</main></html>"""


def excel(path, rows):
    """Write string cells only. Even a leading '=' in a response is literal text."""
    pkg = 'http://schemas.openxmlformats.org/package/2006'
    doc = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    sheet = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    mime = 'application/vnd.openxmlformats-officedocument.spreadsheetml.'
    def link(kind,target):
        return (f'<Relationships xmlns="{pkg}/relationships"><Relationship Id="rId1" '
                f'Type="{doc}/{kind}" Target="{target}"/></Relationships>')
    def cell(col,i,val):
        clean = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]', '', string(val))[:16000]
        return f'<c r="{col}{i}" t="inlineStr"><is><t>{escape(clean)}</t></is></c>'
    with ZipFile(path,'w',ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml',f'<Types xmlns="{pkg}/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{mime}sheet.main+xml"/>'
            f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{mime}worksheet+xml"/></Types>')
        z.writestr('_rels/.rels',link('officeDocument','xl/workbook.xml'))
        z.writestr('xl/_rels/workbook.xml.rels',link('worksheet','worksheets/sheet1.xml'))
        z.writestr('xl/workbook.xml',f'<workbook xmlns="{sheet}" xmlns:r="{doc}"><sheets>'
                   '<sheet name="评测明细" sheetId="1" r:id="rId1"/></sheets></workbook>')
        lines = [['分组','编号','结论','分类建议','输入','预期','实际','排查建议']]
        lines.extend([r['suite'],r['id'],'通过' if r['passed'] else '失败',r['category'],
                      r['ask'],r['expected'],r['actual'],r['advice']] for r in rows)
        cols = ''.join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
                       for i,w in enumerate([20,15,10,16,48,52,64,44],1))
        body = ''.join(f'<row r="{i}">'+''.join(cell(c,i,v) for c,v in zip("ABCDEFGH",line))+'</row>'
                       for i,line in enumerate(lines,1))
        z.writestr("xl/worksheets/sheet1.xml",f'<worksheet xmlns="{sheet}"><sheetViews>'
            '<sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" '
            f'state="frozen"/></sheetView></sheetViews><cols>{cols}</cols><sheetData>{body}</sheetData>'
            f'<autoFilter ref="A1:H{len(lines)}"/></worksheet>')
