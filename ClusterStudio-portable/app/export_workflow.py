"""Export explicitly selected CSD structures through isolated CCDC API workers."""
from __future__ import annotations

import csv
import json
import re
import secrets
from datetime import datetime
from pathlib import Path

from scripts import export_cifs
from csd_environment import configured_home, validate, worker_environment
from query_workflow import RUNS, REFCODE, CCDC, QueryError, sqlite_lookup

ROOT = Path(__file__).resolve().parent.parent
CIFS = ROOT / 'cifs'
RUN_ID = re.compile(r'[0-9]{8}-[0-9]{6}-query-[0-9a-f]{8}\Z')


def selection(run_id: str, runs: Path = RUNS) -> dict:
    if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
        raise QueryError('查询批次编号无效')
    path = runs / run_id / 'list' / 'selected_structure.json'
    try:
        record = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise QueryError('找不到有效的结构选择清单') from exc
    candidate = record.get('candidate') or {}
    ref, number = candidate.get('refcode'), candidate.get('ccdc_number')
    if (record.get('run_id') != run_id or not isinstance(ref, str) or not REFCODE.fullmatch(ref)
            or not isinstance(number, str) or not CCDC.fullmatch(number)):
        raise QueryError('结构选择清单缺少有效 refcode / CCDC 编号')
    return {'run_id': run_id, 'refcode': ref, 'ccdc_number': number,
            'doi': candidate.get('doi') or '', 'context': record.get('context'), 'selection': str(path)}


def selections(runs: Path = RUNS, output_dir: Path = CIFS) -> list[dict]:
    if not runs.is_dir():
        return []
    result = []
    for path in sorted(runs.glob('*-query-*/list/selected_structure.json'), reverse=True):
        try:
            row = selection(path.parent.parent.name, runs)
        except QueryError:
            continue
        row['target'] = str(output_dir / f"{row['ccdc_number']}_{row['refcode']}.cif")
        row['exists'] = Path(row['target']).is_file()
        result.append(row)
        if len(result) >= 500:
            break
    return result


def export_selected(ids: object, runs: Path = RUNS, output_dir: Path = CIFS,
                    worker=export_cifs._run_worker, progress=None) -> dict:
    """No overwrite; one exact refcode per selection, each in a separate worker."""
    if not isinstance(ids, list) or not 1 <= len(ids) <= 100 or any(not isinstance(i, str) for i in ids):
        raise QueryError('请选择 1–100 条已确认的查询结果')
    if len(ids) != len(set(ids)):
        raise QueryError('存在重复的查询批次')
    home = validate(configured_home())
    chosen = [selection(run_id, runs) for run_id in ids]
    # Duplicate selected structures may exist in different query runs.
    keys = [(r['refcode'], r['ccdc_number']) for r in chosen]
    if len(keys) != len(set(keys)):
        raise QueryError('选中了重复结构，请只保留一个批次')
    for row in chosen:
        status, hits, _ = sqlite_lookup('refcode', row['refcode'])
        if not any(str(h.get('ccdc_number')) == row['ccdc_number'] for h in hits):
            raise QueryError(f"{row['refcode']} 与 CCDC {row['ccdc_number']} 在当前 CSD 中不再匹配")
    export_id = datetime.now().strftime('%Y%m%d-%H%M%S') + '-cif-query-' + secrets.token_hex(4)
    directory = runs / export_id / 'log'
    directory.mkdir(parents=True, exist_ok=False)
    log = directory / 'export_log.csv'
    if progress is not None:
        progress(log, len(chosen))
    fields = ['run_id', 'refcode', 'ccdc_number', 'doi', 'status', 'target', 'file', 'detail']
    rows = []

    def save():
        with log.open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
            writer.writeheader()
            writer.writerows(rows)

    # Never create or replace an existing CIF, even for a later attempt.
    for row in chosen:
        target = output_dir / f"{row['ccdc_number']}_{row['refcode']}.cif"
        if target.exists():
            rows.append({**row, 'status': 'skipped', 'target': str(target), 'file': str(target), 'detail': '文件已存在，未覆盖'})
        else:
            rows.append({**row, 'status': 'pending', 'target': str(target), 'file': '', 'detail': ''})
    save()
    output_dir.mkdir(parents=True, exist_ok=True)
    for row in rows:
        if row['status'] != 'pending':
            continue
        row['status'] = 'processing'
        save()
        try:
            item = {'refcode': row['refcode'], 'ccdc_number': row['ccdc_number']}
            result = worker(item, output_dir, False, str(home / 'miniconda' / 'python.exe'), 120,
                            'refcode', Path(row['target']).name,
                            environment=worker_environment(home))
            detail = result.get('detail') or ''
            if result['status'] == 'blocked' and 'activate your licence' in detail:
                detail = 'CCDC Python API 未激活：请先在 CCDC Software Activation 中激活许可证。'
            row.update(status=result['status'],
                       file=(result.get('file') or '') if result['status'] in {'exported', 'skipped'} else '',
                       detail=detail)
        except Exception as exc:
            row.update(status='failed', detail=str(exc))
        save()
        if row['status'] == 'blocked':
            for pending in rows:
                if pending['status'] == 'pending':
                    pending.update(status='blocked', detail='前一项因 CCDC 环境或许可证受阻，未尝试')
            save()
            break
    return {'run_id': export_id, 'log': str(log), 'rows': rows}






def _scope(run_id: object, runs: Path) -> Path:
    from filter_workflow import RUN_ID as FILTER_RUN_ID
    if not isinstance(run_id, str) or not FILTER_RUN_ID.fullmatch(run_id):
        raise QueryError('筛选批次编号无效')
    directory = (runs / run_id / 'list').resolve()
    if directory.parent != runs.resolve() / run_id or directory.is_symlink() or directory.parent.is_symlink():
        raise QueryError('批次目录无效')
    scope = directory / 'structures_scope.csv'
    if not scope.is_file() or scope.is_symlink():
        raise QueryError('未找到已合并的 structures_scope.csv；请先核对并合并结构总表')
    from scripts.merge_structures import assert_scope_exclusions
    try:
        assert_scope_exclusions(scope, ROOT / 'data' / 'list' / 'excluded_dois.csv')
    except (ValueError, OSError) as exc:
        raise QueryError(f'本批下游范围与排除清单不一致：{exc}') from exc
    return scope


def preview_batch(run_id: object, runs: Path = RUNS) -> dict:
    import hashlib
    scope = _scope(run_id, runs)
    with scope.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        if 'refcode' not in (reader.fieldnames or []):
            raise QueryError('本批 CSV 缺少 refcode 列')
        codes = {part.strip().upper() for row in reader for part in (row.get('refcode') or '').split('|') if part.strip()}
    if not codes:
        raise QueryError('本批 CSV 没有可导出的 refcode')
    if len(codes) > 50000:
        raise QueryError('本批结构过多，请拆分批次')
    return {'run_id': run_id, 'scope': str(scope), 'count': len(codes),
            'token': hashlib.sha256(scope.read_bytes()).hexdigest()}


def export_batch(run_id: object, token: object, runs: Path = RUNS, output_dir: Path = CIFS, progress=None) -> dict:
    import hashlib
    scope = _scope(run_id, runs)
    if not isinstance(token, str) or token != hashlib.sha256(scope.read_bytes()).hexdigest():
        raise QueryError('本批 CSV 已变化，请重新预览')
    info = preview_batch(run_id, runs)
    home = validate(configured_home())
    export_id = datetime.now().strftime('%Y%m%d-%H%M%S') + '-cif-scope-' + secrets.token_hex(4)
    log = runs / export_id / 'log' / 'export_log.csv'
    if progress is not None:
        progress(log, info['count'])
    try:
        export_cifs.run(scope, output_dir, overwrite=False, log_csv=log,
                        python_executable=home / 'miniconda' / 'python.exe',
                        lookup_by='refcode', environment=worker_environment(home))
    except Exception as exc:
        if not log.is_file():
            raise QueryError(f'批量导出未启动：{exc}') from exc
        # Preserve and return the per-item log even if a worker was blocked.
    with log.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    return {'run_id': export_id, 'source_run_id': run_id, 'scope': str(scope),
            'count': info['count'], 'log': str(log), 'rows': rows}
