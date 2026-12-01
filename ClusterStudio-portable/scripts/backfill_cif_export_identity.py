"""Backfill missing CIF-card CCDC numbers only from verified query export logs.

Dry-run by default; --execute backs up each card before making an atomic edit.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from scripts.cif_export_provenance import ROOT, exported_identities, checked_identity
from scripts.extract_cif_structures import flexible_identity

REVIEW = ROOT / 'data/list/ledger_review/ledger_review.csv'
LINKS = ROOT / 'data/list/ledger_review/doi_cif_card_links.csv'
CARDS = ROOT / 'rare_earth_cluster_skill/cif_card'
BACKUPS = ROOT / 'data/list/cif_identity_backups'


def plan():
    with REVIEW.open(encoding='utf-8-sig', newline='') as stream:
        anomalies = [r for r in csv.DictReader(stream) if r['reason'] == 'reported_ccdc_without_local_cif']
    with LINKS.open(encoding='utf-8-sig', newline='') as stream:
        links = {r['cif_card']: r['doi'].casefold() for r in csv.DictReader(stream)}
    identities = exported_identities()
    ready, errors = {}, []
    for row in anomalies:
        try:
            refcodes = json.loads(row['refcode'])
            if not isinstance(refcodes, list) or len(refcodes) != 1:
                raise ValueError('refcode 不唯一')
            ref = refcodes[0]
            card_path = CARDS / f'{ref}.json'
            card = json.loads(card_path.read_text(encoding='utf-8-sig'))
            if card.get('refcode') != ref or links.get(card_path.name) != row['doi'].casefold():
                raise ValueError('CIF card refcode 或 DOI 映射不一致')
            cif_path = (ROOT / card['source_cif']).resolve()
            if cif_path.parent != (ROOT / 'cifs').resolve() or not cif_path.is_file():
                raise ValueError('来源 CIF 不在 cifs 目录或不存在')
            parsed_ref, parsed_number, _, _ = flexible_identity(cif_path)
            number, record = checked_identity(cif_path, parsed_ref, parsed_number, identities)
            if parsed_ref != ref or not record or record['source'] != 'query':
                raise ValueError('缺少一致的批量查询导出记录')
            if record['ccdc_number'] != row['ccdc_number'] or record['doi'].casefold() != row['doi'].casefold():
                raise ValueError('查询记录的 CCDC 或 DOI 与异常项不一致')
            existing = card.get('ccdc_number')
            if existing and str(existing) != number:
                raise ValueError('CIF card 已有不同 CCDC 编号')
            if not existing:
                ready[card_path] = (number, card)
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            errors.append({'doi': row['doi'], 'ccdc_number': row['ccdc_number'], 'error': str(exc)})
    return ready, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    ready, errors = plan()
    print(json.dumps({'ready': {p.name: v[0] for p, v in ready.items()}, 'errors': errors}, ensure_ascii=False, indent=2))
    if not args.execute or errors or not ready:
        return 1 if args.execute and errors else 0
    backup = BACKUPS / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    backup.mkdir(parents=True, exist_ok=False)
    for path, (number, card) in ready.items():
        shutil.copy2(path, backup / path.name)
        card['ccdc_number'] = number
        fd, name = tempfile.mkstemp(dir=path.parent, prefix='.cif-identity-', suffix='.tmp')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                json.dump(card, stream, ensure_ascii=False, indent=2)
                stream.write('\n')
            os.replace(name, path)
        finally:
            if os.path.exists(name):
                os.unlink(name)
    print(f'已补齐 {len(ready)} 张 CIF card，原件备份：{backup}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
