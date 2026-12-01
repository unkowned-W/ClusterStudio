"""PDF ? Markdown workflow reusing the project's MinerU client."""
from __future__ import annotations

import csv
import hashlib
import os
import secrets
from datetime import datetime
from pathlib import Path

from scripts import mineru_pdf_parser as mineru
from docx_to_md import convert as convert_docx

ROOT = Path(__file__).resolve().parent.parent
PDFS = ROOT / 'documents' / 'main text'
MDS = PDFS / 'md'
REVIEW_PDFS = ROOT / 'documents' / 'review'
SI_PDFS = ROOT / 'documents' / 'si'
RUNS = ROOT / 'data' / 'runs'
MAX_FILES = 500
MAX_PDF_BYTES = 200 * 1024 * 1024
MAX_DOCX_BYTES = 50 * 1024 * 1024

class MdError(ValueError):
    pass


def safe_name(name, kind='article'):
    if not isinstance(name, str) or not name or len(name) > 200 or name in {'.', '..'} or \
       '/' in name or '\\' in name or ':' in name or any(ord(c) < 32 for c in name) or \
       not name.lower().endswith(('.pdf', '.docx') if kind == 'si' else '.pdf'):
        raise MdError('只允许合法 PDF 文件名，不接受路径')
    return name


def _hash_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.digest()

def _directories(payload, pdfs, mds):
    kind = payload.get('kind', 'article') if isinstance(payload, dict) else 'article'
    if kind not in {'article', 'review', 'si'}:
        raise MdError('Invalid conversion kind')
    if pdfs == PDFS and mds == MDS:
        pdfs = {'article': PDFS, 'review': REVIEW_PDFS, 'si': SI_PDFS}[kind]
        mds = pdfs / 'md'
    return kind, pdfs, mds


def upload(name, stream, size, pdfs=PDFS, kind='article'):
    _, pdfs, _ = _directories({'kind': kind}, pdfs, pdfs / 'md' if pdfs != PDFS else MDS)
    name = safe_name(name, kind)
    limit = MAX_DOCX_BYTES if name.lower().endswith('.docx') else MAX_PDF_BYTES
    if not isinstance(size, int) or not 5 <= size <= limit:
        raise MdError('PDF 大小应为 5 字节至 200 MB')
    pdfs.mkdir(parents=True, exist_ok=True)
    dest = pdfs / name
    if dest.is_symlink():
        raise MdError('不接受符号链接目标')
    temp = pdfs / ('.upload-' + secrets.token_hex(12) + '.tmp')
    try:
        with temp.open('xb') as out:
            remaining = size
            while remaining:
                chunk = stream.read(min(1024 * 1024, remaining))
                if not chunk:
                    raise MdError('上传内容不完整')
                out.write(chunk)
                remaining -= len(chunk)
        with temp.open('rb') as source:
            header = source.read(5)
        valid_header = header.startswith(b'PK\x03\x04') if name.lower().endswith('.docx') else header == b'%PDF-'
        if not valid_header:
            raise MdError('文件内容不是 PDF')
        if name.lower().endswith('.docx'):
            import zipfile
            try:
                with zipfile.ZipFile(temp) as archive:
                    if 'word/document.xml' not in archive.namelist():
                        raise MdError('不是有效的 DOCX 文档')
            except zipfile.BadZipFile as exc:
                raise MdError('不是有效的 DOCX 文档') from exc
        if dest.exists():
            if dest.is_file() and dest.stat().st_size == size and _hash_file(dest) == _hash_file(temp):
                return {'name': name, 'status': 'existing'}
            raise MdError(f'同名 PDF 已存在但内容不同：{name}；请先重命名，未覆盖')
        # Atomic hard link prevents partial or overwritten target PDFs.
        os.link(temp, dest)
        return {'name': name, 'status': 'uploaded'}
    finally:
        temp.unlink(missing_ok=True)


def _selected(payload, pdfs):
    if not isinstance(payload, dict):
        raise MdError('请求格式无效')
    if payload.get('source') == 'scan':
        files = sorted((p for p in pdfs.glob('*.pdf') if p.is_file() and not p.is_symlink()), key=lambda p: p.name.lower())
    elif payload.get('source') == 'si_queue':
        from card_workflow import si_needed_dois
        from scripts.ccdc_data import doi_filename
        allowed = {Path(doi_filename(doi)).stem.lower() + '_si' for doi in si_needed_dois()}
        files = sorted((p for p in (pdfs.iterdir() if pdfs.is_dir() else []) if p.suffix.lower() in {'.pdf', '.docx'} and p.is_file() and not p.is_symlink()
                        and any(p.stem.lower() == stem or p.stem.lower().startswith((stem + '_', stem + '-'))
                                for stem in allowed)), key=lambda p: p.name.lower())
    elif payload.get('source') == 'selected':
        names = payload.get('names')
        if not isinstance(names, list) or not names or len(names) > MAX_FILES:
            raise MdError('请选择 1–500 个文件')
        files = []
        for name in names:
            name = safe_name(name, payload.get('kind', 'article'))
            path = pdfs / name
            if path.is_symlink() or not path.is_file():
                raise MdError(f'文件不存在：{name}')
            files.append(path)
        if len({p.stem.lower() for p in files}) != len(files):
            raise MdError('文件名大小写不同但 Markdown 同名，请分别处理')
    else:
        raise MdError('请选择扫描文件夹或指定 PDF')
    if not files:
        raise MdError('未找到可处理的 PDF；SI 附件若为 DOC/DOCX/ZIP 等格式，不能直接交给 MinerU PDF 转换器')
    if len({p.stem.lower() for p in files}) != len(files):
        raise MdError('存在同名 PDF 和 DOCX，目标 Markdown 冲突，请只选择一种格式')
    if len(files) > MAX_FILES:
        raise MdError('一次最多处理 500 个 PDF')
    return files


def preview(payload, pdfs=PDFS, mds=MDS):
    kind, pdfs, mds = _directories(payload, pdfs, mds)
    if kind == 'review' and payload.get('source') != 'selected':
        raise MdError('综述 PDF 请拖入或手动选择，不按批次扫描')
    if kind != 'si' and payload.get('source') == 'si_queue':
        raise MdError('只有 SI 转换可使用待补名单')
    files = _selected(payload, pdfs)
    pending, existing = [], []
    signature = hashlib.sha256()
    for pdf in files:
        md = mds / (pdf.stem + '.md')
        if md.is_symlink():
            raise MdError(f'Markdown 目标不能是符号链接：{md.name}')
        signature.update(repr((pdf.name, pdf.stat().st_size, pdf.stat().st_mtime_ns,
                               md.stat().st_size if md.exists() else None)).encode())
        (existing if md.is_file() else pending).append(pdf.name)
    return {'kind': kind, 'token': signature.hexdigest(), 'total': len(files), 'pending': pending,
            'existing': existing, 'pdf_dir': str(pdfs), 'md_dir': str(mds)}


def execute(payload, pdfs=PDFS, mds=MDS, runs=RUNS, progress=None, client_factory=None, converter=None):
    _, pdfs, mds = _directories(payload, pdfs, mds)
    info = preview(payload, pdfs, mds)
    if not isinstance(payload, dict) or payload.get('token') != info['token']:
        raise MdError('文件或 Markdown 状态已变化，请重新检查')
    if not info['pending']:
        return {'rows': [], 'skipped': info['existing'], 'log': '', 'md_dir': str(mds)}
    if any(name.lower().endswith('.pdf') for name in info['pending']):
        mineru._load_dotenv_if_present(ROOT / '.env')
    token = os.getenv('MINERU_API_KEY', '').strip()
    if client_factory is None:
        client_factory = mineru.MinerUClient
    if converter is None:
        converter = mineru.convert_one
    client = client_factory(token) if any(name.lower().endswith('.pdf') for name in info['pending']) else None
    run_id = datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + info['kind'] + '-md-' + secrets.token_hex(4)
    log = runs / run_id / 'log' / 'mineru_conversion_log.csv'
    log.parent.mkdir(parents=True, exist_ok=False)
    rows = []
    for name in info['pending']:
        pdf = pdfs / name
        md = mds / (pdf.stem + '.md')
        try:
            if md.is_symlink():
                raise MdError('Markdown 目标不能是符号链接')
            if md.is_file():
                status, error, batch_id = 'skipped', '', ''
            else:
                if pdf.suffix.lower() == '.docx':
                    output, batch_id = convert_docx(pdf, md), ''
                else:
                    output, batch_id = converter(client, pdf, mds, overwrite=False)
                if not output.is_file() or output.stat().st_size == 0:
                    raise MdError('转换未生成非空 Markdown')
                status, error = 'success', ''
        except Exception as exc:
            status, error, batch_id = 'failed', str(exc)[:500], ''
        row = {'pdf_path': str(pdf), 'md_path': str(md) if status != 'failed' else '',
               'status': status, 'batch_id': batch_id, 'error': error, 'updated_at': mineru._now()}
        rows.append(row)
        mineru._write_ledger(log, {r['pdf_path']: r for r in rows})
        if progress:
            progress(len(rows), len(info['pending']), name)
    return {'run_id': run_id, 'rows': rows, 'skipped': info['existing'], 'log': str(log), 'md_dir': str(mds)}
