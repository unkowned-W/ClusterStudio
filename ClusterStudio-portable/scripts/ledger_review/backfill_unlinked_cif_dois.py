"""Safely backfill DOI on currently unlinked CIF cards from local/CSD evidence.

LOCAL_ cards use the DOI in their source filename; numeric split-source names
use the parent CCDC deposition's DOI. CSD cards use their deposition number.
This script does not publish the product ledger or overwrite human decisions.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from scripts.ccdc_data import csd_sqlite_paths
from scripts.ledger_review.resolve_anomalies import ROOT, STRUCTURE, RUNS, active


def csd_dois(numbers):
    found = defaultdict(set)
    refs = defaultdict(set)
    if not numbers:
        return found, refs
    marks = ','.join('?' for _ in numbers)
    for database in csd_sqlite_paths():
        with sqlite3.connect(f'file:{database.as_posix()}?mode=ro', uri=True) as connection:
            query = (f'SELECT d.CCDCNumber, d.Refcode, p.DOI FROM DEPOSITION_INFO d '
                     f'JOIN ENTRY_PUBLICATION_LINKS l ON l.EntryId=d.EntryId '
                     f'JOIN PUBLICATIONS p ON p.Id=l.PublicationId '
                     f'WHERE d.CCDCNumber IN ({marks})')
            for number, refcode, doi in connection.execute(query, sorted(numbers)):
                if doi:
                    found[str(number)].add(str(doi).strip().lower())
                if refcode:
                    refs[str(number)].add(str(refcode).upper())
    return found, refs


def source_file(card):
    source = Path(str(card.get('source_cif') or '').replace('\\', '/'))
    if source.suffix.lower() != '.cif' or source.name != source.name.strip():
        raise ValueError(f'Invalid CIF source: {source}')
    direct = ROOT / source
    if direct.is_file():
        return direct
    candidates = [p for folder in (ROOT / 'cifs',)
                  if (p := folder / source.name).is_file()]
    if len(candidates) != 1:
        raise ValueError(f'Source CIF missing or ambiguous: {source} -> {candidates}')
    return candidates[0]


def plan():
    rows = active('cif_card_without_doi_link')
    article_dois = set()
    for path in (ROOT / 'rare_earth_cluster_skill/document_card').glob('*.json'):
        doi = str(json.loads(path.read_text(encoding='utf-8-sig')).get('doi') or '').lower()
        if doi:
            article_dois.add(doi)
    inputs = []
    numbers = set()
    for row in rows:
        name = Path(row['cif_card']).name
        if row['cif_card'] != f'cif_card/{name}':
            raise ValueError(f'Unexpected card path: {row["cif_card"]}')
        path = STRUCTURE / name
        card = json.loads(path.read_text(encoding='utf-8-sig'))
        if card.get('dois'):
            raise ValueError(f'Card already has DOI; refresh review before running: {path}')
        source = source_file(card)
        parent = source.stem.split('__', 1)[0]
        number = str(card.get('ccdc_number') or '').strip() or (parent if parent.isdigit() else '')
        if number:
            numbers.add(number)
        inputs.append((row, path, card, source, number))
    csd, refs = csd_dois(numbers)
    planned = []
    for row, path, card, source, number in inputs:
        name = source.stem.lower()
        local = str(card.get('refcode') or '').upper().startswith('LOCAL_')
        names = {doi for doi in article_dois if name == doi.replace('/', '_')
                 or (name.startswith(doi.replace('/', '_'))
                     and name[len(doi.replace('/', '_'))] in '._-')}
        # Source-only DOI: there is no article card yet, but the source is DOI-named.
        if not names and re.match(r'^10\.1002_ange\.\d+[-_]', name):
            names.add(re.match(r'^(10\.1002_ange\.\d+)[-_]', name).group(1).replace('_', '/', 1))
        deposited = csd.get(number, set())
        if local and name.startswith('10.'):
            choices, evidence = names, 'local_source_doi_filename'
        elif deposited:
            choices, evidence = deposited, 'csd_deposition_number'
        else:
            choices, evidence = names, 'source_doi_filename'
        if len(choices) != 1 or not next(iter(choices)).startswith('10.'):
            raise ValueError(f'Cannot resolve uniquely: {path.name}, source={source}, '
                             f'filename={sorted(names)}, CSD={sorted(deposited)}')
        doi = next(iter(choices))
        if not local and names and names != {doi}:
            raise ValueError(f'CSD and source disagree: {path.name}, {sorted(names)}, {doi}')
        planned.append(dict(card=path, source=source, doi=doi, evidence=evidence,
                            ccdc_number=number, csd_dois='|'.join(sorted(deposited)),
                            csd_refcodes='|'.join(sorted(refs.get(number, set()))),
                            note=('CSD publication DOI differs from this local SI DOI'
                                  if local and deposited and deposited != {doi} else ''),
                            review_id=row['review_id'], human_decision=row.get('human_decision', '')))
    return planned


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    planned = plan()
    print(f'Unlinked cards: {len(planned)}; uniquely resolved: {len(planned)}')
    for item in planned:
        if item['note'] or item['human_decision'] or item['doi'] not in {
                c['doi'] for c in planned if c['evidence'] != 'local_source_doi_filename'}:
            print(item['card'].name, item['doi'], item['evidence'], item['note'], item['human_decision'])
    if not args.execute:
        print('Preview only; no cards changed.')
        return
    folder = RUNS / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    backup = folder / 'cif_card_backups'
    backup.mkdir(parents=True, exist_ok=False)
    fields = ['cif_card', 'source_cif', 'doi', 'evidence', 'ccdc_number', 'csd_dois',
              'csd_refcodes', 'note', 'review_id', 'human_decision']
    with (folder / 'cif_doi_backfill.csv').open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows({**item, 'cif_card': str(item['card']), 'source_cif': str(item['source'])}
                         for item in planned)
    for item in planned:
        path = item['card']
        shutil.copy2(path, backup / path.name)
        card = json.loads(path.read_text(encoding='utf-8-sig'))
        if card.get('dois'):
            raise ValueError(f'Changed during backfill: {path}')
        card['dois'] = [item['doi']]
        temp = path.with_suffix('.json.tmp')
        temp.write_text(json.dumps(card, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        os.replace(temp, path)
    print('Updated', len(planned), 'cards; report and backups:', folder)


if __name__ == '__main__':
    main()



