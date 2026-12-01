#!/usr/bin/env python3
"""Local-only review page for ledger_review.csv; saves durable human decisions."""
import argparse
import csv
import html
import json
import secrets
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from review_decisions import ROOT, IDENTITY, CHOICES, load, review_id, save

REPORT = Path(__file__).resolve().parents[2] / 'data/list/ledger_review/ledger_review.csv'
CANDIDATES = REPORT.parent / 'compound_structure_review.csv'
PUBLISHED_CANDIDATES = ROOT / 'reference' / 'compound_structure_review.csv'
GUIDE = Path(__file__).resolve().parents[2] / 'docs/ledger_review_advice.md'


def review_file(path, root=ROOT):
    """Resolve a product card for read-only browser preview, never arbitrary files."""
    relative = Path(path)
    if not path or relative.is_absolute() or '\\' in path or ':' in path:
        raise ValueError('Invalid review file path')
    parts = relative.parts
    if len(parts) != 2 or parts[0] not in ('document_card', 'cif_card', 'review_card'):
        raise ValueError('Review file outside allowed card directories')
    if relative.suffix.lower() != '.json':
        raise ValueError('Only JSON cards can be previewed')
    base = root.resolve()
    target = (base / relative).resolve()
    if not target.is_relative_to(base / parts[0]):
        raise ValueError('Review file outside allowed card directories')
    return target


def report_rows(path=REPORT):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        row['review_id'] = review_id(row)
    if len({row['review_id'] for row in rows}) != len(rows):
        raise ValueError('Duplicate anomaly identity: inspect ledger_review.csv')
    return rows


def candidate_rows(path=None):
    path = path or (CANDIDATES if CANDIDATES.is_file() else PUBLISHED_CANDIDATES)
    with path.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    # Older candidate reports lack the identifiers used by stable review IDs.
    # Recover them from the anomaly report until the next review-only rebuild.
    try:
        audit = report_rows()
    except FileNotFoundError:
        audit = []
    index = {(r.get('reason'), r.get('doi'), r.get('compound_key'), r.get('candidate_cif_cards')): r for r in audit}
    for row in rows:
        source = index.get((row.get('reason'), row.get('doi'), row.get('compound_key'), row.get('candidate_cif_cards')))
        if source:
            for field in ('ccdc_number', 'refcode', 'details', 'suggested_action', 'cif_card'):
                row[field] = source.get(field, row.get(field, ''))
        doi = (row.get('doi') or '').strip()
        article = ROOT / 'document_card' / f'{doi.replace("/", "_")}.json'
        row['article_card'] = f'document_card/{article.name}' if article.is_file() else ''
    return rows


def candidate_page(rows, decisions=None, token=''):
    decisions = decisions or {}
    data = json.dumps([
        dict(row, review_id=review_id(row),
             decision=decisions.get(review_id(row), {}).get('decision', ''),
             note=decisions.get(review_id(row), {}).get('note', ''))
        for row in rows
    ], ensure_ascii=False).replace('<', '\\u003c')
    options = [('', '未处理'), ('keep_as_is', '保持现状：候选 CIF 全部保留'),
               ('accepted_shared_link', '确认共享结构'), ('extra_cif', '需要删除多余 CIF 后重建'),
               ('files_corrected', '需要修改 card/映射后重建'), ('investigate', '继续核查'),
               ('other_exception', '其他例外')]
    pending_count = sum(not (decisions.get(review_id(row), {}).get('decision') or decisions.get(review_id(row), {}).get('note')) for row in rows)
    reasons = ''.join('<option value="' + html.escape(reason, quote=True) + '">' + html.escape(reason) + '</option>'
                      for reason in sorted({row.get('reason', '') for row in rows if row.get('reason')}))
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>候选 CIF 关联审核</title>
<style>body{font:14px system-ui,sans-serif;margin:24px;color:#223}a{color:#145b55}input,select,textarea{padding:7px}input{width:min(28em,90vw)}table{width:100%;border-collapse:collapse;margin-top:16px}td,th{border:1px solid #ddd;padding:8px;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#eef}tr:nth-child(even){background:#fafafa}textarea{width:min(28em,95%);min-height:4em}</style>
<h1>候选 CIF 关联审核（待处理 PENDING 条 / 当前候选 COUNT 条）</h1><p><a href="/">返回异常审核</a>　<a href="/guide">处理建议</a>　“保持现状”会在下次重建总账时接受当前候选 CIF；其他决定不会删除文件，需人工修改后重建。</p>
<label>待核原因 <select id="reason"><option value="">全部原因</option>REASONS</select></label> <select id="scope"><option value="all">全部</option><option value="pending">未处理</option><option value="reviewed">已保存意见</option></select> <input id="filter" placeholder="筛选 DOI / 化合物 / 标识 / CIF"><strong id="shown"></strong> <button id="save">保存人工意见</button><span id="message"></span>
<table><thead><tr><th>DOI / 化合物</th><th>待核原因 / 标识</th><th>候选 CIF card</th><th>具体关联</th><th>人工结论</th><th>核查依据与后续动作</th></tr></thead><tbody id="body"></tbody></table>
<script>const rows=DATA,choices=CHOICES,token=TOKEN,input=document.getElementById('filter'),reason=document.getElementById('reason'),scope=document.getElementById('scope'),body=document.getElementById('body');
function cell(tr,text){const td=tr.insertCell();td.textContent=text;return td}
function cardLinks(tr,paths){const td=tr.insertCell();for(const path of (paths||'').split('|').map(p=>p.trim()).filter(Boolean)){if(td.childNodes.length)td.append(document.createElement('br'));const a=document.createElement('a');a.href='/file?path='+encodeURIComponent(path);a.target='_blank';a.rel='noopener noreferrer';a.textContent=path;td.append(a)}return td}
function detailCell(tr,row){const td=tr.insertCell();const box=document.createElement('details');const summary=document.createElement('summary');summary.textContent='查看具体关联';box.append(summary);const pre=document.createElement('pre');pre.textContent=['原因: '+(row.reason||''),'说明: '+(row.details||''),'CCDC: '+(row.ccdc_number||''),'refcode: '+(row.refcode||''),'建议: '+(row.suggested_action||'')].join('\\n');box.append(pre);if(row.article_card){const label=document.createElement('div');label.textContent='源文献 card:';box.append(label);const a=document.createElement('a');a.href='/file?path='+encodeURIComponent(row.article_card);a.target='_blank';a.rel='noopener noreferrer';a.textContent='打开 '+row.article_card;box.append(a)}if(row.cif_card){const label=document.createElement('div');label.textContent='异常 CIF card:';box.append(label);const a=document.createElement('a');a.href='/file?path='+encodeURIComponent(row.cif_card);a.target='_blank';a.rel='noopener noreferrer';a.textContent='打开 '+row.cif_card;box.append(a)}td.append(box)}
function render(){body.textContent='';const q=input.value.trim().toLowerCase();let shown=0;for(const row of rows){const hay=Object.values(row).join(' ').toLowerCase();const reviewed=!!(row.decision||row.note);if((reason.value&&row.reason!==reason.value)||(scope.value==='pending'&&reviewed)||(scope.value==='reviewed'&&!reviewed)||(q&&!hay.includes(q)))continue;shown++;const tr=body.insertRow();cell(tr,row.doi+'\\n'+row.compound_key+'\\n化合物 '+row.compound_label);cell(tr,row.reason+'\\n'+row.identifier);cardLinks(tr,row.candidate_cif_cards);detailCell(tr,row);const select=document.createElement('select');for(const item of choices)select.add(new Option(item[1],item[0]));select.value=row.decision;select.onchange=()=>row.decision=select.value;tr.insertCell().append(select);const note=document.createElement('textarea');note.placeholder='例如：两个 CIF 为有/无溶剂晶体，均保留；依据 DOI/SI/CSD ...';note.value=row.note;note.maxLength=4000;note.oninput=()=>row.note=note.value;tr.insertCell().append(note)}document.getElementById('shown').textContent=' 显示 '+shown+' / '+rows.length}input.oninput=render;reason.onchange=render;scope.onchange=render;render();document.getElementById('save').onclick=async()=>{const msg=document.getElementById('message');if(rows.some(row=>row.decision==='keep_as_is'&&!row.note.trim())){msg.textContent=' 保持现状必须填写依据';return}msg.textContent=' 保存中…';try{const response=await fetch('/save_candidates',{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':token},body:JSON.stringify(rows.map(row=>({review_id:row.review_id,decision:row.decision,note:row.note})))});if(response.status===409)throw Error('审核表已重建；请先复制未保存的意见，再刷新页面重新填写。');if(!response.ok)throw Error(await response.text());msg.textContent=' 已保存 '+new Date().toLocaleTimeString();render()}catch(e){msg.textContent=' 保存失败：'+e.message}};</script></html>'''.replace('DATA', data).replace('CHOICES', json.dumps(options, ensure_ascii=False)).replace('TOKEN', json.dumps(token)).replace('COUNT', str(len(rows))).replace('PENDING', str(pending_count)).replace('REASONS', reasons)


def guide_page(text):
    return ('''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>异常处理建议</title>
<style>body{font:15px system-ui,sans-serif;max-width:920px;margin:24px auto;padding:0 16px;color:#223;line-height:1.6}a{color:#145b55}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}</style>
<h1>异常处理建议</h1><p><a href="/">异常审核</a>　<a href="/candidates">候选关联</a>　建议源文件：docs/ledger_review_advice.md；编辑后刷新此页。</p><pre>''' +
            html.escape(text) + '</pre></html>')


def page(rows, decisions, token, warning='', candidate_count=0):
    data = json.dumps([dict(row, decision=decisions.get(row['review_id'], {}).get('decision', ''),
                            note=decisions.get(row['review_id'], {}).get('note', '')) for row in rows], ensure_ascii=False).replace('<', '\\u003c')
    options = [('','未处理'), ('investigate','待核查'), ('files_corrected','已修改本地文件'),
               ('no_csd_entry','人工确认 CSD 无记录'), ('excluded_article','排除不符合要求的文献'),
               ('extra_cif','多余 CIF'), ('accepted_shared_link','确认共享结构'),
               ('keep_as_is','核实后保持原状（需写依据）'), ('other_exception','其他例外')]
    reasons = sorted({row.get('reason', '') for row in rows if row.get('reason')})
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>总账异常人工审核</title>
<style>body{font:14px system-ui,sans-serif;margin:24px;color:#223}h1{margin-bottom:8px}header{position:sticky;top:0;background:#fff;padding:10px 0;z-index:2;border-bottom:1px solid #bbb}input{width:27em;padding:6px}button,select{padding:6px}table{border-collapse:collapse;width:100%;margin-top:16px}th,td{border:1px solid #ddd;padding:6px;vertical-align:top;word-break:break-word;white-space:pre-wrap}th{background:#eef}tr:nth-child(even){background:#fafafa}textarea{width:260px;height:56px}small{color:#a43}</style>
<h1>总账异常人工审核</h1><p>异常来源：ledger_review.csv；审核意见单独保存到 ledger_review_decisions.csv。本页不会修改或删除正文 card、CIF 或 DOI 映射。手动修改本地文件后，请重建总账并刷新页面；已消失的异常仍保留审核历史。</p>
<header><a href="/candidates">候选关联（CANDIDATE_COUNT 条）</a>　<a href="/guide">处理建议</a>　<strong id="count"></strong><br><label>状态 <select id="scope"><option value="pending">待审</option><option value="all">全部（含已审核）</option></select></label> <label>异常原因 <select id="reason"><option value="">全部原因</option></select></label> <input id="filter" placeholder="筛选 DOI / 编号 / CIF / 备注"><button id="save">保存审核意见</button> <span id="message"></span><br><small>WARNING_TEXT</small></header>
<table><thead><tr><th>状态 / 异常原因</th><th>DOI / 化合物</th><th>CCDC / refcode / CIF</th><th>详情与建议</th><th>人工结论</th><th>备注（依据、修改的文件）</th></tr></thead><tbody id="body"></tbody></table>
<script>const rows=DATA, choices=CHOICES, reasons=REASONS, token=TOKEN;
const reasonLabels={reported_ccdc_without_local_cif:'正文记录的 CCDC 未匹配本地 CIF',reported_refcode_without_local_cif:'正文记录的 refcode 未匹配本地 CIF',cif_card_without_doi_link:'CIF card 未关联 DOI',cif_doi_without_article_card:'CIF 的 DOI 缺少正文 card',cif_card_doi_disagrees_with_link:'CIF card DOI 与映射不一致',cif_card_without_compound_match:'CIF card 未匹配化合物',multiple_cif_cards_for_identifier:'同一标识匹配多张 CIF card',multiple_compounds_for_cif_card:'多条化合物对应同一张 CIF card',doi_link_without_cif_card:'DOI 映射指向不存在的 CIF card',doi_link_table_missing:'缺少 DOI 映射表',invalid_doi_link_table:'DOI 映射表格式错误',invalid_doi_link:'DOI 映射无效',duplicate_doi_link:'DOI 映射重复',invalid_compound_override:'化合物人工映射无效'};
const actionLabels={reported_ccdc_without_local_cif:'核对正文或 SI 编号及本地 CIF；若人工查证 CSD 无记录，请在备注写明依据。',reported_refcode_without_local_cif:'核对正文、refcode 和本地 CIF；必要时修正来源。',cif_card_without_doi_link:'核对 CIF 来源和 DOI，再更新 DOI 映射。',cif_doi_without_article_card:'核对文献是否应纳入；若不符合要求，另行清理多余 CIF。',cif_card_doi_disagrees_with_link:'核对 CIF card 自述 DOI 与人工映射，不要自动覆盖。',cif_card_without_compound_match:'核对编号及化合物标签，必要时修改 card 或维护人工映射。',multiple_cif_cards_for_identifier:'核对 refcode、晶型或变体，必要时维护人工对应。',multiple_compounds_for_cif_card:'确认是否共享结构；必要时记录人工对应。'};
const body=document.getElementById('body'), filter=document.getElementById('filter'),reason=document.getElementById('reason'),scope=document.getElementById('scope');
for(const value of reasons)reason.add(new Option(reasonLabels[value]||value,value));
function cell(tr,text){const td=tr.insertCell();td.textContent=text||'';return td}
function cardLinks(td,paths){for(const path of (paths||'').split('|').map(p=>p.trim()).filter(Boolean)){if(td.childNodes.length)td.append(document.createElement('br'));const a=document.createElement('a');a.href='/file?path='+encodeURIComponent(path);a.target='_blank';a.rel='noopener noreferrer';a.textContent=path;td.append(a)}}
function render(){body.replaceChildren();const q=filter.value.trim().toLowerCase();let shown=0;
 for(const row of rows){if(reason.value&&row.reason!==reason.value)continue;if(scope.value==='pending'&&(row.review_status==='known_exception'||row.review_status==='reviewed_exception'||(row.decision==='keep_as_is'&&row.note.trim())))continue;if(q&&!JSON.stringify(row).toLowerCase().includes(q))continue;shown++;const tr=body.insertRow();
 cell(tr,(row.review_status==='known_exception'?'已登记例外':row.review_status==='reviewed_exception'||row.decision==='keep_as_is'&&row.note.trim()?'已审核保留':'待审核')+' / '+(reasonLabels[row.reason]||row.reason));cell(tr,row.doi+'\\n'+row.compound_key+' '+row.compound_label);
 const files=cell(tr,[row.ccdc_number,row.refcode].filter(Boolean).join('\\n'));if(files.textContent&&(row.cif_card||row.candidate_cif_cards))files.append(document.createElement('br'));cardLinks(files,row.cif_card);cardLinks(files,row.candidate_cif_cards);
 cell(tr,'原始详情：'+(row.details||'')+'\\n建议：'+(actionLabels[row.reason]||row.suggested_action||'核对源文件并重建总账。'));
 const select=document.createElement('select');for(const [value,label] of choices){select.add(new Option(label,value))}select.value=row.decision;select.onchange=()=>{row.decision=select.value};tr.insertCell().append(select);
 const note=document.createElement('textarea');note.value=row.note;note.maxLength=4000;note.oninput=()=>{row.note=note.value};tr.insertCell().append(note);
 }document.getElementById('count').textContent=`显示 ${shown} / ${rows.length} 条`}
filter.oninput=render;reason.onchange=render;scope.onchange=render;render();
document.getElementById('save').onclick=async()=>{const msg=document.getElementById('message');if(rows.some(row=>row.decision==='keep_as_is'&&!row.note.trim())){msg.textContent='保持原状需要填写核验依据';return}msg.textContent='保存中…';try{
 const response=await fetch('/save',{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':token},body:JSON.stringify(rows.map(row=>({review_id:row.review_id,decision:row.decision,note:row.note}))) });
 if(response.status===409)throw Error('审核表已重建；请先复制未保存的意见，再刷新页面重新填写。');if(!response.ok)throw Error(await response.text());msg.textContent='已保存 '+new Date().toLocaleTimeString();render();
 }catch(e){msg.textContent='保存失败：'+e.message}};
</script></html>'''.replace('DATA', data).replace('CHOICES', json.dumps(options)).replace('REASONS', json.dumps(reasons)).replace('TOKEN', json.dumps(token)).replace('WARNING_TEXT', html.escape(warning)).replace('CANDIDATE_COUNT', str(candidate_count))


class StaleReviewPage(ValueError):
    pass


def serve(port):
    token = secrets.token_urlsafe(32)
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlparse(self.path)
            route = parsed.path
            if route not in ('/', '/candidates', '/guide', '/file'):
                self.send_error(404); return
            if route == '/file':
                try:
                    query = parse_qs(parsed.query, keep_blank_values=True)
                    if set(query) != {'path'} or len(query['path']) != 1:
                        raise ValueError('Invalid review file path')
                    target = review_file(query['path'][0])
                    if not target.is_file():
                        self.send_error(404); return
                    content = target.read_bytes()
                except ValueError:
                    self.send_error(403); return
                except OSError:
                    self.send_error(404); return
                self.send_response(200)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Disposition', 'inline')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('Cache-Control', 'no-store')
                self.end_headers(); self.wfile.write(content)
                return
            try:
                if route == '/guide':
                    content = guide_page(GUIDE.read_text(encoding='utf-8')).encode('utf-8')
                elif route == '/candidates':
                    content = candidate_page(candidate_rows(), load(), token).encode('utf-8')
                else:
                    rows = report_rows()
                    warnings = []
                    if not (REPORT.parent / 'doi_cif_card_links.csv').exists():
                        warnings.append('缺少 DOI–CIF 映射文件；现在重建会产生大量误报。')
                    if any(p.stat().st_mtime > REPORT.stat().st_mtime for d in ('document_card', 'cif_card') for p in (ROOT / d).glob('*.json')):
                        warnings.append('源 card 比异常表更新；确认输入齐全后请先重建总账。')
                    content = page(rows, load(), token, ' '.join(warnings), len(candidate_rows())).encode('utf-8')
            except (OSError, ValueError) as exc:
                self.send_error(500, str(exc)); return
            self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8')
            self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(content)
        def do_POST(self):
            if self.path not in ('/save', '/save_candidates') or self.headers.get('X-Review-Token') != token or self.headers.get('Content-Type') != 'application/json':
                self.send_error(403); return
            try:
                size=int(self.headers.get('Content-Length','0'))
                if size<1 or size>10_000_000: raise ValueError('Invalid request size')
                updates=json.loads(self.rfile.read(size))
                source_rows = report_rows() if self.path == '/save' else candidate_rows()
                current={review_id(r):r for r in source_rows}
                if not isinstance(updates, list): raise ValueError('Invalid updates')
                if len(updates) > len(current):
                    raise StaleReviewPage('审核表已重建，当前网页的数据已过期。请先复制尚未保存的意见，再刷新页面后重新填写。')
                for row in updates:
                    if row['review_id'] not in current: raise StaleReviewPage('审核表已重建，当前网页的数据已过期。请先复制尚未保存的意见，再刷新页面后重新填写。')
                    if row['decision'] not in CHOICES or not isinstance(row['note'],str): raise ValueError('Invalid decision')
                    row.update({k:current[row['review_id']].get(k,'') for k in IDENTITY})
                save(updates)
            except StaleReviewPage as exc:
                self.send_error(409, str(exc)); return
            except (OSError,ValueError,KeyError,TypeError) as exc:
                self.send_error(400,str(exc)); return
            self.send_response(200); self.end_headers(); self.wfile.write(b'OK')
    server=HTTPServer(('127.0.0.1',port),Handler)
    print(f'Open http://127.0.0.1:{server.server_port}/  (Ctrl+C to stop)',flush=True)
    server.serve_forever()


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--port',type=int,default=8765)
    args=ap.parse_args()
    serve(args.port)

