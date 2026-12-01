#!/usr/bin/env python3
"""Sync reliable DOI-to-CIF-card links; leave unresolved cards to ledger review."""
import argparse
import csv
import json
import os
import tempfile
from pathlib import Path, PureWindowsPath

try:
    from scripts.merge_structures import _excluded
except ImportError:  # Direct script invocation
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from scripts.merge_structures import _excluded

PROJECT = Path(__file__).resolve().parents[2]
ROOT = PROJECT / 'rare_earth_cluster_skill'
DEFAULT_REPORT = PROJECT / 'data/list/local_linkage_reconciled/local_linkage.csv'
OUT = PROJECT / 'data/list/ledger_review/doi_cif_card_links.csv'
FIELDS = ['doi', 'cif_card']


def verified_shared_links(mapping):
    '''Assign one primary DOI to shared cards only after exact article identifiers agree.'''
    articles = {}
    for path in (ROOT / 'document_card').glob('*.json'):
        card = json.loads(path.read_text(encoding='utf-8-sig'))
        doi = str(card.get('doi') or '').strip().casefold()
        if doi:
            articles[doi] = card.get('list_of_rare_earth_compounds') or []
    added = []
    for path in (ROOT / 'cif_card').glob('*.json'):
        if path.name in mapping:
            continue
        card = json.loads(path.read_text(encoding='utf-8-sig'))
        dois = list(dict.fromkeys(d.strip().casefold() for d in card.get('dois') or []
                                  if isinstance(d, str) and d.strip().casefold().startswith('10.')))
        if len(dois) < 2 or not all(doi in articles for doi in dois):
            continue
        number = str(card.get('ccdc_number') or '').strip().casefold()
        refcode = str(card.get('refcode') or '').strip().casefold()
        if not (number or refcode):
            continue
        if not all(any(
                (number and number in {str(n).strip().casefold() for n in compound.get('ccdc_numbers') or []}) or
                (refcode and refcode in {str(r).strip().casefold() for r in compound.get('ccdc_refcodes') or []})
                for compound in articles[doi]) for doi in dois):
            continue
        mapping[path.name] = dois[0]
        added.append(path.name)
    return added


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, default=DEFAULT_REPORT)
    parser.add_argument('--check', action='store_true', help='validate without writing')
    parser.add_argument('--prune-missing', action='store_true', help='ignore report rows whose skill CIF card was deliberately removed')
    args = parser.parse_args()
    with args.report.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        if not {'doi', 'cif_card'} <= set(reader.fieldnames or ()):
            parser.error('report must contain doi and cif_card columns')
        mapping = {}
        for row in reader:
            doi = (row['doi'] or '').strip().lower()
            for source in row['cif_card'].split('|'):
                if not source:
                    continue
                if not doi.startswith('10.'):
                    raise ValueError(f'Missing/invalid DOI for CIF card: {source}')
                name = PureWindowsPath(source).name
                if not name.endswith('.json'):
                    raise ValueError(f'Invalid CIF card filename: {source}')
                if not (ROOT / 'cif_card' / name).is_file():
                    if args.prune_missing:
                        print(f'Skipping removed skill CIF card: {name}')
                        continue
                    raise ValueError(f'Missing skill CIF card: {source}; use --prune-missing after manual deletion')
                if name in mapping and mapping[name] != doi:
                    raise ValueError(f'Conflicting DOI assignments for {name}: {mapping[name]} / {doi}')
                mapping[name] = doi
    # Keep the provenance of retained CIF cards for excluded articles. The fresh
    # inventory omits excluded DOIs, but their original files are not deleted.
    excluded = _excluded(PROJECT / 'data/list/excluded_dois.csv')
    if excluded and OUT.is_file():
        with OUT.open(encoding='utf-8-sig', newline='') as stream:
            for old in csv.DictReader(stream):
                doi, name = (old.get('doi') or '').strip().casefold(), (old.get('cif_card') or '').strip()
                if doi in excluded and name and (ROOT / 'cif_card' / name).is_file():
                    if name in mapping and mapping[name] != doi:
                        raise ValueError(f'Excluded DOI CIF card has a new association: {name}')
                    mapping[name] = doi
    shared = verified_shared_links(mapping)
    if shared:
        print(f'Verified multi-DOI CIF cards ({len(shared)}): {sorted(shared)}')
    local = {p.name for p in (ROOT / 'cif_card').glob('*.json')}
    unresolved = sorted(local - set(mapping))
    if unresolved:
        # 总账构建会将这些卡片逐项列为异常；这里不能猜测 DOI。
        print(f'Unresolved CIF cards ({len(unresolved)}): {unresolved[:10]}; '
              'see local_linkage_reconciled/unlinked_local_files.csv and ledger review', flush=True)
    print(f'DOI-scoped CIF cards: {len(mapping)}; DOI groups: {len(set(mapping.values()))}')
    if args.check:
        if OUT.is_file():
            with OUT.open(encoding='utf-8-sig', newline='') as stream:
                saved = {row['cif_card']: row['doi'] for row in csv.DictReader(stream)}
            if saved != mapping:
                raise ValueError(f'{OUT} is stale; run sync_doi_links.py without --check')
        return
    OUT.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.doi_cif_card_links.', suffix='.csv', dir=OUT.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator='\n')
            writer.writeheader()
            writer.writerows({'doi': doi, 'cif_card': name} for name, doi in sorted(mapping.items()))
        os.replace(tmp, OUT)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


if __name__ == '__main__':
    main()
