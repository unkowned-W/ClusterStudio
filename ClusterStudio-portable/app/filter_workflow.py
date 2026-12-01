"""Bounded local GCD filtering workflow for the desktop preview."""
from __future__ import annotations

import csv
import hashlib
import re
import secrets
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.ccdc_data import REFCODE_RE, parse_element_rule, parse_range, read_gcd
from scripts.filter_gcd import run as filter_gcd
from scripts.export_metadata import run as export_metadata
from scripts.merge_structures import apply as apply_structures, plan as plan_structures

RUNS = ROOT / "data" / "runs"
RUN_ID = re.compile(r"[0-9]{8}-[0-9]{6}-filter-[0-9a-f]{8}\Z")
MAX_GCD_CHARS = 1_000_000
MAX_REFCODES = 50_000
ELEMENT_NAME = re.compile(r"^[A-Za-z]{1,2}$")


class InputError(ValueError):
    pass


def _elements(value: object, name: str) -> list[str]:
    if not isinstance(value, str) or len(value) > 300:
        raise InputError(f"{name} 格式无效")
    elements = [part.strip().capitalize() for part in re.split(r"[,，;；\s]+", value) if part.strip()]
    if any(not ELEMENT_NAME.fullmatch(part) for part in elements) or len(elements) > 30:
        raise InputError(f"{name} 应为逗号分隔的元素符号，例如 Gd,Dy")
    return elements


def validate(payload: object) -> tuple[str, dict]:
    if not isinstance(payload, dict):
        raise InputError("请求格式无效")
    filename, content, options = (payload.get(key) for key in ("filename", "content", "options"))
    if not isinstance(filename, str) or not filename.lower().endswith(".gcd") or not Path(filename).name == filename or "\\" in filename or len(filename) > 160:
        raise InputError("请选择 .gcd 文件")
    if not isinstance(content, str) or not content or len(content) > MAX_GCD_CHARS or "\x00" in content:
        raise InputError("GCD 文件为空或超过 1 MB")
    if not isinstance(options, dict):
        raise InputError("筛选条件格式无效")
    allowed = {"must_contain", "forbid", "element", "metals", "ignore_solvents", "exclude_formula_n", "exclude_missing_doi"}
    if set(options) - allowed:
        raise InputError("包含不支持的筛选条件")
    must = _elements(options.get("must_contain", ""), "必须包含")
    forbid = _elements(options.get("forbid", ""), "排除元素")
    element = options.get("element", "")
    if not isinstance(element, str) or len(element) > 300:
        raise InputError("元素数量规则格式无效")
    rules = [part.strip() for part in re.split(r"[,，;；\s]+", element) if part.strip()]
    if len(rules) > 30:
        raise InputError("元素数量规则过多")
    try:
        for rule in rules:
            parse_element_rule(rule)
    except ValueError as exc:
        raise InputError(str(exc)) from exc
    metals = options.get("metals", "")
    if not isinstance(metals, str) or len(metals) > 30:
        raise InputError("金属原子数格式无效")
    try:
        parse_range(metals)
    except ValueError as exc:
        raise InputError("金属原子数示例：>=4、2-8 或 6") from exc
    booleans = {}
    for key, default in (("ignore_solvents", False), ("exclude_formula_n", True), ("exclude_missing_doi", True)):
        value = options.get(key, default)
        if not isinstance(value, bool):
            raise InputError(f"{key} 必须为布尔值")
        booleans[key] = value
    return content, {"must_contain": must, "forbid": forbid, "element": rules, "metals": metals.strip(), **booleans}


def execute(payload: object, runs: Path = RUNS) -> dict:
    content, options = validate(payload)
    refcodes = list(dict.fromkeys(line.strip().split()[0].upper() for line in content.splitlines()
                                  if line.strip() and REFCODE_RE.fullmatch(line.strip().split()[0])))
    if not refcodes or len(refcodes) > MAX_REFCODES:
        raise InputError("GCD 中没有可识别的 refcode，或超过 50000 条")
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-filter-" + secrets.token_hex(4)
    directory = runs / run_id / "list"
    directory.mkdir(parents=True, exist_ok=False)
    source = directory / "source.gcd"
    output = directory / "filtered.gcd"
    report = directory / "filtered_filter_report.csv"
    snapshot = directory / "structures_snapshot.csv"
    source.write_text(content, encoding="utf-8")
    try:
        filter_gcd(source, out_gcd=output, report_csv=report, **options)
        with report.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        kept = [row for row in rows if row["kept"].lower() == "true"]
        # This is the original notebook's batch metadata format. Keep the cumulative
        # data/list/structures.csv untouched until an explicit, reviewed merge.
        export_metadata(gcd_path=output, out_csv=snapshot)
        (directory / "snapshot_gcd.sha256").write_text(
            hashlib.sha256(output.read_bytes()).hexdigest(), encoding="ascii"
        )
        dois = {row["doi"].strip().lower() for row in kept if row["doi"].strip()}
        return {"run_id": run_id, "input_count": len(refcodes), "output_count": len(kept),
                "unique_dois": len(dois), "source": str(source), "output": str(output), "report": str(report)}
    except Exception:
        # Keep the source and any partial output for diagnosis.
        raise



def _merge_paths(run_id: object, runs: Path) -> tuple[Path, Path, Path, Path, Path, Path]:
    if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
        raise InputError("筛选批次编号无效")
    directory = runs / run_id / "list"
    return (directory / "filtered.gcd", directory / "structures_snapshot.csv",
            directory / "snapshot_gcd.sha256", ROOT / "data" / "list" / "structures.csv",
            ROOT / "data" / "list" / "excluded_dois.csv", directory / "structures_scope.csv")


def _merge_plan(run_id: object, runs: Path) -> tuple[dict, str, tuple]:
    gcd, batch, signature, catalog, excluded, scope = paths = _merge_paths(run_id, runs)
    if not gcd.is_file() or not batch.is_file() or not signature.is_file():
        raise InputError("本批筛选文件或 metadata 快照不存在，请重新筛选")
    if signature.read_text(encoding="ascii").strip() != hashlib.sha256(gcd.read_bytes()).hexdigest():
        raise InputError("筛选 GCD 与 metadata 快照不匹配，请重新筛选")
    # The token binds the review to both the immutable batch and the mutable
    # cumulative catalog/exclusions; re-preview when any input changes.
    fingerprint = hashlib.sha256()
    for path in (gcd, batch, signature, catalog, excluded):
        fingerprint.update(path.name.encode("utf-8"))
        fingerprint.update(hashlib.sha256(path.read_bytes()).digest() if path.is_file() else b"missing")
    changes = plan_structures(batch, catalog, excluded)
    return changes, fingerprint.hexdigest(), paths


def preview_merge(run_id: object, runs: Path = RUNS) -> dict:
    changes, token, paths = _merge_plan(run_id, runs)
    gcd, batch, signature, catalog, excluded, scope = paths
    return {"run_id": run_id, "token": token,
            "existing_count": len(changes["existing"]),
            "addition_count": len(changes["additions"]), "additions": changes["additions"],
            "skipped_count": len(changes["skipped"]), "skipped": changes["skipped"],
            "scope_count": len(changes["scope"]), "doi_count": len(changes["batch_dois"]),
            "catalog": str(catalog), "excluded_file": str(excluded), "scope": str(scope)}


def merge_batch(run_id: object, token: object, runs: Path = RUNS) -> dict:
    if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{64}", token):
        raise InputError("请先预览并确认合并内容")
    _changes, current, paths = _merge_plan(run_id, runs)
    if token != current:
        raise InputError("metadata、累计表或排除清单已变化，请重新预览后确认")
    gcd, batch, signature, catalog, excluded, scope = paths
    result = apply_structures(batch, catalog, excluded, scope, scope.parent / "backups")
    return {"run_id": run_id, "added_count": len(result["additions"]),
            "scope_count": len(result["scope"]), "catalog": str(catalog), "scope": str(scope)}
