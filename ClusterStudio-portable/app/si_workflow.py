"""SI queue preview and guarded Codex patch completion."""
import csv
import hashlib
import importlib
import json
import shutil
from datetime import datetime
from pathlib import Path

from card_workflow import ROOT, si_needed_dois
from scripts.si_review import source_rows

RUNNER_MODULE = 'skills.rare-earth-literature-extractor.scripts.run_codex_batch'


def candidates():
    wanted = set(si_needed_dois())
    result = []
    for row in source_rows() if (ROOT / 'data/list/si_required.csv').is_file() else []:
        doi = row['doi']
        paths = [Path(path) for path in json.loads(row['si_paths'])]
        card = Path(row['card_path'])
        if doi in wanted and card.is_file() and paths and all(p.is_file() and p.stat().st_size for p in paths):
            result.append({'doi': doi, 'card_path': str(card), 'si_paths': [str(p) for p in paths]})
    return result


def preview(payload=None):
    rows = candidates()
    digest = hashlib.sha256()
    for row in rows:
        for item in [row['card_path'], *row['si_paths']]:
            path = Path(item)
            stat = path.stat()
            digest.update(f'{path}:{stat.st_size}:{stat.st_mtime_ns};'.encode())
    digest.update(','.join(si_needed_dois()).encode())
    return {'rows': rows, 'count': len(rows), 'token': digest.hexdigest()}


def execute(payload, progress=None):
    info = preview(payload)
    if not isinstance(payload, dict) or payload.get('token') != info['token']:
        raise ValueError('SI queue changed; preview again')
    selected = payload.get('dois', [])
    if not isinstance(selected, list) or not selected or len(selected) != len(set(selected)):
        raise ValueError('Select SI entries from the preview')
    mapping = {row['doi']: row for row in info['rows']}
    if any(doi not in mapping for doi in selected):
        raise ValueError('SI selection changed; preview again')
    timeout = payload.get('timeout', 600)
    if type(timeout) is not int or not 30 <= timeout <= 7200:
        raise ValueError('Timeout must be between 30 and 7200 seconds')
    # Import as a package so the runner's relative imports resolve correctly.
    mod = importlib.import_module(RUNNER_MODULE)
    from app.model_config import selected as model_selected
    provider = model_selected()["provider"]
    if provider == "codex":
        mod.locate_node()
        mod.locate_codex_js()
    logs = ROOT / 'data/runs' / (datetime.now().strftime('%Y%m%d-%H%M%S') + '-si-completion') / 'log'
    logs.mkdir(parents=True, exist_ok=False)
    results = []
    for index, doi in enumerate(selected, 1):
        if progress:
            progress.current(doi)
        row = mapping[doi]
        card = Path(row['card_path'])
        # A patch validator overwrites the card; retain the exact previous version first.
        backup = logs / (card.stem + '.previous.json')
        shutil.copy2(card, backup)
        task = {'doi': doi, 'card_path': str(card), 'si_paths': json.dumps(row['si_paths']),
                'md_path': '', 'pdf_path': '', 'metadata_rows': '[]'}
        try:
            ok = mod.run_one(task, None, timeout, logs, index, len(selected), si_completion=True, provider=provider)
            results.append({'doi': doi, 'status': 'saved' if ok else 'failed', 'backup': str(backup)})
        except Exception as exc:
            results.append({'doi': doi, 'status': 'failed', 'detail': str(exc)[:500], 'backup': str(backup)})
        finally:
            if progress:
                progress.completed()
    return {'rows': results, 'succeeded': sum(r['status'] == 'saved' for r in results),
            'failed': sum(r['status'] == 'failed' for r in results), 'log_dir': str(logs)}


