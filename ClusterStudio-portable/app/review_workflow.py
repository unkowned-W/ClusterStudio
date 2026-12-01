"""Safe review actions for the integrated workbench; publishing is deliberately separate."""
from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

from scripts.si_review import REPORT as SI_REPORT, LEDGER as SI_LEDGER, refresh_report as refresh_si, save_decision as save_si
from scripts.ledger_review.review_decisions import IDENTITY, review_id, load as load_ledger, save as save_ledger

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / 'data/list/ledger_review/ledger_review.csv'
LINK_REPORT = ROOT / 'data/list/local_linkage_reconciled/local_linkage.csv'


# Human annotations live beside, not inside, the regenerated inventory snapshots.
INVENTORY_DIR = LINK_REPORT.parent
INVENTORY_DECISIONS = INVENTORY_DIR / 'inventory_decisions.csv'
INVENTORY_CHOICES = {'', 'investigate', 'files_corrected', 'confirmed_missing', 'excluded', 'excluded_article', 'extra_cif', 'keep_as_is', 'other'}


def inventory_id(kind, row):
    import hashlib
    import json
    if kind == 'linked':
        identity = [kind, (row.get('doi') or '').strip().lower()]
    else:
        identity = [kind, row.get('file_type', ''), row.get('path', ''), row.get('identifier', '')]
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode('utf-8')).hexdigest()[:24]


def inventory_decisions():
    if not INVENTORY_DECISIONS.is_file():
        return {}
    with INVENTORY_DECISIONS.open(encoding='utf-8-sig', newline='') as stream:
        return {(r['kind'], r['inventory_id']): r for r in csv.DictReader(stream)}


def decide_inventory(payload):
    if not isinstance(payload, dict):
        raise ValueError('盘点意见格式无效')
    kind, rid = payload.get('kind'), payload.get('inventory_id')
    if kind not in {'linked', 'unlinked'} or not isinstance(rid, str) or len(rid) != 24:
        raise ValueError('盘点记录标识无效')
    decision, note = payload.get('decision'), payload.get('note')
    if not isinstance(decision, str) or decision not in INVENTORY_CHOICES or not isinstance(note, str) or len(note) > 4000:
        raise ValueError('人工意见无效或超过 4000 字')
    if decision in {'keep_as_is', 'other'} and not note.strip():
        raise ValueError('此意见需要填写核查依据')
    path = INVENTORY_DIR / ('local_linkage.csv' if kind == 'linked' else 'unlinked_local_files.csv')
    if not path.is_file():
        raise ValueError('盘点文件不存在，请先运行盘点')
    with path.open(encoding='utf-8-sig', newline='') as stream:
        if not any(inventory_id(kind, row) == rid for row in csv.DictReader(stream)):
            raise ValueError('盘点记录已变化，请刷新列表后重试')
    decisions = inventory_decisions()
    key = (kind, rid)
    if decision or note.strip():
        decisions[key] = {'kind': kind, 'inventory_id': rid, 'decision': decision, 'note': note.strip()}
    else:
        decisions.pop(key, None)
    INVENTORY_DIR.mkdir(parents=True, exist_ok=True)
    import os
    import tempfile
    tmp = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', newline='', dir=INVENTORY_DIR, delete=False) as stream:
            tmp = Path(stream.name)
            writer = csv.DictWriter(stream, fieldnames=['kind', 'inventory_id', 'decision', 'note'])
            writer.writeheader()
            writer.writerows(decisions.values())
        os.replace(tmp, INVENTORY_DECISIONS)
    finally:
        if tmp and tmp.exists():
            tmp.unlink()
    return {'inventory_id': rid, 'saved': True}


def si_rows():
    if not SI_LEDGER.is_file():
        return []
    return refresh_si()  # rebuild only the derived SI snapshot; keep human decisions


def decide_si(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get('doi'), str):
        raise ValueError('请选择有效的 SI 审核记录')
    from scripts.si_review import source_rows
    current = {r['doi'] for r in source_rows()} if SI_LEDGER.is_file() else set()
    doi = payload['doi'].strip().lower()
    if doi not in current:
        raise ValueError('SI 待审清单已变化，请刷新后重试')
    save_si(doi, payload.get('decision'), payload.get('note'))
    return {'doi': doi, 'saved': True}


def decide_ledger(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get('row'), dict):
        raise ValueError('审核记录无效')
    with REPORT.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    current = {review_id(r): r for r in rows}
    supplied = payload['row']
    rid = supplied.get('review_id')
    if not isinstance(rid, str) or rid not in current or supplied.get('identity') != review_id(current[rid]):
        raise ValueError('异常列表已变化，请刷新后重试')
    row = current[rid]
    update = {'review_id': rid, **{key: row.get(key, '') for key in IDENTITY},
              'decision': payload.get('decision'), 'note': payload.get('note')}
    save_ledger([update])
    return {'review_id': rid, 'saved': True}


def run_step(step):
    if step == 'inventory':
        script = ROOT / 'scripts/build_local_linkage_reconciled.py'
        output = LINK_REPORT
    elif step == 'anomalies':
        if not LINK_REPORT.is_file():
            raise ValueError('请先运行本地文件盘点，生成 local_linkage.csv')
        script = ROOT / 'scripts/ledger_review/prepare_ledger_review.py'
        output = REPORT
    else:
        raise ValueError('未知审核步骤')
    try:
        if step == 'anomalies':
            # Files can be quarantined after the previous inventory. Rebuild it
            # before syncing DOI-CIF links so stale paths never block review.
            refreshed = subprocess.run([sys.executable, str(ROOT / 'scripts/build_local_linkage_reconciled.py')],
                                       cwd=ROOT, capture_output=True, text=True, encoding='utf-8',
                                       errors='replace', timeout=300, check=False)
            if refreshed.returncode:
                raise ValueError('???????' + (refreshed.stderr or refreshed.stdout or '????')[-1600:])
        result = subprocess.run([sys.executable, str(script)], cwd=ROOT, capture_output=True,
                                text=True, encoding='utf-8', errors='replace', timeout=300, check=False)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('执行超过 300 秒；请检查终端并确认输出文件') from exc
    if result.returncode:
        raise ValueError((result.stderr or result.stdout or '执行失败')[-1600:])
    result_rows = []
    if output.is_file():
        with output.open(encoding='utf-8-sig', newline='') as stream:
            result_rows = list(csv.DictReader(stream))
    return {'output': str(output), 'log': result.stdout[-2000:], 'exists': output.is_file(),
            'count': len(result_rows), 'updated_at': output.stat().st_mtime if output.is_file() else None}



def publish_ledger(force=False):
    if not LINK_REPORT.is_file():
        raise ValueError('请先运行本地文件盘点')
    if not force:
        if not REPORT.is_file() or REPORT.stat().st_mtime < LINK_REPORT.stat().st_mtime:
            return {'blocked': True, 'stale': True, 'message': '异常列表尚未生成或早于本地盘点，请先生成异常列表并审核'}
        with REPORT.open(encoding='utf-8-sig', newline='') as stream:
            anomalies = list(csv.DictReader(stream))
        if anomalies:
            unresolved = sum(row.get('review_status') == 'needs_review' and not row.get('human_decision') for row in anomalies)
            return {'blocked': True, 'anomalies': len(anomalies), 'unresolved': unresolved,
                    'message': '总账仍有异常，请审核后确认是否强制发布'}
    script = ROOT / 'scripts/ledger_review/prepare_ledger_review.py'
    command = [sys.executable, str(script), '--publish']
    if force:
        command.append('--allow-unreviewed')
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=600, check=False)
    output = (result.stdout + '\n' + result.stderr)[-6000:]
    if result.returncode:
        if not force and 'active anomalies lack final decisions' in output:
            import re
            match = re.search(r'(\d+) active anomalies lack final decisions', output)
            return {'blocked': True, 'unresolved': int(match.group(1)) if match else None,
                    'message': 'Active anomalies still need review.', 'log': output}
        raise ValueError(output or 'Ledger publication failed')
    return {'published': True, 'forced': bool(force), 'log': output}

