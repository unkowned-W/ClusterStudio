"""Conservative, previewable enrichment of existing CIF cards from article cards."""
import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path

from scripts.extract_cif_structures import catalog, paper_compounds, paper_identifiers, matching_dois
from card_workflow import ROOT, CARDS

CIFS = CARDS / 'cif_card'
DOCUMENTS = CARDS / 'document_card'
BACKUPS = ROOT / 'data' / 'list' / 'cif_link_backups'


def _metadata():
    for name in ('structures.csv', 'cluster_complex.csv'):
        path = ROOT / 'data' / 'list' / name
        if path.is_file():
            return path
    return None


def _digest():
    digest = hashlib.sha256()
    files = list(CIFS.glob('*.json')) + list(DOCUMENTS.glob('*.json'))
    meta = _metadata()
    if meta:
        files.append(meta)
    for path in sorted(files):
        stat = path.stat()
        digest.update(f'{path}:{stat.st_size}:{stat.st_mtime_ns};'.encode())
    return digest.hexdigest()


def _plan():
    compounds = paper_compounds(DOCUMENTS)
    identifiers = paper_identifiers(compounds)
    meta = _metadata()
    records = catalog(meta) if meta else {}
    rows, changes = [], []
    for path in sorted(CIFS.glob('*.json')):
        row = {'file': path.name, 'status': 'skipped', 'reason': ''}
        try:
            card = json.loads(path.read_text(encoding='utf-8-sig'))
            if not isinstance(card, dict):
                raise ValueError('Invalid card')
            if card.get('reviewed_link_basis') or card.get('reviewed_compound_keys'):
                row['reason'] = '人工确认关联，保留原结果'
            else:
                code = str(card.get('refcode') or '').upper()
                number = str(card.get('ccdc_number') or '').strip().removesuffix('.0')
                existing = card.get('dois') or []
                if not isinstance(existing, list):
                    row['reason'] = 'DOI 字段格式异常'
                else:
                    matched = matching_dois(code, number, compounds, identifiers, records)
                    old_compound = card.get('article_compound')
                    if isinstance(old_compound, dict) and matched and old_compound.get('doi', '').casefold() not in matched:
                        row['reason'] = '现有化合物关联与新 DOI 冲突，需人工审核'
                    elif existing and matched and set(d.casefold() for d in existing) != set(matched):
                        row['reason'] = '现有 DOI 与新匹配冲突，需人工审核'
                    elif not matched and not existing:
                        row['reason'] = '尚无无歧义的关联'
                    else:
                        updated = dict(card)
                        if not existing and matched:
                            updated['dois'] = matched
                        # Only add unambiguous association; leave descriptions, motifs and manual evidence intact.
                        if 'article_compound' not in updated and updated.get('dois'):
                            matches = []
                            for doi in updated['dois']:
                                for compound in compounds.get(doi.casefold(), []):
                                    codes = {str(c).upper() for c in compound.get('ccdc_refcodes', [])}
                                    numbers = {str(n).strip().removesuffix('.0') for n in compound.get('ccdc_numbers', [])}
                                    if code in codes or (not codes and number in numbers):
                                        matches.append({'doi': doi, 'formula': compound.get('formula'),
                                                        'compound_name': compound.get('compound_name'),
                                                        'match_basis': 'refcode' if code in codes else 'ccdc_number'})
                            if len(matches) == 1:
                                updated['article_compound'] = matches[0]
                        if updated == card:
                            row['reason'] = '关联已完整或尚无新增证据'
                        else:
                            row.update(status='ready', reason='补齐自动匹配关联', dois=updated.get('dois', []))
                            changes.append((path, updated))
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            row['reason'] = f'卡片无法处理：{exc}'
        rows.append(row)
    return rows, changes


def preview():
    rows, changes = _plan()
    return {'token': _digest(), 'ready': len(changes), 'skipped': len(rows)-len(changes), 'rows': rows}


def execute(token):
    if not isinstance(token, str) or token != _digest():
        raise ValueError('卡片或正文关联已变化，请重新预览')
    rows, changes = _plan()
    if token != _digest():
        raise ValueError('关联材料已变化，请重新预览')
    if changes:
        backup = BACKUPS / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        backup.mkdir(parents=True, exist_ok=False)
        for path, card in changes:
            shutil.copy2(path, backup / path.name)
            temp = path.with_suffix('.json.tmp')
            try:
                temp.write_text(json.dumps(card, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
    return {'updated': len(changes), 'skipped': len(rows)-len(changes), 'rows': rows,
            'backup': str(backup) if changes else ''}
