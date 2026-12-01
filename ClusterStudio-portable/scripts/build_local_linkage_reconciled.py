"""Rebuild a DOI-centered local ledger using preserved manual CIF decisions.

Does not modify the source ledger or the hand-annotated unlinked report.
"""
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from audit_local_links import DOI_FIELDS, UNLINKED_FIELDS, inventory

ROOT = Path(__file__).resolve().parent.parent
OLD = ROOT / 'data/list/local_linkage/unlinked_local_files.csv'
OUT = ROOT / 'data/list/local_linkage_reconciled'
BRIDGES = [ROOT / f'data/list/{name}' for name in (
    'external_cif_metadata.csv', 'cif_card_ready_metadata.csv',
    'cif_card_aligned_pending_metadata.csv')]


def read_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def write_csv(path, fields, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def values(row, field):
    return {item for item in row[field].split('|') if item}


def put(row, field, items):
    row[field] = '|'.join(sorted(items))


def main():
    rows, unresolved = inventory(
        ROOT / 'data/list/structures.csv', [ROOT / 'documents/main text'],
        [ROOT / 'documents/main text/md'], [ROOT / 'rare_earth_cluster_skill/document_card'],
        [ROOT / 'cifs'], [ROOT / 'rare_earth_cluster_skill/cif_card'], BRIDGES,
        excluded_csv=ROOT / 'data/list/excluded_dois.csv')
    by_doi = {row['doi']: row for row in rows}
    by_path = defaultdict(list)
    for card_path in (ROOT / 'rare_earth_cluster_skill/cif_card').glob('*.json'):
        card = json.loads(card_path.read_text(encoding='utf-8-sig'))
        source = Path(str(card.get('source_cif') or '').replace('\\', '/')).name.lower()
        if source:
            by_path[source].append((card_path, card))

    # No prior local-linkage report is normal on a fresh checkout.
    prior_unlinked = read_csv(OLD) if OLD.is_file() else []
    manual = {(item['file_type'], Path(item['path']).name.lower()): item
              for item in prior_unlinked if item.get('candidates') and '|' not in item['candidates']}
    decisions = []
    remaining = []
    for item in unresolved:
        kind = item['file_type']
        if kind not in ('cif', 'cif_card'):
            remaining.append(item)
            continue
        path = Path(item['path'])
        selected = manual.get((kind, path.name.lower()))
        evidence = ''
        if selected:
            doi = selected['candidates'].strip().lower()
            evidence = 'manual_candidate_in_previous_unlinked_report'
        elif kind == 'cif':
            matches = by_path.get(path.name.lower(), [])
            matches = [(cp, c) for cp, c in matches
                       if len(c.get('dois') or []) == 1
                       and (not item['identifier'].isdigit() or
                            str(c.get('ccdc_number') or '') == item['identifier'])]
            dois = {str(c['dois'][0]).strip().lower() for _, c in matches}
            if len(dois) == 1:
                doi = next(iter(dois))
                evidence = 'structure_card_source_cif_and_doi'
            else:
                remaining.append(item)
                continue
        else:
            remaining.append(item)
            continue
        if not doi.startswith('10.') or doi not in by_doi:
            remaining.append(item)
            continue
        row = by_doi[doi]
        field = 'cif' if kind == 'cif' else 'cif_card'
        target = str(ROOT / ('cifs' if kind == 'cif' else 'rare_earth_cluster_skill/cif_card') / path.name)
        if not Path(target).is_file():
            remaining.append(item)
            continue
        # A source file is assigned to exactly one DOI in the reconciled ledger.
        for other in rows:
            existing = values(other, field)
            if target in existing and other is not row:
                existing.remove(target)
                put(other, field, existing)
        put(row, field, values(row, field) | {target})
        if kind == 'cif_card':
            card = json.loads(Path(target).read_text(encoding='utf-8-sig'))
            source = Path(str(card.get('source_cif') or '').replace('\\', '/')).name
            source_path = ROOT / 'cifs' / source
            if source and source_path.is_file():
                for other in rows:
                    if other is not row and str(source_path) in values(other, 'cif'):
                        put(other, 'cif', values(other, 'cif') - {str(source_path)})
                put(row, 'cif', values(row, 'cif') | {str(source_path)})
        decisions.append({'file_type': kind, 'path': target, 'doi': doi, 'evidence': evidence})

    # The source structures.csv still has the known wrong DOI; correct only this derived report.
    wrong, right = '10.1038/s41929-019-0405-6', '10.1038/s41929-019-0405-5'
    if wrong in by_doi and right in by_doi:
        stale = by_doi[wrong]
        if not any(stale[field] for field in ('pdf', 'md', 'article_card', 'cif', 'cif_card')):
            by_doi[right]['ledger_rows'] += stale['ledger_rows']
            put(by_doi[right], 'notes', values(by_doi[right], 'notes') | {'source_ledger_doi_0405-6_corrected_to_0405-5_in_this_report'})
            del by_doi[wrong]
            decisions.append({'file_type': 'ledger_doi', 'path': str(ROOT / 'data/list/structures.csv'),
                              'doi': right, 'evidence': 'source_ledger_0405-6_corrected_in_derived_report_only'})

    for row in by_doi.values():
        cif, cards = values(row, 'cif'), values(row, 'cif_card')
        article, pdf, md = values(row, 'article_card'), values(row, 'pdf'), values(row, 'md')
        row['cif_without_card'] = 'yes' if cif and not article else ''
        row['cif_without_structure_card'] = 'yes' if cif and not cards else ''
        missing = set(values(row, 'card_number_without_cif'))
        missing = {n for n in missing if not any(re.match(r'^' + re.escape(n) + r'(?:_|\.)', Path(p).name) for p in cif)}
        put(row, 'card_number_without_cif', missing)
        flags = []
        if not article: flags.append('missing_article_card')
        if not pdf: flags.append('missing_pdf')
        if not md: flags.append('missing_md')
        if missing: flags.append('card_number_without_cif')
        if cif and not cards: flags.append('cif_without_structure_card')
        if cards and not cif: flags.append('structure_card_without_cif')
        row['status'] = '|'.join(flags) or 'linked'

    OUT.mkdir(parents=True, exist_ok=True)
    write_csv(OUT / 'local_linkage.csv', DOI_FIELDS, sorted(by_doi.values(), key=lambda r: r['doi']))
    write_csv(OUT / 'unlinked_local_files.csv', UNLINKED_FIELDS, remaining)
    write_csv(OUT / 'resolved_links.csv', ['file_type', 'path', 'doi', 'evidence'], decisions)
    print(f'DOI rows: {len(by_doi)}; resolved: {dict(Counter(x["evidence"] for x in decisions))}; remaining: {dict(Counter((x["file_type"], x["reason"]) for x in remaining))}')
    print(OUT)


if __name__ == '__main__':
    main()

