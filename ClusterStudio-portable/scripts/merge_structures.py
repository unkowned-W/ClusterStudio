"""Merge a CSD batch into the cumulative structures catalog without replacing it."""
from __future__ import annotations

import csv
import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

try:
    from .ccdc_data import normalize_doi
except ImportError:
    from ccdc_data import normalize_doi

FIELDS = ("refcode", "doi", "formula", "ccdc_number")


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or not set(FIELDS).issubset(reader.fieldnames):
            raise ValueError(f"Metadata is missing columns {FIELDS}: {path}")
        rows = [{key: (row.get(key) or "").strip() for key in FIELDS} for row in reader]
    if any(not row["refcode"] or not row["doi"] for row in rows):
        raise ValueError(f"Metadata contains empty refcode/DOI: {path}")
    return rows


def _write(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _excluded(path: Path) -> set[str]:
    if not path.exists():
        return set()
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or "doi" not in reader.fieldnames:
            raise ValueError(f"Exclusion list needs a doi column: {path}")
        return {normalize_doi(row["doi"]).lower() for row in reader if normalize_doi(row["doi"])}


def plan(batch_csv: Path, catalog_csv: Path, excluded_csv: Path) -> dict:
    """Read-only plan; catalog rows win and conflicting refcode/DOI pairs fail."""
    batch = _read(batch_csv)
    existing = _read(catalog_csv) if catalog_csv.exists() else []
    excluded = _excluded(excluded_csv)
    index = {}
    for row in existing:
        code = row["refcode"].upper()
        if code in index:
            raise ValueError(f"Duplicate catalog refcode: {code}")
        index[code] = row
    additions, skipped, seen = [], [], set()
    for row in batch:
        code = row["refcode"].upper()
        doi = normalize_doi(row["doi"]).lower()
        if code in seen:
            raise ValueError(f"Duplicate batch refcode: {code}")
        seen.add(code)
        if doi in excluded:
            skipped.append(row)
        elif code in index:
            if normalize_doi(index[code]["doi"]).lower() != doi:
                raise ValueError(f"DOI conflict for {code}: catalog {index[code]['doi']} / batch {row['doi']}")
        else:
            additions.append(row)
            index[code] = row
    scope_dois = {normalize_doi(row["doi"]).lower() for row in batch} - excluded
    scope = [row for row in [*existing, *additions]
             if normalize_doi(row["doi"]).lower() in scope_dois]
    return {"existing": existing, "additions": additions, "skipped": skipped,
            "scope": scope, "batch_dois": scope_dois}


def apply(batch_csv: Path, catalog_csv: Path, excluded_csv: Path, scope_csv: Path,
          backup_dir: Path) -> dict:
    result = plan(batch_csv, catalog_csv, excluded_csv)
    if result["additions"]:
        if catalog_csv.exists():
            backup_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            shutil.copy2(catalog_csv, backup_dir / f"structures_before_merge_{stamp}.csv")
        _write(catalog_csv, [*result["existing"], *result["additions"]])
    _write(scope_csv, result["scope"])
    return result


def assert_scope_exclusions(scope_csv: Path, excluded_csv: Path) -> None:
    """排除清单更新后阻止用旧 scope 继续下游处理。"""
    if not Path(scope_csv).is_file():
        raise FileNotFoundError(scope_csv)
    excluded = _excluded(Path(excluded_csv))
    stale = sorted({normalize_doi(row['doi']).lower() for row in _read(Path(scope_csv))} & excluded)
    if stale:
        raise ValueError(f'本批范围包含已排除 DOI（{len(stale)} 篇）：{stale[:8]}；请重跑第 2 节刷新 scope')
