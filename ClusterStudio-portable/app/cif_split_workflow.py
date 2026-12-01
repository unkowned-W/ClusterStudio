"""Persist CIF-card multi-block errors and split only those source CIFs."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime
from pathlib import Path

from scripts.split_cif_blocks import split_directory
from card_workflow import CIFS, ROOT

SPLIT = ROOT / 'data' / 'list' / 'flexible_cif_blocks'
RUNS = ROOT / 'data' / 'runs'
ERRORS = ROOT / 'data' / 'list' / 'cif_split' / 'multi_block_errors.json'
MULTI_BLOCK = re.compile(r'^expected one structure data block, found ([2-9]|[1-9]\d+)\b')


def _state(path: Path) -> dict:
    stat = path.stat()
    return {'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns}


def _read_errors() -> dict:
    if not ERRORS.is_file():
        return {}
    data = json.loads(ERRORS.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError('多 block 错误清单格式不正确')
    return data


def _write_errors(data: dict) -> None:
    ERRORS.parent.mkdir(parents=True, exist_ok=True)
    temporary = ERRORS.with_name(ERRORS.name + '.' + secrets.token_hex(4) + '.tmp')
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        temporary.replace(ERRORS)
    finally:
        temporary.unlink(missing_ok=True)


def record_error(path: Path, error: Exception) -> None:
    """Only card-identification errors from original multi-block CIFs join the queue."""
    if path.parent != CIFS or path.is_symlink() or not MULTI_BLOCK.match(str(error)):
        return
    data = _read_errors()
    data[path.name] = {'error': str(error), **_state(path),
                       'recorded_at': datetime.now().isoformat(timespec='seconds')}
    _write_errors(data)


def _targets() -> tuple[list[str], int]:
    names, stale = [], 0
    for name, item in sorted(_read_errors().items()):
        if not isinstance(name, str) or Path(name).name != name or not name.endswith('.cif') or not isinstance(item, dict):
            stale += 1
            continue
        path = CIFS / name
        if path.is_file() and not path.is_symlink() and all(item.get(k) == v for k, v in _state(path).items()):
            names.append(name)
        else:
            stale += 1
    return names, stale


def _token(names: list[str]) -> str:
    digest = hashlib.sha256(ERRORS.read_bytes() if ERRORS.is_file() else b'')
    for name in names:
        path = CIFS / name
        stat = path.stat()
        digest.update(f'{name}:{stat.st_size}:{stat.st_mtime_ns};'.encode())
    for path in sorted(SPLIT.glob('*.cif')):
        if path.is_symlink():
            continue
        stat = path.stat()
        digest.update(f'{path.name}:{stat.st_size}:{stat.st_mtime_ns};'.encode())
    return digest.hexdigest()


def preview() -> dict:
    names, stale = _targets()
    rows = split_directory(CIFS, SPLIT, execute=False, selected_names=names) if names else []
    return {'rows': rows, 'counts': {'source_files': len(names),
            'multi_blocks': sum(r['status'] == 'preview' for r in rows),
            'single_files': sum(r['status'] == 'single_block' for r in rows),
            'stale': stale}, 'token': _token(names), 'output': str(SPLIT), 'errors': str(ERRORS)}


def execute(token: str) -> dict:
    names, _ = _targets()
    if not isinstance(token, str) or token != _token(names):
        raise ValueError('CIF 文件或错误清单已变化，请重新预览分离结果')
    if not names:
        raise ValueError('没有待分离的多 block CIF 错误记录，请先扫描 CIF card')
    run_id = datetime.now().strftime('%Y%m%d-%H%M%S') + '-cif-split-' + secrets.token_hex(4)
    folder = RUNS / run_id / 'log'
    rows = split_directory(CIFS, SPLIT, folder / 'split_blocks.csv',
                           folder / 'source_blocks.csv', execute=True, selected_names=names)
    # Keep failed/conflicting items queued for a retry; successful sources retain
    # their history in the per-run CSV, not in the active error queue.
    unresolved = {Path(row['source_cif']).name for row in rows if row['status'] in {'conflict', 'failed'}}
    data = _read_errors()
    for name in names:
        if name not in unresolved:
            data.pop(name, None)
    _write_errors(data)
    return {'run_id': run_id, 'rows': rows, 'output': str(SPLIT),
            'log': str(folder / 'split_blocks.csv'),
            'saved': sum(row['status'] == 'saved' for row in rows),
            'conflicts': sum(row['status'] in {'conflict', 'failed'} for row in rows)}
