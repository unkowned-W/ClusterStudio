"""Review-gated DOI exclusion. This does not delete or move original files."""
from __future__ import annotations
import csv
import hashlib
import json
import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from scripts.merge_structures import _excluded
import review_workflow

ROOT = Path(__file__).resolve().parent.parent
INVENTORY = ROOT / 'data/list/local_linkage_reconciled/local_linkage.csv'
EXCLUDED = ROOT / 'data/list/excluded_dois.csv'
BACKUPS = ROOT / 'data/list/review_quarantine/exclusion_backups'


def _current(doi):
    if not isinstance(doi, str) or not doi.lower().startswith('10.') or len(doi) > 255:
        raise ValueError('DOI 无效')
    if not INVENTORY.is_file():
        raise ValueError('请先生成本地盘点')
    with INVENTORY.open(encoding='utf-8-sig', newline='') as handle:
        row = next((r for r in csv.DictReader(handle) if r.get('doi', '').strip().casefold() == doi.casefold()), None)
    if row is None:
        raise ValueError('DOI 不在当前盘点中，请刷新盘点')
    rid = review_workflow.inventory_id('linked', row)
    decision = review_workflow.inventory_decisions().get(('linked', rid), {})
    if decision.get('decision') != 'excluded_article':
        raise ValueError('请先将该 DOI 保存为“多余文献”意见')
    return row, decision


def preview(payload):
    if not isinstance(payload, dict):
        raise ValueError('请求格式无效')
    doi = payload.get('doi')
    row, decision = _current(doi)
    if doi.casefold() in _excluded(EXCLUDED):
        raise ValueError('该 DOI 已在排除清单中')
    # Never silently discard another article's shared structure relationship.
    for path in (ROOT / 'rare_earth_cluster_skill/cif_card').glob('*.json'):
        card = json.loads(path.read_text(encoding='utf-8-sig'))
        declared = {str(d).strip().casefold() for d in card.get('dois') or []}
        if doi.casefold() in declared and len(declared) > 1:
            raise ValueError(f'{path.name} 同时属于其他 DOI，请先核对共享结构，暂不能排除整篇文献')
    existing = EXCLUDED.read_bytes() if EXCLUDED.exists() else b''
    signature = hashlib.sha256(json.dumps([row, decision, hashlib.sha256(existing).hexdigest()], sort_keys=True).encode()).hexdigest()
    return {'doi': doi.casefold(), 'token': signature, 'files_kept': [row.get(k, '') for k in ('pdf','md','article_card','cif','cif_card') if row.get(k)],
            'message': '写入 excluded_dois.csv；不删除或移动原文件。新筛选/下载将跳过该 DOI；重新盘点及生成异常列表后才更新审核结果。旧批次 scope 可能过期。'}


def execute(payload):
    plan = preview(payload)
    if payload.get('token') != plan['token']:
        raise ValueError('排除预览已过期，请重新核对')
    EXCLUDED.parent.mkdir(parents=True, exist_ok=True)
    existing = EXCLUDED.read_bytes() if EXCLUDED.exists() else None
    if existing is not None:
        with EXCLUDED.open(encoding='utf-8-sig', newline='') as handle:
            reader = csv.DictReader(handle)
            fields = list(reader.fieldnames or [])
            old = list(reader)
        if 'doi' not in fields:
            raise ValueError('排除清单缺少 doi 列')
    else:
        fields, old = ['doi', 'reason'], []
    record = {k: '' for k in fields}
    record['doi'] = plan['doi']
    if 'reason' in fields:
        record['reason'] = '人工审核：多余文献'
    if 'note' in fields:
        record['note'] = _current(plan['doi'])[1].get('note', '')
    if existing is not None:
        BACKUPS.mkdir(parents=True, exist_ok=True)
        backup = BACKUPS / (datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '_excluded_dois.csv')
        shutil.copy2(EXCLUDED, backup)
    else:
        backup = None
    name = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8-sig', newline='', dir=EXCLUDED.parent, delete=False) as handle:
            name = handle.name
            writer = csv.DictWriter(handle, fieldnames=fields, extrasaction='ignore')
            writer.writeheader(); writer.writerows([*old, record])
        os.replace(name, EXCLUDED)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)
    return {'excluded': True, 'doi': plan['doi'], 'output': str(EXCLUDED), 'backup': str(backup) if backup else ''}
