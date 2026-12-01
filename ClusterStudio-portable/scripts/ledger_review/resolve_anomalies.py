"""Project-side, reviewable ledger repairs. No CSD imports in the notebook process."""
import csv
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

try:
    from .review_decisions import load as load_decisions, review_id
except ImportError:
    from review_decisions import load as load_decisions, review_id

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / 'data/list/ledger_review/ledger_review.csv'
ARTICLE = ROOT / 'rare_earth_cluster_skill/document_card'
STRUCTURE = ROOT / 'rare_earth_cluster_skill/cif_card'
CIFS = ROOT / 'cifs'
RUNS = ROOT / 'data/list/ledger_review/resolution_runs'


def read(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def write(path, data, fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(data)
    return path


def run_dir():
    path = RUNS / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    path.mkdir(parents=True, exist_ok=False)
    return path


def active(reason):
    return [r for r in read(REPORT) if r['reason'] == reason and r['review_id'] == review_id(r)]


def lookup(token, python=None, timeout=300):
    executable = str(python or os.environ.get('CSD_PYTHON', sys.executable))
    try:
        proc = subprocess.run([executable, str(Path(__file__).with_name('query_csd.py')), token],
                              capture_output=True, text=True, encoding='utf-8', errors='replace',
                              timeout=timeout, cwd=ROOT)
    except subprocess.TimeoutExpired:
        return 'timeout', [], f'Query exceeded {timeout} seconds'
    except OSError as exc:
        return 'blocked', [], str(exc)
    if proc.returncode:
        return 'blocked', [], (proc.stderr or proc.stdout)[-1000:]
    try:
        hits = json.loads(proc.stdout)
    except ValueError:
        return 'blocked', [], 'Invalid CSD output: ' + proc.stdout[-500:]
    return ('unique' if len(hits) == 1 else 'not_found' if not hits else 'ambiguous'), hits, ''


def local_cif(token, kind):
    """Find a nonempty local CIF by filename or a structure card's source."""
    value = token.upper() if kind == 'refcode' else token
    for path in CIFS.glob(f'{value}*.cif'):
        stem = path.stem.upper() if kind == 'refcode' else path.stem
        if (stem == value or stem.startswith(value + '_')) and path.stat().st_size:
            return path
    for card_path in STRUCTURE.glob('*.json'):
        card = json.loads(card_path.read_text(encoding='utf-8'))
        field = 'refcode' if kind == 'refcode' else 'ccdc_number'
        if str(card.get(field) or '').upper() != value:
            continue
        source = (ROOT / str(card.get('source_cif') or '')).resolve()
        if (source.is_relative_to(CIFS.resolve()) or source.is_relative_to((ROOT / 'data/list/flexible_cif_blocks').resolve())) and source.is_file() and source.stat().st_size:
            return source
    return None


def identifiers(row):
    if row['reason'] == 'reported_ccdc_without_local_cif':
        yield 'ccdc_number', row['ccdc_number'].strip()
    try:
        refs = json.loads(row.get('refcode') or '[]')
    except ValueError as exc:
        raise ValueError(f'Invalid refcode list in anomaly {row["review_id"]}') from exc
    if not isinstance(refs, list):
        raise ValueError(f'Invalid refcode list in anomaly {row["review_id"]}')
    for ref in refs:
        if str(ref).strip():
            yield 'refcode', str(ref).strip().upper()


def reusable_unique_hits(result_csv):
    """Reuse only exact, previously unique CCDC-number hits for current anomalies."""
    if not result_csv:
        return {}
    rows = read(result_csv)
    current = {r['review_id']: r for r in active('reported_ccdc_without_local_cif')}
    hits = {}
    for row in rows:
        source = current.get(row.get('review_id'))
        if (not source or row.get('status') != 'unique'
                or any(row.get(k) != source[k] for k in ('doi', 'compound_key', 'ccdc_number'))):
            continue
        kind = row.get('query_kind', 'ccdc_number')
        token = row.get('query_value', row.get('ccdc_number', ''))
        ref = row.get('matched_refcode') or row.get('refcodes', '')
        number = row.get('matched_ccdc_number') or row.get('ccdc_number', '')
        if (kind != 'ccdc_number' or token != source['ccdc_number'] or number != token
                or not re.fullmatch(r'[A-Z]{6}\d{0,2}', ref)):
            continue
        doi = row.get('csd_dois', '')
        if '|' in doi:
            continue
        hits[(row['review_id'], kind, token)] = dict(refcode=ref, ccdc_number=number, doi=doi)
    return hits


def normalized_doi(value):
    return re.sub(r'^https?://(?:dx\.)?doi\.org/', '', str(value or '').strip(), flags=re.I).casefold()


def resolve_ccdc_hits(number, doi, status, hits, detail):
    """Accept one exact CCDC hit; use the article DOI to break genuine ties."""
    if status not in ('unique', 'ambiguous'):
        return status, {}, detail
    valid = [hit for hit in hits if str(hit.get('ccdc_number') or '') == number
             and re.fullmatch(r'[A-Z]{6}\d{0,2}', str(hit.get('refcode') or '').upper())]
    matching = [hit for hit in valid if normalized_doi(hit.get('doi'))
                and normalized_doi(hit.get('doi')) == normalized_doi(doi)]
    if len(valid) == 1 and len(hits) == 1:
        hit = valid[0]
        if hit.get('doi') and normalized_doi(hit['doi']) != normalized_doi(doi):
            return 'doi_conflict', {}, 'CSD DOI differs from article card DOI'
        return 'unique', hit, detail
    if len(matching) == 1 and len(hits) > 1:
        return 'doi_resolved', matching[0], 'Selected the only candidate matching CCDC number and article DOI'
    return 'ambiguous' if len(hits) > 1 else 'conflict', {}, 'No single verifiable CCDC/refcode/DOI match'


def missing_article_refcodes():
    """Include article compounds with CCDC numbers but no refcode, even with local CIFs."""
    for path in sorted(ARTICLE.glob('*.json')):
        card = json.loads(path.read_text(encoding='utf-8'))
        doi = str(card.get('doi') or '')
        for index, compound in enumerate(card.get('list_of_rare_earth_compounds') or []):
            if compound.get('ccdc_refcodes'):
                continue
            for value in compound.get('ccdc_numbers') or []:
                number = str(value).strip()
                if not number:
                    continue
                row = dict(reason='article_missing_refcode', doi=doi,
                           compound_key=f'{doi}#compound[{index}]', ccdc_number=number,
                           refcode='', cif_card='', candidate_cif_cards='', article_card=path.name)
                row['review_id'] = review_id(row)
                yield row


def missing_cifs(python=None, timeout=300, resume_csv=None):
    """Query missing CIFs and article refcodes in one reviewable result set."""
    reusable = reusable_unique_hits(resume_csv)
    folder, result, cache = run_dir(), [], {}
    seen = set()
    inputs = [(row, kind, token) for reason in ('reported_ccdc_without_local_cif',
              'reported_refcode_without_local_cif') for row in active(reason)
              for kind, token in identifiers(row)]
    supplemental = [(row, 'ccdc_number', row['ccdc_number']) for row in missing_article_refcodes()]
    existing = [item for item in supplemental if local_cif(item[2], 'ccdc')]
    existing_keys = {(row['compound_key'], token) for row, _, token in existing}
    inputs = existing + inputs + [item for item in supplemental
                                  if (item[0]['compound_key'], item[2]) not in existing_keys]
    for row, kind, token in inputs:
        key = (row['compound_key'], kind, token)
        if key in seen:
            continue
        seen.add(key)
        supplemental = row['reason'] == 'article_missing_refcode'
        cif = local_cif(token, 'refcode' if kind == 'refcode' else 'ccdc')
        valid = token.isascii() and token.isdigit() if kind == 'ccdc_number' else bool(re.fullmatch(r'[A-Z]{6}\d{0,2}', token))
        if token.startswith('LOCAL_'):
            status, hits, detail = 'local_identifier', [], 'Check local CIF and DOI linkage'
        elif cif and not supplemental:
            status, hits, detail = 'existing_local', [], 'CIF already exists locally'
        elif not valid:
            status, hits, detail = 'invalid', [], 'Invalid CSD identifier; review manually'
        elif (row['review_id'], kind, token) in reusable:
            status = 'unique'
            hits = [reusable[(row['review_id'], kind, token)]]
            detail = f'Reused unique hit from {resume_csv}'
        elif (kind, token) not in cache:
            cache[(kind, token)] = lookup(token, python, timeout)
            status, hits, detail = cache[(kind, token)]
        else:
            status, hits, detail = cache[(kind, token)]
        if status == 'not_found' and cif:
            status, detail = 'local_conflict', 'CSD has no hit, but a local CIF exists; review manually'
        if kind == 'ccdc_number':
            status, hit, detail = resolve_ccdc_hits(token, row['doi'], status, hits, detail)
        else:
            hit = hits[0] if status == 'unique' else {}
        result.append(dict(review_id=row['review_id'], reason=row['reason'], doi=row['doi'],
                           compound_key=row['compound_key'], article_card=row.get('article_card', ''),
                           query_kind=kind, query_value=token, status=status,
                           matched_refcode=hit.get('refcode', ''),
                           matched_ccdc_number=hit.get('ccdc_number', ''),
                           refcodes='|'.join(str(h.get('refcode') or '') for h in hits),
                           csd_dois='|'.join(str(h.get('doi') or '') for h in hits),
                           candidates_json=json.dumps(hits, ensure_ascii=False),
                           cif_file=str(cif) if cif else '', detail=detail))
    fields = ['review_id', 'reason', 'doi', 'compound_key', 'article_card', 'query_kind', 'query_value',
              'status', 'matched_refcode', 'matched_ccdc_number', 'refcodes', 'csd_dois',
              'candidates_json', 'cif_file', 'detail']
    write(folder / 'missing_cif_found.csv', [r for r in result if r['status'] in ('unique', 'doi_resolved')], fields)
    write(folder / 'missing_cif_not_found.csv', [r for r in result if r['status'] == 'not_found'], fields)
    write(folder / 'missing_cif_pending.csv', [r for r in result if r['status'] not in ('unique', 'doi_resolved', 'not_found')], fields)
    return write(folder / 'missing_cif_results.csv', result, fields)


def checked_results(result_csv):
    current = {r['review_id']: r for reason in ('reported_ccdc_without_local_cif',
               'reported_refcode_without_local_cif') for r in active(reason)}
    rows = read(result_csv)
    required = {'review_id', 'reason', 'doi', 'compound_key', 'query_kind', 'query_value',
                'status', 'matched_refcode', 'matched_ccdc_number', 'cif_file'}
    if rows and not required <= rows[0].keys():
        raise ValueError('Query result format is outdated; rerun missing_cifs')
    for row in rows:
        if row['reason'] == 'article_missing_refcode':
            source = dict(reason=row['reason'], doi=row['doi'], compound_key=row['compound_key'],
                          ccdc_number=row['query_value'], refcode='', cif_card='',
                          candidate_cif_cards='', article_card=row.get('article_card', ''))
            name = source['article_card']
            if (not name or name != Path(name).name or not name.endswith('.json')
                    or row['query_kind'] != 'ccdc_number' or review_id(source) != row['review_id']):
                raise ValueError(f'Stale article/query result: {row["review_id"]}')
            path, _, _ = article_compound(row, row['query_value'])
            if path.name != name:
                raise ValueError(f'Stale article/query result: {row["review_id"]}')
        else:
            source = current.get(row['review_id'])
            if (not source or any(source[k] != row[k] for k in ('reason', 'doi', 'compound_key'))
                    or (row['query_kind'], row['query_value']) not in set(identifiers(source))):
                raise ValueError(f'Stale anomaly/query result: {row["review_id"]}')
        if row['status'] == 'doi_resolved' and row['query_kind'] != 'ccdc_number':
            raise ValueError('DOI resolution requires a CCDC-number query')
        if row['status'] in ('unique', 'doi_resolved') and row['query_kind'] == 'ccdc_number':
            hits = json.loads(row.get('candidates_json') or '[]')
            if not hits and row['status'] == 'unique' and row.get('detail', '').startswith('Reused unique hit'):
                hits = [dict(refcode=row['matched_refcode'], ccdc_number=row['matched_ccdc_number'],
                             doi=row.get('csd_dois', ''))]
            status, hit, _ = resolve_ccdc_hits(row['query_value'], row['doi'],
                                               'unique' if len(hits) == 1 else 'ambiguous', hits, '')
            if (status != row['status'] or str(hit.get('refcode') or '').upper() != row['matched_refcode'].upper()
                    or str(hit.get('ccdc_number') or '') != row['matched_ccdc_number']):
                raise ValueError(f'Invalid saved CSD match: {row["review_id"]}')
    return rows


def export_found_cifs(result_csv, python=None, timeout=300, execute=False):
    """Export verified hits, then fill article refcodes only after a usable CIF exists."""
    from scripts.export_cifs import _run_worker
    rows, targets = checked_results(result_csv), {}
    for row in rows:
        if row['status'] not in ('unique', 'doi_resolved') or (row['cif_file'] and row['reason'] != 'article_missing_refcode'):
            continue
        ref, number = row['matched_refcode'].upper(), row['matched_ccdc_number']
        if not re.fullmatch(r'[A-Z]{6}\d{0,2}', ref):
            continue
        if row['query_kind'] == 'ccdc_number':
            if number and number != row['query_value']:
                continue
            number = row['query_value']
            article_compound(row, number)
        if not number.isdigit():
            number = ''
        if row['query_kind'] == 'ccdc_number':
            article_compound(row, number)
        targets.setdefault((number, ref), []).append(row)
    number_counts = {}
    for number, _ in targets:
        number_counts[number] = number_counts.get(number, 0) + 1
    output = []
    for (number, ref), grouped in targets.items():
        row = grouped[0]
        existing_supplemental = [r for r in grouped if r['reason'] == 'article_missing_refcode' and r['cif_file']]
        if existing_supplemental:
            evidence = local_cif(number, 'ccdc')
            if not evidence or any(Path(r['cif_file']).resolve() != evidence.resolve() for r in existing_supplemental):
                output.append(dict(review_ids='|'.join(r['review_id'] for r in grouped),
                                   query_kind=row['query_kind'], query_value=row['query_value'],
                                   ccdc_number=number, refcode=ref, status='local_conflict',
                                   cif_file='', refcodes_filled=0, detail='Original local CIF evidence changed'))
                continue
            if execute:
                updated = fill_article_refcodes(existing_supplemental, ref, number, Path(result_csv).parent)
                status = 'verified_local'
            else:
                updated, status = 0, 'would_fill_refcode'
            output.append(dict(review_ids='|'.join(r['review_id'] for r in existing_supplemental),
                               query_kind=row['query_kind'], query_value=row['query_value'],
                               ccdc_number=number, refcode=ref, status=status,
                               cif_file=str(evidence), refcodes_filled=updated, detail=''))
            grouped = [r for r in grouped if r not in existing_supplemental]
            if not grouped:
                continue
            row = grouped[0]
        base = CIFS / f'{number}.cif' if number else None
        variant = number and (number_counts[number] > 1 or
                              (row['query_kind'] == 'refcode' and base.is_file()))
        filename = f'{number}_{ref}.cif' if variant else f'{number or ref}.cif'
        dest = CIFS / filename
        exact = local_cif(ref, 'refcode')
        conflicting = (local_cif(number, 'ccdc') if number and not exact and not variant
                       and row['query_kind'] == 'ccdc_number' else None)
        if exact:
            status, path, detail = 'skipped_existing', str(exact), ''
        elif conflicting or (dest.is_file() and dest.stat().st_size):
            status, path, detail = 'local_conflict', str(conflicting or dest), 'Existing CIF is not verified for this refcode'
        elif execute:
            CIFS.mkdir(parents=True, exist_ok=True)
            outcome = _run_worker({'ccdc_number': number, 'refcode': ref}, CIFS, False,
                                  str(python or os.environ.get('CSD_PYTHON', sys.executable)),
                                  timeout, lookup_by='refcode', filename=filename)
            status, path, detail = outcome['status'], outcome.get('file', ''), outcome.get('detail', '')
        else:
            status, path, detail = 'would_export', str(dest), ''
        updated = 0
        if execute and status in ('exported', 'skipped_existing'):
            cif = Path(path)
            if not cif.is_file() or not cif.stat().st_size:
                status, detail = 'failed', 'Export did not produce a nonempty CIF'
            else:
                updated = fill_article_refcodes(grouped, ref, number, Path(result_csv).parent)
        output.append(dict(review_ids='|'.join(r['review_id'] for r in grouped),
                           query_kind=row['query_kind'], query_value=row['query_value'],
                           ccdc_number=number, refcode=ref, status=status, cif_file=path,
                           refcodes_filled=updated, detail=detail))
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    return write(Path(result_csv).parent / f'cif_export_results_{stamp}.csv', output,
                 ['review_ids', 'query_kind', 'query_value', 'ccdc_number', 'refcode',
                  'status', 'cif_file', 'refcodes_filled', 'detail'])


def article_compound(row, number):
    path, card = article_for(row['doi'])
    match = re.fullmatch(r'.+#compound\[(\d+)\]', row['compound_key'])
    if not match or not card.get('list_of_rare_earth_compounds'):
        raise ValueError(f'Invalid compound key: {row["compound_key"]}')
    index = int(match.group(1))
    compounds = card['list_of_rare_earth_compounds']
    if index >= len(compounds) or sum(str(value) == number for value in
                                      compounds[index].get('ccdc_numbers') or []) != 1:
        raise ValueError(f'Stale article CCDC number: {path}: {number}')
    return path, card, index


def fill_article_refcodes(rows, ref, number, folder):
    planned = {}
    for row in rows:
        if row['query_kind'] != 'ccdc_number':
            continue
        path, card, index = article_compound(row, number)
        if ref not in (card['list_of_rare_earth_compounds'][index].get('ccdc_refcodes') or []):
            planned.setdefault(path, set()).add(index)
    if not planned:
        return 0
    backup = folder / 'article_backups'
    backup.mkdir(exist_ok=True)
    for path, indices in planned.items():
        if not (backup / path.name).exists():
            shutil.copy2(path, backup / path.name)
        card = json.loads(path.read_text(encoding='utf-8'))
        for index in indices:
            refs = card['list_of_rare_earth_compounds'][index].setdefault('ccdc_refcodes', [])
            if ref not in refs:
                refs.append(ref)
        staged = path.with_suffix('.json.tmp')
        staged.write_text(json.dumps(card, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        staged.replace(path)
    return sum(map(len, planned.values()))


def article_for(doi):
    matches = [(p, c) for p in ARTICLE.glob('*.json')
               if (c := json.loads(p.read_text(encoding='utf-8'))).get('doi', '').casefold() == doi.casefold()]
    if len(matches) != 1:
        raise ValueError(f'Expected one article card for {doi}; found {len(matches)}')
    return matches[0]


def remove_numbers(result_csv, execute=False, auto_no_hit=True):
    """Remove only exact no-hit identifier values from fresh article cards."""
    planned = {}
    for row in checked_results(result_csv):
        if row['status'] != 'not_found' or row['cif_file']:
            continue
        kind, value = row['query_kind'], row['query_value']
        if kind not in ('ccdc_number', 'refcode') or local_cif(value, 'refcode' if kind == 'refcode' else 'ccdc'):
            continue
        path, card = article_for(row['doi'])
        match = re.fullmatch(r'.+#compound\[(\d+)\]', row['compound_key'])
        if not match:
            raise ValueError('Invalid compound key')
        index = int(match.group(1))
        field = 'ccdc_numbers' if kind == 'ccdc_number' else 'ccdc_refcodes'
        values = card['list_of_rare_earth_compounds'][index].get(field) or []
        if sum(str(item).upper() == value.upper() for item in values) != 1:
            raise ValueError(f'Identifier missing/duplicated: {path}: {value}')
        planned.setdefault(path, []).append((row['review_id'], index, field, value))
    if execute and planned:
        backup = Path(result_csv).parent / 'article_backups'
        backup.mkdir(exist_ok=True)
        for path, edits in planned.items():
            if not (backup / path.name).exists():
                shutil.copy2(path, backup / path.name)
            card = json.loads(path.read_text(encoding='utf-8'))
            for _, index, field, value in edits:
                compound = card['list_of_rare_earth_compounds'][index]
                compound[field] = [item for item in compound[field] if str(item).upper() != value.upper()]
            staged = path.with_suffix('.json.tmp')
            staged.write_text(json.dumps(card, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            staged.replace(path)
    return [(rid, str(p), i, field, value) for p, edits in planned.items()
            for rid, i, field, value in edits]


def fill_dois(python=None, timeout=300, execute=False):
    """Exact refcode and one nonconflicting DOI; source cards drive linkage refresh."""
    folder, result, cache = run_dir(), [], {}
    for row in active('cif_card_without_doi_link'):
        name = Path(row['cif_card']).name
        if row['cif_card'] != f'cif_card/{name}' or not name.endswith('.json'):
            raise ValueError(f'Unsafe card path: {row["cif_card"]}')
        path = STRUCTURE / name
        card = json.loads(path.read_text(encoding='utf-8'))
        ref = str(card.get('refcode') or '').upper()
        if ref not in cache:
            cache[ref] = lookup(ref, python, timeout) if re.fullmatch(r'[A-Z]{6}\d{0,2}', ref) else ('invalid', [], 'Invalid refcode')
        status, hits, detail = cache[ref]
        hit = hits[0] if status == 'unique' else {}
        doi = str(hit.get('doi') or '').strip().lower()
        existing = {str(d).strip().lower() for d in card.get('dois') or [] if str(d).strip()}
        if status == 'unique' and (hit['refcode'].upper() != ref or not doi.startswith('10.') or
                                   (str(card.get('ccdc_number') or '') and
                                    str(card['ccdc_number']) != str(hit['ccdc_number'])) or
                                   (existing and existing != {doi})):
            status, detail = 'conflict', f'CSD refcode/number/DOI disagrees with card: {sorted(existing)}'
        updated = execute and status == 'unique' and not existing
        if updated:
            shutil.copy2(path, folder / name)
            card['dois'] = [doi]
            path.write_text(json.dumps(card, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        result.append(dict(review_id=row['review_id'], cif_card=row['cif_card'], refcode=ref,
                           ccdc_number=hit.get('ccdc_number', ''), doi=doi,
                           status=status, updated=updated, detail=detail))
    return write(folder / 'cif_doi_results.csv', result,
                 ['review_id', 'cif_card', 'refcode', 'ccdc_number', 'doi', 'status', 'updated', 'detail'])


def quarantine(execute=False):
    decisions = load_decisions()
    current = {r['review_id']: r for reason in ('cif_doi_without_article_card',
               'cif_card_without_compound_match') for r in active(reason)}
    planned = {}
    for rid, row in current.items():
        decision = decisions.get(rid, {})
        if decision.get('decision') != 'extra_cif' or any(
                decision.get(k, '') != row.get(k, '') for k in
                ('reason', 'doi', 'compound_key', 'ccdc_number', 'refcode', 'cif_card')):
            continue
        name = Path(row['cif_card']).name
        if row['cif_card'] != f'cif_card/{name}' or not name.endswith('.json'):
            raise ValueError(f'Unsafe card path: {row["cif_card"]}')
        card_path = STRUCTURE / name
        card = json.loads(card_path.read_text(encoding='utf-8'))
        cif = (ROOT / str(card.get('source_cif') or '').replace('\\', '/')).resolve()
        if cif.parent not in {CIFS.resolve(), (ROOT / 'data/list/flexible_cif_blocks').resolve()} or not cif.is_file():
            raise ValueError(f'Missing/unsafe source_cif for {name}: {cif}')
        planned[name] = (rid, card_path, cif)
    references = {}
    for path in STRUCTURE.glob('*.json'):
        source = json.loads(path.read_text(encoding='utf-8')).get('source_cif') or ''
        if source:
            cif = (ROOT / source.replace('\\', '/')).resolve()
            references.setdefault(cif, set()).add(path.name)
    for name, (_, _, cif) in planned.items():
        if references.get(cif, set()) - set(planned):
            raise ValueError(f'Source CIF still referenced by other cards: {cif}')
    folder = run_dir()
    result = [dict(review_id=rid, cif_card=str(card), cif=str(cif),
                   status='quarantined' if execute else 'would_quarantine')
              for rid, card, cif in planned.values()]
    manifest = write(folder / 'quarantine_manifest.csv', result,
                     ['review_id', 'cif_card', 'cif', 'status'])
    if execute:
        for sub in ('cif_card', 'cifs', 'data/list/flexible_cif_blocks'):
            (folder / sub).mkdir(parents=True, exist_ok=True)
        for name, (_, card, _) in planned.items():
            shutil.move(str(card), str(folder / 'cif_card' / name))
        for cif in {entry[2] for entry in planned.values()}:
            shutil.move(str(cif), str(folder / cif.relative_to(ROOT.resolve())))
    return manifest

