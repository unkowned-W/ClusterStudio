"""Explicit, reversible isolation of manually reviewed surplus files."""
from __future__ import annotations
import csv
import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path

from scripts.ledger_review.review_decisions import review_id, load as ledger_decisions
import review_workflow

ROOT = Path(__file__).resolve().parent.parent
INVENTORY = ROOT / 'data/list/local_linkage_reconciled'
REPORT = ROOT / 'data/list/ledger_review/ledger_review.csv'
ARCHIVE = ROOT / 'data/list/review_quarantine'
CARDS = ROOT / 'rare_earth_cluster_skill/cif_card'
ALLOWED = {ROOT / 'cifs', ROOT / 'data/list/flexible_cif_blocks',
           ROOT / 'rare_earth_cluster_skill/cif_card',
           ROOT / 'rare_earth_cluster_skill/document_card',
           ROOT / 'documents/main text', ROOT / 'documents/main text/md',
           ROOT / 'documents/review', ROOT / 'documents/review/md'}


def _rows(path):
    if not path.is_file():
        raise ValueError('盘点或异常报告不存在，请先生成报告')
    with path.open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def _safe(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.resolve().parent not in {p.resolve() for p in ALLOWED}:
        raise ValueError(f'文件不存在或不在允许的工作目录：{path}')
    if path.suffix.lower() not in {'.pdf', '.md', '.cif', '.json'}:
        raise ValueError('不支持隔离此文件类型')
    return path.resolve()


def _source(card_path):
    card = json.loads(card_path.read_text(encoding='utf-8-sig'))
    source = str(card.get('source_cif') or '').replace('\\', '/')
    if not source or Path(source).is_absolute() or '..' in Path(source).parts:
        raise ValueError('CIF card 的 source_cif 无法安全定位')
    cif = _safe(ROOT / source)
    if cif.suffix.lower() != '.cif' or cif.parent not in {(ROOT / 'cifs').resolve(), (ROOT / 'data/list/flexible_cif_blocks').resolve()}:
        raise ValueError('CIF 来源不在预期目录')
    return cif


def _plan(payload):
    if not isinstance(payload, dict):
        raise ValueError('隔离请求无效')
    kind, rid = payload.get('kind'), payload.get('id')
    if not isinstance(rid, str):
        raise ValueError('请选择有效记录')
    if kind == 'anomaly':
        row = next((r for r in _rows(REPORT) if r.get('review_id') == rid and review_id(r) == rid), None)
        decision = ledger_decisions().get(rid, {})
        if not row or row.get('reason') not in {'cif_doi_without_article_card', 'cif_card_without_compound_match'} or decision.get('decision') != 'extra_cif' or any(decision.get(k, '') != row.get(k, '') for k in ('reason', 'doi', 'compound_key', 'ccdc_number', 'refcode', 'cif_card')):
            raise ValueError('异常已变化或尚未保存“多余 CIF”意见')
        name = row.get('cif_card', '')
        if not name.startswith('cif_card/') or '/' in name[len('cif_card/'):]:
            raise ValueError('CIF card 路径不安全')
        card = _safe(CARDS / name[len('cif_card/'):])
        paths = [card, _source(card)]
    elif kind == 'inventory':
        row = next((r for r in _rows(INVENTORY / 'unlinked_local_files.csv') if review_workflow.inventory_id('unlinked', r) == rid), None)
        decision = review_workflow.inventory_decisions().get(('unlinked', rid), {})
        if not row or not decision or decision.get('decision') not in {'extra_cif', 'excluded_article'}:
            raise ValueError('盘点记录已变化或尚未保存多余文件意见')
        path = _safe(row['path'])
        expected = {'extra_cif': {'cif', 'cif_card'}, 'excluded_article': {'pdf', 'md', 'article_card'}}[decision['decision']]
        if row.get('file_type') not in expected or path.suffix.lower() not in ({'cif': {'.cif'}, 'cif_card': {'.json'}, 'pdf': {'.pdf'}, 'md': {'.md'}, 'article_card': {'.json'}}[row['file_type']]):
            raise ValueError('意见与文件类型不匹配；请先核对盘点记录')
        paths = [path]
        if row['file_type'] == 'cif_card':
            paths.append(_source(path))
    else:
        raise ValueError('仅支持异常 CIF 或未关联文件的逐条隔离')
    paths = list(dict.fromkeys(paths))
    for cif in (p for p in paths if p.suffix.lower() == '.cif'):
        import re
        blocks = re.findall(r'(?im)^\s*data_\S+', cif.read_text(encoding='utf-8-sig', errors='replace'))
        if len(blocks) > 1:
            raise ValueError('来源 CIF 含多个 data block；请先分离并核对引用，不能整文件隔离')
    # Neither a DOI linkage nor another live structure card may still use a selected file.
    for linked in _rows(INVENTORY / 'local_linkage.csv'):
        for field in ('pdf', 'md', 'article_card', 'cif', 'cif_card'):
            if any(str(p).casefold() in {str(Path(s).resolve()).casefold() for s in (linked.get(field) or '').split('|') if s} for p in paths):
                if kind == 'inventory':
                    raise ValueError('文件已关联 DOI，请先刷新盘点并核对关联，不能作为未关联文件隔离')
    if kind == 'anomaly':
        other_dois = {r['doi'] for r in _rows(INVENTORY / 'local_linkage.csv') if r.get('doi') != row.get('doi')
                      and any(str(p).casefold() in {str(Path(s).resolve()).casefold() for s in (r.get(f) or '').split('|') if s}
                              for p in paths for f in ('cif', 'cif_card'))}
        if other_dois:
            raise ValueError('CIF 同时关联其他 DOI，不能隔离：' + ', '.join(sorted(other_dois)))
    cif_paths = {p for p in paths if p.suffix.lower() == '.cif'}
    for card in CARDS.glob('*.json'):
        if card.resolve() in paths:
            continue
        data = json.loads(card.read_text(encoding='utf-8-sig'))
        source = str(data.get('source_cif') or '').replace('\\', '/')
        if source and (ROOT / source).resolve() in cif_paths:
            raise ValueError(f'来源 CIF 仍由其他 card 引用：{card.name}')
    return paths


def preview(payload):
    paths = _plan(payload)
    signatures = [(str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in paths]
    fingerprint = hashlib.sha256(json.dumps([payload.get('kind'), payload.get('id'), signatures], ensure_ascii=False).encode()).hexdigest()
    affected = sorted({r['doi'] for r in _rows(INVENTORY / 'local_linkage.csv')
                       if any(str(p).casefold() in {str(Path(s).resolve()).casefold() for s in (r.get(f) or '').split('|') if s}
                              for p in paths for f in ('cif', 'cif_card'))})
    return {'files': [str(p) for p in paths], 'token': fingerprint, 'affected_dois': affected,
            'message': '仅隔离列出的文件，不永久删除；隔离后请重新盘点并生成异常列表。' +
            ('受影响 DOI：' + ', '.join(affected) + '。结构总表仍可能引用它们，需继续核对或处理由此产生的缺失 CIF 异常。' if affected else '')}


def execute(payload):
    plan = preview(payload)
    if payload.get('token') != plan['token']:
        raise ValueError('预览已过期，请重新预览并确认')
    folder = ARCHIVE / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    folder.mkdir(parents=True, exist_ok=False)
    manifest = {'kind': payload['kind'], 'id': payload['id'], 'files': plan['files'],
                'note': '移回原位置后需重新盘点并生成异常报告'}
    (folder / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    moved = []
    try:
        for source in map(Path, plan['files']):
            destination = folder / source.relative_to(ROOT.resolve())
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(destination))
            moved.append((source, destination))
    except Exception:
        for source, destination in reversed(moved):
            shutil.move(str(destination), str(source))
        raise
    return {'archived': True, 'folder': str(folder), 'files': plan['files']}



