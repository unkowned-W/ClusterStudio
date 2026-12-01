"""Local MinerU credential storage. Never return the credential to HTTP clients."""
from __future__ import annotations

import os
import re
import tempfile
import threading
from pathlib import Path

ENV_PATH = Path(__file__).resolve().parent.parent / '.env'
_LOCK = threading.Lock()
_LINE = re.compile(r'^\s*(?:export\s+)?MINERU_API_KEY\s*=')
_KEY = re.compile(r'[A-Za-z0-9._-]{1,512}\Z')


def status(path: Path = ENV_PATH) -> dict[str, bool]:
    with _LOCK:
        try:
            lines = path.read_text(encoding='utf-8-sig').splitlines() if path.is_file() else []
        except OSError:
            lines = []
        saved = any(_LINE.match(line) and line.split('=', 1)[1].strip().strip('"\'') for line in lines)
        return {'configured': bool(saved or os.environ.get('MINERU_API_KEY', '').strip())}


def save(value: object, path: Path = ENV_PATH) -> dict[str, bool]:
    if not isinstance(value, str) or not _KEY.fullmatch(value):
        raise ValueError('密钥应为 1–512 位字母、数字、点、下划线或连字符，不得含空格或换行')
    with _LOCK:
        # Preserve unrelated settings and remove duplicate key assignments.
        original = path.read_text(encoding='utf-8-sig') if path.is_file() else ''
        lines = original.splitlines(keepends=True)
        ending = '\r\n' if '\r\n' in original else '\n'
        result = []
        replaced = False
        for line in lines:
            if _LINE.match(line):
                if not replaced:
                    result.append('MINERU_API_KEY=' + value + ending)
                    replaced = True
            else:
                result.append(line)
        if not replaced:
            if result and not result[-1].endswith(('\n', '\r')):
                result.append(ending)
            result.append('MINERU_API_KEY=' + value + ending)
        fd, temp_name = tempfile.mkstemp(prefix='.mineru-env-', dir=path.parent)
        try:
            if path.exists():
                os.chmod(temp_name, path.stat().st_mode)
            else:
                os.chmod(temp_name, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8', newline='') as handle:
                fd = -1
                handle.write(''.join(result))
            os.replace(temp_name, path)
        finally:
            if fd >= 0:
                os.close(fd)
            if os.path.exists(temp_name):
                os.unlink(temp_name)
        os.environ['MINERU_API_KEY'] = value
    return {'configured': True}
