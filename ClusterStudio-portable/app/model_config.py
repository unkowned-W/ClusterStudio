"""Local model settings for card extraction; credentials never appear in status or logs."""
from __future__ import annotations
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = Path(__file__).with_name('model_settings.json')
ENV = ROOT / '.env'
KEY_NAME = 'CARD_MODEL_API_KEY'


def _endpoint(value):
    if not isinstance(value, str) or len(value) > 2048 or value != value.strip():
        raise ValueError('请输入有效的 API 地址')
    parsed = urlsplit(value)
    if parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.hostname:
        raise ValueError('API 地址不能包含用户名、密码、查询参数或片段')
    if parsed.scheme != 'https' and not (parsed.scheme == 'http' and parsed.hostname in {'localhost', '127.0.0.1', '::1'}):
        raise ValueError('远程 API 必须使用 HTTPS；HTTP 仅允许本机')
    return value.rstrip('/')


def _key():
    if os.environ.get(KEY_NAME):
        return os.environ[KEY_NAME]
    if ENV.exists():
        for line in ENV.read_text(encoding='utf-8-sig').splitlines():
            if line.startswith(KEY_NAME + '='):
                return line.partition('=')[2].strip()
    return ''


def status():
    try:
        data = json.loads(SETTINGS.read_text(encoding='utf-8')) if SETTINGS.is_file() else {}
    except (ValueError, OSError):
        data = {}
    return {'provider': data.get('provider', 'codex'), 'base_url': data.get('base_url', ''),
            'model': data.get('model', ''), 'key_configured': bool(_key())}


def save(payload):
    if not isinstance(payload, dict):
        raise ValueError('配置格式错误')
    provider = payload.get('provider')
    if provider not in {'codex', 'api'}:
        raise ValueError('请选择 Codex CLI 或 API')
    previous = status()
    base_url = _endpoint(payload.get('base_url', '')) if provider == 'api' else previous['base_url']
    model = payload.get('model', '') if provider == 'api' else previous['model']
    if provider == 'api' and (not isinstance(model, str) or not re.fullmatch(r'[\w.\-/:]{1,128}', model)):
        raise ValueError('请输入有效的模型名称')
    key = payload.get('key', '')
    if key and (not isinstance(key, str) or len(key) > 1024 or any(c in key for c in '\r\n')):
        raise ValueError('API Key 格式错误')
    SETTINGS.write_text(json.dumps({'provider': provider, 'base_url': base_url, 'model': model}, ensure_ascii=False), encoding='utf-8')
    if key:
        original = ENV.read_text(encoding='utf-8-sig') if ENV.exists() else ''
        lines = [line for line in original.splitlines() if not line.startswith(KEY_NAME + '=')]
        lines.append(KEY_NAME + '=' + key)
        fd, name = tempfile.mkstemp(prefix='.card-key-', dir=ENV.parent)
        try:
            os.chmod(name, ENV.stat().st_mode if ENV.exists() else 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as out:
                fd = -1
                out.write('\n'.join(lines) + '\n')
            os.replace(name, ENV)
        finally:
            if fd >= 0: os.close(fd)
            if os.path.exists(name): os.unlink(name)
        os.environ[KEY_NAME] = key
    return status()


def selected():
    config = status()
    if config['provider'] == 'api':
        config['base_url'] = _endpoint(config['base_url'])
        if not config['model']:
            raise ValueError('请先配置 API 模型')
    return config


def credentials():
    return _key()
