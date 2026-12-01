"""Read-only live export progress, backed by the existing per-item CSV log."""
from __future__ import annotations

import csv
import threading
from pathlib import Path

_guard = threading.Lock()
_state = {'phase': 'idle', 'kind': '', 'total': 0, 'log': '', 'error': ''}
_FINAL = {'exported', 'skipped', 'failed', 'blocked', 'crashed', 'interrupted'}


def start(kind: str) -> None:
    with _guard:
        _state.update(phase='running', kind=kind, total=0, log='', error='')


def bind(log: Path, total: int) -> None:
    with _guard:
        _state.update(log=str(log), total=total)


def finish(error: str = '') -> None:
    with _guard:
        _state.update(phase='failed' if error else 'complete', error=error)


def snapshot() -> dict:
    with _guard:
        result = dict(_state)
    rows = []
    path = Path(result['log']) if result['log'] else None
    if path and path.is_file():
        try:
            with path.open(encoding='utf-8-sig', newline='') as stream:
                rows = list(csv.DictReader(stream))
        except (OSError, UnicodeError, csv.Error):
            pass  # Log is being replaced; the next poll reads its complete version.
    counts = {}
    for row in rows:
        status = row.get('status', '')
        counts[status] = counts.get(status, 0) + 1
    current = next((row.get('refcode') or row.get('ccdc_number') or '' for row in reversed(rows)
                    if row.get('status') == 'processing'), '')
    result.update(counts=counts, processed=sum(counts.get(status, 0) for status in _FINAL),
                  current=current)
    return result
