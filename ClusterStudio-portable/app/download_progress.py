"""Progress for one main-article download request."""
import csv
import threading
from pathlib import Path

_lock = threading.Lock()
_state = {'phase': 'idle', 'total': 0, 'log': '', 'error': ''}


def start():
    with _lock:
        _state.update(phase='running', total=0, log='', error='')


def bind(log: Path, total: int):
    with _lock:
        _state.update(log=str(log), total=total)


def finish(error=''):
    with _lock:
        _state.update(phase='failed' if error else 'complete', error=error)


def snapshot():
    with _lock:
        result = dict(_state)
    counts = {}
    path = Path(result['log']) if result['log'] else None
    if path and path.is_file():
        try:
            with path.open(encoding='utf-8-sig', newline='') as stream:
                for row in csv.DictReader(stream):
                    status = row.get('status', '')
                    counts[status] = counts.get(status, 0) + 1
        except (OSError, UnicodeError, csv.Error):
            pass
    result['counts'] = counts
    result['processed'] = sum(counts.get(s, 0) for s in ('ok', 'skipped', 'downloaded', 'existing', 'review', 'failed', 'blocked'))
    return result
