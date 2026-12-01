"""Main-article PDF download from pasted DOI lists or reviewed batch scope CSV."""
from __future__ import annotations

import csv
import hashlib
import json
import re
import secrets
from datetime import datetime
from pathlib import Path

from scripts import download_batches, download_si_batches
from scripts.ccdc_data import doi_filename, normalize_doi
from scripts.merge_structures import assert_scope_exclusions
from filter_workflow import RUN_ID as FILTER_RUN_ID
from download_browser import require_browser

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / 'data' / 'runs'
PDFS = ROOT / 'documents' / 'main text'
EXCLUDED = ROOT / 'data' / 'list' / 'excluded_dois.csv'
DOI = re.compile(r'10\.\d{4,9}/[^\s,;<>]+\Z', re.I)
MAX_DOIS = 500


class DownloadError(ValueError):
    pass


def _scope(run_id: object, runs: Path) -> Path:
    if not isinstance(run_id, str) or not FILTER_RUN_ID.fullmatch(run_id):
        raise DownloadError('请选择已经核对合并的筛选批次 CSV')
    directory = runs.resolve() / run_id / 'list'
    scope = directory / 'structures_scope.csv'
    if directory.is_symlink() or scope.is_symlink() or not scope.is_file():
        raise DownloadError('本批 structures_scope.csv 不存在；请先核对并合并结构总表')
    try:
        assert_scope_exclusions(scope, EXCLUDED)
    except (ValueError, OSError) as exc:
        raise DownloadError(f'本批范围与人工排除清单不一致：{exc}') from exc
    return scope


def _dois(source: object, text: object, run_id: object, runs: Path) -> tuple[list[str], str, str]:
    if source == 'si_queue':
        from card_workflow import si_needed_dois
        raw = si_needed_dois()
        origin = 'SI pending ledger'
        fingerprint = hashlib.sha256('\n'.join(raw).encode('utf-8')).hexdigest()
    elif source == 'scope':
        path = _scope(run_id, runs)
        try:
            raw = download_batches._load_dois(path)
        except (OSError, ValueError) as exc:
            raise DownloadError(f'无法读取上批次 CSV：{exc}') from exc
        origin = str(path)
        fingerprint = hashlib.sha256(path.read_bytes()).hexdigest()
    elif source == 'text':
        if not isinstance(text, str) or len(text) > 50000:
            raise DownloadError('DOI 文本过长或格式无效')
        raw = text.split()
        origin = '粘贴文本 / DOI TXT'
        fingerprint = ''
    else:
        raise DownloadError('请选择 DOI 文本或筛选批次 CSV')
    result, seen = [], set()
    for item in raw:
        doi = normalize_doi(item)
        if not DOI.fullmatch(doi):
            raise DownloadError(f'DOI 格式无效：{item[:100]}')
        if doi.lower() not in seen:
            seen.add(doi.lower())
            result.append(doi)
    if not result or len(result) > MAX_DOIS:
        raise DownloadError(f'需要 1–{MAX_DOIS} 个唯一 DOI；大批量请分批提交')
    if source == 'text':
        fingerprint = hashlib.sha256('\n'.join(result).encode('utf-8')).hexdigest()
    return result, origin, fingerprint


def _settings(payload: dict, total: int) -> tuple[int, int]:
    count = payload.get('batch_size', total)
    timeout = payload.get('timeout', 120)
    if type(count) is not int or not 1 <= count <= MAX_DOIS:
        raise DownloadError(f'本次下载数量应为 1–{MAX_DOIS} 的整数')
    if type(timeout) is not int or not 30 <= timeout <= 600:
        raise DownloadError('浏览器挑战超时应为 30–600 秒')
    return min(count, total), timeout


def preview(payload: object, runs: Path = RUNS, pdfs: Path = PDFS) -> dict:
    if not isinstance(payload, dict):
        raise DownloadError('请求格式无效')
    source = payload.get('source')
    dois, origin, token = _dois(source, payload.get('text', ''), payload.get('run_id', ''), runs)
    batch_size, timeout = _settings(payload, len(dois))
    selected = dois[:batch_size]
    kind = payload.get('kind', 'article')
    if kind not in {'article', 'si'} or (source == 'si_queue' and kind != 'si') or (kind == 'si' and source == 'scope'):
        raise DownloadError('Invalid download mode/source')
    if kind == 'si':
        existing_files = {doi: [str(p) for p in download_si_batches.existing_si(
            doi, ROOT / 'documents' / 'si', ROOT / 'documents' / 'si' / 'md')] for doi in selected}
        existing = [doi for doi in selected if existing_files[doi]]
    else:
        existing = [doi for doi in selected if download_batches._valid_pdf(pdfs / doi_filename(doi))]
    return {'kind': kind, 'source': source, 'origin': origin, 'run_id': payload.get('run_id', '') if source == 'scope' else '',
            'token': token, 'total_count': len(dois), 'count': len(selected), 'timeout': timeout, 'existing_count': len(existing),
            'pending_count': len(selected) - len(existing), 'sample': selected[:12], 'dois': selected, 'existing': existing,
            'existing_files': existing_files if kind == 'si' else {},
            'pdf_dir': str(ROOT / 'documents' / 'si' if kind == 'si' else pdfs), 'source_csv_exists': source == 'scope'}


def execute(payload: object, runs: Path = RUNS, pdfs: Path = PDFS, progress=None,
            downloader=download_batches.run) -> dict:
    info = preview(payload, runs, pdfs)
    if payload.get('token') != info['token']:
        raise DownloadError('DOI 或来源 CSV 已变化，请重新预览后再下载')
    dois, origin, _ = _dois(info['source'], payload.get('text', ''), info['run_id'], runs)
    dois = dois[:info['count']]
    run_id = datetime.now().strftime('%Y%m%d-%H%M%S') + ('-si-download-' if info['kind'] == 'si' else '-download-') + secrets.token_hex(4)
    browser = require_browser() if info['pending_count'] else None
    directory = runs / run_id / 'list'
    directory.mkdir(parents=True, exist_ok=False)
    source_csv = directory / 'download_dois.csv'
    with source_csv.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['doi'])
        writer.writerows((doi,) for doi in dois)
    # The downloader requires a CSV. Verify the actual on-disk snapshot before network work.
    if not source_csv.is_file() or download_batches._load_dois(source_csv) != dois:
        raise DownloadError('下载 DOI CSV 未正确生成，未启动下载')
    log = runs / run_id / 'log' / 'download_log.csv'
    failures = directory / 'failed_dois.csv'
    if progress:
        progress(log, len(dois))
    results = []
    if info['kind'] == 'si':
        return _execute_si(dois, info, run_id, source_csv, log, failures, progress, browser)
    for index in range(len(dois)):
        # One DOI per invocation checkpoints the original downloader's CSV log after
        # every item, so a stalled browser does not hide all previous results.
        try:
            rows = downloader(source_csv, pdf_dir=pdfs, batch_size=1, batch_index=index,
                              failed_csv=failures, log_csv=log, challenge_timeout=info['timeout'], browser=browser)
            results.extend(rows)
        except Exception as exc:
            row = {'doi': dois[index], 'status': 'failed', 'file': '', 'detail': str(exc)[:500]}
            results.append(row)
            download_batches._update_log(log, [row])
            download_batches._update_failures(failures, [dois[index]], [row])
            # Missing local dependencies cannot recover by retrying the next DOI.
            if isinstance(exc, (FileNotFoundError, ImportError)):
                for doi in dois[index + 1:]:
                    row = {'doi': doi, 'status': 'blocked', 'file': '', 'detail': '下载环境缺失，未尝试'}
                    results.append(row)
                    download_batches._update_log(log, [row])
                break
    return {'run_id': run_id, 'source': origin, 'source_csv': str(source_csv),
            'pdf_dir': str(pdfs), 'log': str(log), 'failed_csv': str(failures), 'rows': results}



def _execute_si(dois, info, run_id, source_csv, log, failures, progress, browser):
    si_dir = ROOT / 'documents' / 'si'
    md_dir = si_dir / 'md'
    if progress:
        progress(log, len(dois))
    results = []
    for doi in dois:
        try:
            found = download_si_batches.existing_si(doi, si_dir, md_dir)
            if found:
                row = {'doi': doi, 'status': 'existing', 'files': json.dumps([str(p) for p in found]),
                       'detail': 'Already present'}
                results.append(row); download_si_batches._append_log(log, [row]); continue
            rows = download_si_batches.run(
                scope_csv=source_csv, ledger_csv=ROOT / 'data/list/si_required.csv',
                si_dir=si_dir, md_si_dir=md_dir, log_csv=log,
                batch_size=1, execute=True, timeout=info['timeout'], explicit_dois=[doi], browser=browser)
            results.extend(rows)
        except Exception as exc:
            row = {'doi': doi, 'status': 'failed', 'files': '', 'detail': str(exc)[:500]}
            results.append(row)
            download_si_batches._append_log(log, [row])
            if isinstance(exc, (FileNotFoundError, ImportError)):
                break
    failed = [row['doi'] for row in results if row['status'] in {'failed', 'review'}]
    with failures.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream); writer.writerow(['doi']); writer.writerows((doi,) for doi in failed)
    return {'run_id': run_id, 'source': info['origin'], 'source_csv': str(source_csv),
            'pdf_dir': str(si_dir), 'log': str(log), 'failed_csv': str(failures), 'rows': results}


def failure_cases(run_id: str = '', runs: Path = RUNS) -> dict:
    """Read failed/review/blocked DOI rows from a download batch's saved log."""
    pattern = re.compile(r'\d{8}-\d{6}-(?:si-download|download)-[0-9a-f]{8}\Z')
    if run_id and (not isinstance(run_id, str) or not pattern.fullmatch(run_id)):
        raise DownloadError('无效的下载批次编号')
    if not run_id:
        candidates = (p for p in runs.iterdir()) if runs.is_dir() else ()
        batches = [p.name for p in candidates if p.is_dir() and pattern.fullmatch(p.name)
                   and (p / 'log' / 'download_log.csv').is_file()]
        if not batches:
            return {'run_id': '', 'kind': '', 'rows': [], 'exists': False}
        run_id = max(batches)
    log = runs / run_id / 'log' / 'download_log.csv'
    if not log.is_file():
        raise DownloadError('该下载批次没有日志，请确认批次是否已开始')
    with log.open(encoding='utf-8-sig', newline='') as stream:
        records = list(csv.DictReader(stream))
    result = []
    for row in records:
        status = row.get('status') or row.get('pdf_status') or ''
        if status in {'failed', 'review', 'blocked'} and row.get('doi'):
            result.append({'doi': row['doi'], 'status': status, 'detail': row.get('detail', '')})
    return {'run_id': run_id, 'kind': 'si' if '-si-download-' in run_id else 'article',
            'rows': result, 'exists': True}
