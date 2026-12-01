"""Thread-safe per-kind extraction progress."""
import threading

_KINDS = ('document', 'review', 'cif', 'si')
_lock = threading.Lock()
_states = {kind: dict(phase='idle', processed=0, total=0, current='', kind=kind, error='') for kind in _KINDS}


class Progress:
    def __init__(self, kind):
        if kind not in _states:
            raise ValueError('Invalid card kind')
        self.kind = kind

    def start(self, total):
        with _lock:
            _states[self.kind].update(phase='running', processed=0, total=total, current='', error='')

    def current(self, name):
        with _lock:
            _states[self.kind]['current'] = name

    def completed(self):
        with _lock:
            _states[self.kind]['processed'] += 1

    def finish(self, error=''):
        with _lock:
            _states[self.kind].update(phase='failed' if error else 'complete', current='', error=error)


def snapshot(kind="document"):
    if kind not in _states:
        raise ValueError('Invalid card kind')
    with _lock:
        return dict(_states[kind])

# Backward-compatible document progress helpers used by existing workflow tests.
def start(kind, total):
    Progress(kind).start(total)


def current(name):
    Progress('document').current(name)


def completed():
    Progress('document').completed()


def finish(error=''):
    Progress('document').finish(error)
