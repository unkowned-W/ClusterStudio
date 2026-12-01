"""Stable human-review records for generated ledger anomalies."""
import csv
import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
ROOT = PROJECT / 'rare_earth_cluster_skill'
DECISIONS = PROJECT / 'data/list/ledger_review/ledger_review_decisions.csv'
IDENTITY = ('reason', 'doi', 'compound_key', 'ccdc_number', 'refcode', 'cif_card', 'candidate_cif_cards')
FIELDS = ['review_id', *IDENTITY, 'decision', 'note', 'updated_at']
CHOICES = {'', 'investigate', 'files_corrected', 'no_csd_entry', 'excluded_article', 'extra_cif', 'accepted_shared_link', 'other_exception', 'keep_as_is'}


def review_id(row):
    parts = [str(row.get(k) or '').strip() for k in IDENTITY]
    # File-level anomalies without identifiers can otherwise collide.
    if not any(parts[2:]):
        parts.append(str(row.get('details') or '').strip())
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode('utf-8')).hexdigest()[:24]


def load(path=DECISIONS):
    if not path.is_file():
        return {}
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        if not set(FIELDS) <= set(reader.fieldnames or ()):
            raise ValueError(f'{path}: invalid review decision columns')
        rows = list(reader)
    if any(row['decision'] not in CHOICES for row in rows):
        raise ValueError(f'{path}: invalid decision')
    if len({row['review_id'] for row in rows}) != len(rows):
        raise ValueError(f'{path}: duplicate review_id')
    return {row['review_id']: row for row in rows}


def save(updates, path=DECISIONS):
    existing = load(path)
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    for row in updates:
        rid = row.get('review_id', '')
        decision, note = row.get('decision', ''), row.get('note', '')
        if rid not in existing and (len(rid) != 24 or any(c not in '0123456789abcdef' for c in rid)):
            raise ValueError('Invalid review_id')
        if decision not in CHOICES or not isinstance(note, str) or len(note) > 4000:
            raise ValueError('Invalid decision/note')
        if decision == 'keep_as_is' and not note.strip():
            raise ValueError('Keeping an anomaly as-is requires a review rationale')
        if not decision and not note.strip():
            existing.pop(rid, None)
        else:
            source = existing.get(rid, {})
            existing[rid] = {**source, **{k: str(row.get(k, source.get(k, ''))) for k in IDENTITY},
                             'review_id': rid, 'decision': decision, 'note': note, 'updated_at': now}
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.ledger_review_decisions.', suffix='.csv', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator='\n')
            writer.writeheader()
            writer.writerows({k: row.get(k, '') for k in FIELDS} for _, row in sorted(existing.items()))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return existing
