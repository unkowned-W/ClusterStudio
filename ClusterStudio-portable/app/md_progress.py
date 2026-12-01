"""In-memory conversion progress for the local workbench."""
import threading
_lock = threading.Lock()
_state = {'phase': 'idle', 'processed': 0, 'total': 0, 'current': '', 'error': ''}

def start():
    with _lock:
        _state.update(phase='running', processed=0, total=0, current='', error='')

def update(processed, total, current):
    with _lock:
        _state.update(processed=processed, total=total, current=current)

def finish(error=''):
    with _lock:
        _state.update(phase='failed' if error else 'complete', error=error)

def snapshot():
    with _lock:
        return dict(_state)
