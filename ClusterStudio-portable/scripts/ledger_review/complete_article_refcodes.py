"""Review article compounds with CCDC numbers but no refcodes."""
import json
import re
import shutil
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from . import resolve_anomalies as resolver

RUNS = resolver.ROOT / 'data/list/ledger_review/refcode_runs'
FIELDS = ['card', 'doi', 'compound_index', 'ccdc_number', 'status',
          'matched_refcode', 'matched_ccdc_number', 'detail']


def scan():
    rows = []
    for path in sorted(resolver.ARTICLE.glob('*.json')):
        card = json.loads(path.read_text(encoding='utf-8'))
        for index, compound in enumerate(card.get('list_of_rare_earth_compounds') or []):
            if compound.get('ccdc_refcodes'):
                continue
            for number in compound.get('ccdc_numbers') or []:
                value = str(number).strip()
                if value:
                    rows.append(dict(card=path.name, doi=str(card.get('doi') or ''),
                                     compound_index=str(index), ccdc_number=value))
    return rows


def query(python=None, timeout=60, max_queries=20, resume_csv=None):
    """Query at most max_queries distinct numbers; preserve completed rows on resume."""
    if max_queries < 0:
        raise ValueError('max_queries must be nonnegative')
    previous, completed = {}, {}
    if resume_csv:
        for row in resolver.read(resume_csv):
            key = tuple(row[k] for k in FIELDS[:4])
            if key in previous:
                raise ValueError(f'Duplicate result row: {key}')
            previous[key] = row
            if row['status'] in ('unique', 'not_found', 'local_conflict'):
                number = row['ccdc_number']
                result = {k: row.get(k, '') for k in FIELDS[4:]}
                if result['status'] == 'unique' and (result['matched_ccdc_number'] != number or
                        not re.fullmatch(r'[A-Z]{6}[0-9]{0,2}', result['matched_refcode'])):
                    raise ValueError(f'Invalid cached CSD hit: {key}')
                if number in completed and completed[number] != result:
                    raise ValueError(f'Conflicting cached CSD hits: {number}')
                completed[number] = result
    rows, cache, used = [], {}, 0
    for item in scan():
        key = tuple(item[k] for k in FIELDS[:4])
        number = item['ccdc_number']
        if number in completed:
            result = completed[number]
        elif not re.fullmatch(r'[0-9]+', number):
            result = dict(status='invalid', detail='CCDC number is not numeric')
        elif number in cache:
            result = cache[number]
        elif used >= max_queries:
            result = dict(status='pending', detail='Run the next batch with resume_csv')
        else:
            used += 1
            status, hits, detail = resolver.lookup(number, python, timeout)
            hit = hits[0] if status == 'unique' else {}
            ref = str(hit.get('refcode') or '').upper()
            matched = str(hit.get('ccdc_number') or '')
            if status == 'unique' and (matched != number or not re.fullmatch(r'[A-Z]{6}[0-9]{0,2}', ref)):
                status, detail = 'conflict', 'CSD result has an unexpected CCDC number or refcode'
            if status == 'not_found' and resolver.local_cif(number, 'ccdc'):
                status, detail = 'local_conflict', 'CSD has no hit, but a local CIF exists; review manually'
            result = dict(status=status, matched_refcode=ref, matched_ccdc_number=matched, detail=detail)
            cache[number] = result
        rows.append({**item, **result})
    folder = RUNS / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    return resolver.write(folder / 'article_refcode_results.csv', rows, FIELDS)


def apply(result_csv, execute=False):
    """Preview or apply verified rows; never treat timeout/error as not_found."""
    current = [tuple(row[k] for k in FIELDS[:4]) for row in scan()]
    if len(current) != len(set(current)):
        raise ValueError('Duplicate CCDC number in a compound; review the card first')
    results = resolver.read(result_csv)
    planned, seen = defaultdict(list), set()
    by_compound = defaultdict(list)
    for row in results:
        key = tuple(row[k] for k in FIELDS[:4])
        if key in seen or key not in set(current):
            raise ValueError(f'Stale or duplicate result row: {key}')
        seen.add(key)
        by_compound[key[:3]].append(row)
    if execute and seen != set(current):
        raise ValueError('Result CSV is incomplete or stale; run query again before applying')
    for rows in by_compound.values():
        # A compound with multiple numbers must be resolved as a unit.
        if any(row['status'] not in ('unique', 'not_found') for row in rows):
            continue
        for row in rows:
            key = tuple(row[k] for k in FIELDS[:4])
            status, number = row['status'], row['ccdc_number']
            if status == 'unique':
                if (row['matched_ccdc_number'] != number or
                        not re.fullmatch(r'[A-Z]{6}[0-9]{0,2}', row['matched_refcode'])):
                    raise ValueError(f'Invalid unique hit: {key}')
                action = 'fill_refcode'
            else:
                if resolver.local_cif(number, 'ccdc'):
                    continue  # Local evidence conflicts with a negative CSD result.
                action = 'remove_ccdc'
            path = resolver.ARTICLE / row['card']
            if path.name != row['card'] or not path.is_file():
                raise ValueError(f'Unsafe or missing card: {row["card"]}')
            planned[path].append((int(row['compound_index']), number, action, row['matched_refcode']))
    changes = [(str(path), index, number, action, ref)
               for path, edits in planned.items() for index, number, action, ref in edits]
    if execute and planned:
        backup = Path(result_csv).parent / 'article_backups'
        backup.mkdir(exist_ok=False)
        for path, edits in planned.items():
            shutil.copy2(path, backup / path.name)
            card = json.loads(path.read_text(encoding='utf-8'))
            for index, number, action, ref in edits:
                compound = card['list_of_rare_earth_compounds'][index]
                if action == 'fill_refcode':
                    refs = compound.setdefault('ccdc_refcodes', [])
                    if ref not in refs:
                        refs.append(ref)
                else:
                    compound['ccdc_numbers'] = [value for value in compound['ccdc_numbers']
                                                if str(value) != number]
            staged = path.with_suffix('.json.tmp')
            staged.write_text(json.dumps(card, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            staged.replace(path)
    return changes
