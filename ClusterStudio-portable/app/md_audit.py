"""Read-only size audit of all Markdown under documents/, with bounded content preview."""
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
DOCUMENTS = ROOT / 'documents'
MAX_PREVIEW = 16000

def _valid(path):
    root = DOCUMENTS.resolve()
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
        raise ValueError('只能查看 documents/ 下的普通 Markdown 文件')
    return path

def scan(threshold, root=DOCUMENTS):
    if type(threshold) is not int or not 0 <= threshold <= 10_000_000:
        raise ValueError('请设置 0～10000000 字节的阈值')
    results = []
    for path in sorted(root.rglob('*'), key=lambda p: str(p).lower()):
        if path.suffix.lower() != '.md' or not path.is_file() or path.is_symlink():
            continue
        if any(parent.is_symlink() for parent in path.parents if parent != root.parent):
            continue
        size = path.stat().st_size
        results.append({'path': str(path.relative_to(root)).replace('\\', '/'),
                        'bytes': size, 'failed': size < threshold})
    return {'threshold': threshold, 'total': len(results),
            'failed': sum(row['failed'] for row in results), 'rows': results}

def detail(name):
    if not isinstance(name, str) or not name or '\\' in name or ':' in name:
        raise ValueError('文件路径无效')
    path = _valid(DOCUMENTS / name)
    if path.suffix.lower() != '.md':
        raise ValueError('只能查看 Markdown')
    with path.open('rb') as file:
        content = file.read(MAX_PREVIEW + 1)
    text = content[:MAX_PREVIEW].decode('utf-8-sig', errors='replace')
    return {'path': name, 'bytes': path.stat().st_size, 'content': text,
            'truncated': len(content) > MAX_PREVIEW or path.stat().st_size > MAX_PREVIEW}
