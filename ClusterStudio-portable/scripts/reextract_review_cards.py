"""Build a DOI-scoped whole-card queue from human review observations."""
import csv
import hashlib
import json
from pathlib import Path

from scripts.ccdc_data import doi_filename, normalize_doi

NOTE_FIELDS = ('issue_type', 'manual_review_note', 'expected_structure_hint')


def prepare(root, review_csv, queue_path, metadata_rows=None):
    root, review_csv, queue_path = map(Path, (root, review_csv, queue_path))
    metadata_rows = {normalize_doi(doi).lower(): rows for doi, rows in (metadata_rows or {}).items()}
    with review_csv.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        if not {'doi', 'manual_review_note'} <= set(reader.fieldnames or ()):
            raise ValueError('Review CSV requires doi and manual_review_note columns')
        reviews = list(reader)
    if not reviews:
        raise ValueError('Review CSV has no DOI rows')
    previous = {}
    if queue_path.is_file():
        with queue_path.open(encoding='utf-8-sig', newline='') as stream:
            previous = {normalize_doi(row['doi']).lower(): row for row in csv.DictReader(stream)}
    rows, unavailable, seen = [], [], set()
    cards = root / 'rare_earth_cluster_skill' / 'document_card'
    for item in reviews:
        doi = normalize_doi(item.get('doi')).lower()
        if not doi or doi in seen:
            raise ValueError(f'Empty or duplicate DOI in review CSV: {doi!r}')
        seen.add(doi)
        notes = {key: (item.get(key) or '').strip() for key in NOTE_FIELDS}
        if not notes['manual_review_note']:
            raise ValueError(f'Missing manual_review_note for {doi}')
        stem = Path(doi_filename(doi)).stem
        card = cards / f'{stem}.json'
        md = root / 'documents/main text/md' / f'{stem}.md'
        md = md if md.is_file() else None
        pdf = root / 'documents/main text' / f'{stem}.pdf'
        pdf = pdf if pdf.is_file() else None
        if not card.is_file() or not (md or pdf):
            unavailable.append((doi, 'missing card' if not card.is_file() else 'missing main article'))
            continue
        existing = json.loads(card.read_text(encoding='utf-8-sig'))
        if normalize_doi(existing.get('doi')).lower() != doi:
            raise ValueError(f'Card DOI mismatch: {card}')
        si_dirs = (root / 'documents/si',)
        si = sorted({str(p.resolve()) for folder in si_dirs if folder.is_dir()
                     for p in folder.rglob('*') if p.is_file()
                     and (p.stem.lower() == stem.lower() + '_si' or
                          p.stem.lower().startswith((stem.lower() + '_si_', stem.lower() + '_si-')))})
        catalog = metadata_rows.get(doi, [])
        inputs = {'notes': notes, 'metadata_rows': catalog,
                  'sources': [(str(p), p.stat().st_size, p.stat().st_mtime_ns)
                              for p in [md, pdf, *map(Path, si)] if p is not None]}
        fingerprint = hashlib.sha256(json.dumps(inputs, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
        old = previous.get(doi, {})
        same = old.get('review_fingerprint') == fingerprint
        rows.append(dict(doi=doi, pdf_path=str(pdf.resolve()) if pdf else '',
                         md_path=str(md.resolve()) if md else '',
                         source_mode='markdown' if md else 'pdf_fallback',
                         si_paths=json.dumps(si, ensure_ascii=False),
                         metadata_rows=json.dumps(catalog, ensure_ascii=False),
                         card_path=str(card.resolve()), status='pending',
                         review_fingerprint=fingerprint,
                         reextract_status=old.get('reextract_status', 'pending') if same else 'pending',
                         reextract_updated_at=old.get('reextract_updated_at', '') if same else ''))
    return rows, unavailable
