"""Resolve exported CIF identifiers from source-specific query/scope logs."""
from __future__ import annotations

import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / 'data' / 'runs'


def exported_identities(runs: Path = RUNS) -> dict[Path, dict]:
    found: dict[Path, dict] = {}
    conflicts: set[Path] = set()
    for kind in ('query', 'scope'):
        for log in runs.glob(f'*-cif-{kind}-*/log/export_log.csv'):
            with log.open(encoding='utf-8-sig', newline='') as stream:
                for row in csv.DictReader(stream):
                    if row.get('status') != 'exported':
                        continue
                    name = (row.get('file') or '').strip()
                    ref = (row.get('refcode') or '').strip().upper()
                    number = (row.get('ccdc_number') or '').strip().removesuffix('.0')
                    if not name or not re.fullmatch(r'[A-Z]{6}\d{0,2}', ref) or not number.isdecimal():
                        continue
                    path = Path(name)
                    if not path.is_absolute():
                        continue
                    path = path.resolve()
                    if not path.is_file():
                        continue
                    record = {'refcode': ref, 'ccdc_number': number,
                              'doi': (row.get('doi') or '').strip(), 'source': kind,
                              'log': str(log)}
                    prior = found.get(path)
                    if prior and (prior['refcode'], prior['ccdc_number']) != (ref, number):
                        conflicts.add(path)
                    else:
                        found[path] = record
    for path in conflicts:
        found.pop(path, None)
    return found


def checked_identity(path: Path, refcode: str, parsed_number: str | None,
                     identities: dict[Path, dict]) -> tuple[str | None, dict | None]:
    record = identities.get(path.resolve())
    if not record:
        return parsed_number, None
    if record['refcode'] != refcode.upper():
        raise ValueError(f"导出记录 refcode {record['refcode']} 与 CIF {refcode} 冲突")
    if parsed_number and str(parsed_number) != record['ccdc_number']:
        raise ValueError(f"CIF CCDC {parsed_number} 与导出记录 {record['ccdc_number']} 冲突")
    return record['ccdc_number'], record
