"""Local SI synthesis-gap review with durable decisions."""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import secrets
import tempfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / 'data/list/si_required.csv'
REPORT = ROOT / 'data/list/si_review/si_review.csv'
DECISIONS = ROOT / 'data/list/si_review_decisions.csv'
CHOICES = {'', 'keep', 'no_si', 'insufficient', 'other'}
FIELDS = ('doi', 'reason', 'card_path', 'si_paths', 'updated_at')


def normalize_doi(doi):
    return (doi or '').strip().lower()


def doi_stem(doi):
    return re.sub(r'[^\w.\-]+', '_', normalize_doi(doi), flags=re.ASCII).strip('._')


def load_decisions(path=DECISIONS):
    if not path.is_file():
        return {}
    with path.open(encoding='utf-8-sig', newline='') as handle:
        return {normalize_doi(row['doi']): row for row in csv.DictReader(handle) if row.get('doi')}


def excluded_dois(path=DECISIONS):
    return {doi for doi, row in load_decisions(path).items()
            if row.get('decision') in {'no_si', 'insufficient', 'other'}}


def source_rows(ledger=LEDGER, root=ROOT):
    with ledger.open(encoding='utf-8-sig', newline='') as handle:
        required = list(csv.DictReader(handle))
    rows = []
    seen = set()
    for item in required:
        doi = normalize_doi(item.get('doi'))
        if not doi or doi in seen:
            raise ValueError(f'Empty or duplicate DOI in SI ledger: {doi!r}')
        seen.add(doi)
        stem = doi_stem(doi)
        card = Path(item.get('card_path') or root / 'rare_earth_cluster_skill/document_card' / f'{stem}.json')
        paths = []
        for directory, suffix in ((root / 'documents/si/md', '.md'), (root / 'documents/si', '')):
            if directory.is_dir():
                paths.extend(p for p in directory.glob(f'{stem}_si*')
                             if p.is_file() and p.stat().st_size and (not suffix or p.suffix.lower() == suffix)
                             and re.search(r'_si(?:[_-]|$)', p.stem, re.IGNORECASE))
        rows.append({'doi': doi, 'reason': item.get('reason', ''), 'card_path': str(card),
                     'si_paths': json.dumps(sorted({str(p.resolve()) for p in paths}), ensure_ascii=False),
                     'updated_at': item.get('updated_at', '')})
    return rows


def refresh_report(path=REPORT, ledger=LEDGER, root=ROOT):
    rows = source_rows(ledger, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def save_decision(doi, decision, note, path=DECISIONS):
    doi = normalize_doi(doi)
    if not doi or decision not in CHOICES or not isinstance(note, str) or len(note) > 4000:
        raise ValueError('Invalid review decision')
    note = note.strip()
    if decision == 'other' and not note:
        raise ValueError('其他情况请填写备注')
    decisions = load_decisions(path)
    if decision:
        decisions[doi] = {'doi': doi, 'decision': decision, 'note': note,
                          'updated_at': datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')}
    else:
        decisions.pop(doi, None)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.si_review_', suffix='.csv', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8-sig', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=['doi', 'decision', 'note', 'updated_at'])
            writer.writeheader()
            writer.writerows(decisions[key] for key in sorted(decisions))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def allowed_file(value, root=ROOT):
    if not value or '\\' in value or ':' in value:
        raise ValueError('Invalid file path')
    relative = Path(value)
    parts = relative.parts
    if relative.is_absolute() or '..' in parts or not (
        parts[:2] == ('documents', 'si') and len(parts) == 3 or
        parts[:3] == ('documents', 'si', 'md') and len(parts) == 4 or
        parts[:2] == ('rare_earth_cluster_skill', 'document_card') and len(parts) == 3
    ):
        raise ValueError('File outside review directories')
    if relative.suffix.lower() not in {'.json', '.md', '.pdf', '.doc', '.docx', '.txt'}:
        raise ValueError('Unsupported file')
    target = (root / relative).resolve()
    base = root / Path(*parts[:-1])
    if not base.resolve().is_relative_to(root.resolve()) or not target.is_relative_to(base.resolve()):
        raise ValueError('File outside review directories')
    return target


def page(rows, decisions, token, root=ROOT):
    display = []
    for row in rows:
        item = dict(row)
        item['decision'] = decisions.get(row['doi'], {}).get('decision', '')
        item['note'] = decisions.get(row['doi'], {}).get('note', '')
        item['files'] = []
        for path in [row['card_path'], *json.loads(row['si_paths'])]:
            if not Path(path).is_file():
                continue
            try:
                relative = Path(path).resolve().relative_to(root.resolve()).as_posix()
                allowed_file(relative, root)
            except ValueError:
                continue
            item['files'].append(relative)
        display.append(item)
    payload = json.dumps(display, ensure_ascii=False).replace('<', '\\u003c')
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>SI 缺项审核</title>
<style>body{font:14px system-ui,sans-serif;color:#25323b;margin:24px}h1{font-size:23px}p{line-height:1.5;color:#52616b}table{border-collapse:collapse;width:100%;margin-top:16px}th,td{border:1px solid #d4dcdf;padding:9px;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#e9f0ee}tr:nth-child(even){background:#f8faf9}select,input,textarea,button{font:inherit;padding:6px}textarea{width:95%;min-height:48px;box-sizing:border-box}a{color:#136555}button{cursor:pointer}#message{margin-left:12px}</style>
<h1>SI 缺项审核</h1><p>读取当前 si_required.csv。无 SI、SI 信息不足、其他：退出自动 SI 提取队列；保留原样或未审核：继续参与自动选择（仍须有本地 SI）。审核不删除缺项记录或修改 card。</p>
<label>DOI / 缺项 <input id="search" placeholder="筛选 DOI 或原因"></label>
<label>审核状态 <select id="filter"><option value="">全部</option><option value="pending">未审核</option><option value="keep">保留原样</option><option value="no_si">无 SI</option><option value="insufficient">SI 信息不足</option><option value="other">其他</option></select></label><span id="count"></span><span id="message" role="status"></span>
<table><thead><tr><th>DOI / 文件</th><th>缺项原因</th><th>审核意见 / 备注</th></tr></thead><tbody id="body"></tbody></table>
<script>const rows=PAYLOAD,token=TOKEN,body=document.getElementById('body'),search=document.getElementById('search'),filter=document.getElementById('filter'),message=document.getElementById('message');
function draw(){body.replaceChildren();let count=0;for(const row of rows){if(filter.value&&(filter.value==='pending'?!!row.decision:row.decision!==filter.value))continue;if(search.value&&!(`${row.doi} ${row.reason}`.toLowerCase().includes(search.value.toLowerCase())))continue;count++;const tr=body.insertRow(),a=tr.insertCell(),b=tr.insertCell(),c=tr.insertCell();a.append(document.createTextNode(row.doi));for(const path of row.files){a.append(document.createElement('br'));const link=document.createElement('a');link.href='/file?path='+encodeURIComponent(path);link.target='_blank';link.rel='noopener';link.textContent=path;a.append(link)}b.textContent=row.reason;const select=document.createElement('select');for(const [value,label] of [['','未审核'],['keep','保留原样'],['no_si','无 SI'],['insufficient','SI 信息不足'],['other','其他']]){const option=document.createElement('option');option.value=value;option.textContent=label;select.append(option)}select.value=row.decision;const note=document.createElement('textarea');note.placeholder='审核备注（其他情况必填）';note.value=row.note;const save=document.createElement('button');save.textContent='保存';save.onclick=async()=>{save.disabled=true;message.textContent='保存中…';try{const response=await fetch('/save',{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':token},body:JSON.stringify({doi:row.doi,reason:row.reason,decision:select.value,note:note.value})});if(!response.ok)throw Error(await response.text());row.decision=select.value;row.note=note.value;message.textContent='已保存：'+row.doi}catch(error){message.textContent='保存失败：'+error.message}finally{save.disabled=false}};c.append(select,document.createElement('br'),note,document.createElement('br'),save)}document.getElementById('count').textContent=` 显示 ${count} / ${rows.length} 篇`}
search.oninput=draw;filter.onchange=draw;draw();</script></html>'''.replace('const rows=PAYLOAD,token=TOKEN', 'const rows=' + payload + ',token=' + json.dumps(token))


def serve(port=8767):
    token = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path == '/file':
                try:
                    params = parse_qs(parsed.query)
                    if set(params) != {'path'} or len(params['path']) != 1:
                        raise ValueError('Invalid file path')
                    path = allowed_file(params['path'][0])
                    if not path.is_file():
                        self.send_error(404)
                        return
                    content = path.read_bytes()
                except ValueError:
                    self.send_error(403)
                    return
                self.send_response(200)
                self.send_header('Content-Type', {'.json': 'application/json', '.md': 'text/plain; charset=utf-8', '.pdf': 'application/pdf'}.get(path.suffix.lower(), 'application/octet-stream'))
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('Content-Disposition', 'inline' if path.suffix.lower() in {'.json', '.md', '.pdf'} else 'attachment')
            elif parsed.path == '/':
                try:
                    content = page(source_rows(), load_decisions(), token).encode('utf-8')
                except (OSError, ValueError) as exc:
                    self.send_error(500, str(exc))
                    return
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
            else:
                self.send_error(404)
                return
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(content)

        def do_POST(self):
            if self.path != '/save' or self.headers.get('X-Review-Token') != token or self.headers.get('Content-Type') != 'application/json':
                self.send_error(403)
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if length < 1 or length > 10000:
                    raise ValueError('Invalid request size')
                update = json.loads(self.rfile.read(length))
                if not isinstance(update, dict) or set(update) != {'doi', 'reason', 'decision', 'note'}:
                    raise ValueError('Invalid update')
                current = {r['doi']: r for r in source_rows()}
                doi = normalize_doi(update['doi'])
                if doi not in current or update['reason'] != current[doi]['reason']:
                    self.send_error(409, 'SI ledger changed; refresh the page')
                    return
                save_decision(doi, update['decision'], update['note'])
            except (OSError, ValueError, TypeError, KeyError) as exc:
                self.send_error(400, str(exc))
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'OK')

    server = HTTPServer(('127.0.0.1', port), Handler)
    print(f'Open http://127.0.0.1:{server.server_port}/  (Ctrl+C to stop)', flush=True)
    server.serve_forever()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refresh', action='store_true', help='rebuild disposable audit snapshot; preserve decisions')
    parser.add_argument('--port', type=int, default=8767)
    args = parser.parse_args()
    if args.refresh:
        print(f'SI gaps: {refresh_report()} -> {REPORT}')
    else:
        serve(args.port)
