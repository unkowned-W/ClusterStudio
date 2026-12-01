"""Preview and execute document, review and CIF card extraction."""
from __future__ import annotations

import csv
import hashlib
import importlib.util
import re
from pathlib import Path
from download_workflow import _scope

ROOT = Path(__file__).resolve().parent.parent
DOC_MD = ROOT / "documents" / "main text" / "md"
REVIEW_MD = ROOT / "documents" / "review" / "md"
CIFS = ROOT / "cifs"
SPLIT_CIFS = ROOT / "data" / "list" / "flexible_cif_blocks"
CARDS = ROOT / "rare_earth_cluster_skill"
FOLDERS = {"document": DOC_MD, "review": REVIEW_MD, "cif": CIFS}


def _safe(name):
    if not isinstance(name, str) or not name or name in {".", ".."} or Path(name).name != name or "\\" in name or "/" in name or ":" in name or "\0" in name:
        raise ValueError("Invalid file name")
    return name


def _doi(stem):
    match = re.fullmatch(r"(10\.\d{4,9})_(.+)", stem, re.I)
    return f"{match[1]}/{match[2]}".lower() if match else ""


def _paths(kind, names=None):
    folder = FOLDERS[kind]
    ext = ".cif" if kind == "cif" else ".md"
    if names is None:
        paths = sorted([*folder.glob("*" + ext), *(SPLIT_CIFS.glob("*.cif") if kind == "cif" else [])], key=lambda p: p.name.casefold())
    else:
        if not isinstance(names, list) or not names or len(names) > 10000:
            raise ValueError("Invalid selected files")
        paths = [(folder / _safe(n) if kind != "cif" or (folder / _safe(n)).is_file()
                  else SPLIT_CIFS / _safe(n)) for n in names]
        if any(path.suffix.lower() != ext or not path.is_file() or path.is_symlink() for path in paths):
            raise ValueError("Selected file is missing or has the wrong extension")
    paths = [path for path in paths if path.is_file() and not path.is_symlink()]
    if kind == "cif" and names is not None and any((folder / path.name).is_file() and (SPLIT_CIFS / path.name).is_file() for path in paths):
        raise ValueError("CIF filename exists in both source folders; rename or remove one before selecting")
    return folder, paths


def _review_completed():
    index = ROOT / "data" / "list" / "review_knowledge_index.csv"
    if not index.is_file():
        return set()
    with index.open(encoding="utf-8-sig", newline="") as stream:
        return {(row.get("doi") or "").casefold() for row in csv.DictReader(stream)}


def _classify(kind, paths):
    out = CARDS / {"document": "document_card", "review": "review_card", "cif": "cif_card"}[kind]
    completed = _review_completed() if kind == "review" else set()
    pending, existing, invalid = [], [], []
    invalid_reasons = {}
    if kind == "cif":
        from collections import Counter
        from scripts.extract_cif_structures import flexible_identity
        codes = {}
        for path in paths:
            try:
                codes[path] = flexible_identity(path)[0]
            except (OSError, ValueError, KeyError, TypeError) as exc:
                if path.parent == CIFS:
                    from cif_split_workflow import record_error
                    record_error(path, exc)
                invalid.append(path.name)
                invalid_reasons[path.name] = str(exc)
        duplicates = Counter(codes.values())
        duplicate_names = Counter(path.name.casefold() for path in paths)
    for path in paths:
        if kind == "cif":
            if path not in codes:
                continue
            code = codes[path]
            if duplicates[code] > 1 or duplicate_names[path.name.casefold()] > 1:
                invalid.append(path.name)
                invalid_reasons[path.name] = ("同名 CIF 同时存在于原始/分离目录" if duplicate_names[path.name.casefold()] > 1
                                              else f"多个 CIF 解析为同一 refcode：{code}")
                continue
            done = (out / (code + ".json")).is_file()
        else:
            doi = _doi(path.stem)
            if not doi or not path.stat().st_size or (kind == "document" and re.search(r"(?:^|[._-])si$", path.stem, re.I)):
                invalid.append(path.name)
                invalid_reasons[path.name] = ("\u6587\u4ef6\u540d\u4e0d\u662f DOI \u683c\u5f0f" if not doi else
                                              "\u6587\u4ef6\u4e3a\u7a7a" if not path.stat().st_size else "\u7591\u4f3c SI \u6587\u4ef6\uff0c\u4e0d\u4f5c\u4e3a\u6b63\u6587\u63d0\u53d6")
                continue
            done = (doi in completed or any(out.glob(re.sub(r"[^A-Za-z0-9.\-]+", "_", doi).strip("._") + "_*.json"))) if kind == "review" else (out / (path.stem.lower() + ".json")).is_file()
        (existing if done else pending).append(path.name)
    return pending, existing, invalid, invalid_reasons


def _batch_scope(run_id):
    if not run_id:
        return None, set(), set()
    # The same validated, reviewed scope used by literature download.
    path = _scope(run_id, ROOT / "data" / "runs")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"doi", "refcode"}.issubset(reader.fieldnames or []):
            raise ValueError("Batch scope must contain DOI and refcode columns")
        rows = list(reader)
    return path, {(row.get("doi") or "").casefold() for row in rows}, {(row.get("refcode") or "").upper() for row in rows}


def _signature(kind, paths):
    out = CARDS / {"document": "document_card", "review": "review_card", "cif": "cif_card"}[kind]
    digest = hashlib.sha256(kind.encode())
    for path in paths:
        stat = path.stat()
        digest.update(f"{path.parent}:{path.name}:{stat.st_size}:{stat.st_mtime_ns};".encode())
    if out.is_dir():
        for path in sorted(out.glob("*.json")):
            stat = path.stat()
            digest.update(f"{path.parent}:{path.name}:{stat.st_size}:{stat.st_mtime_ns};".encode())
    if kind == "review":
        index = ROOT / "data" / "list" / "review_knowledge_index.csv"
        if index.is_file():
            digest.update(str(index.stat().st_mtime_ns).encode())
    return digest.hexdigest()


def preview(payload):
    if not isinstance(payload, dict) or payload.get("kind") not in FOLDERS:
        raise ValueError("Invalid card kind")
    kind = payload["kind"]
    source = payload.get("source", "scan")
    if source not in {"scan", "selected"}:
        raise ValueError("Invalid card source")
    folder, paths = _paths(kind, payload.get("names") if source == "selected" else None)
    if not paths:
        raise ValueError("No files found")
    pending, existing, invalid, invalid_reasons = _classify(kind, paths)
    scope_path, dois, refcodes = _batch_scope(payload.get("run_id", "")) if kind != "review" else (None, set(), set())
    if source == "scan" and scope_path is None and kind != "review":
        raise ValueError("Select a reviewed batch scope before scanning")
    if scope_path:
        if kind == "cif":
            from scripts.extract_cif_structures import flexible_identity
            inside = [name for name in pending if flexible_identity((folder / name) if (folder / name).is_file() else (SPLIT_CIFS / name))[0].upper() in refcodes]
        else:
            inside = [name for name in pending if _doi(Path(name).stem) in dois]
        outside = [name for name in pending if name not in set(inside)]
    else:
        inside, outside = pending, []
    token = _signature(kind, paths)
    if scope_path:
        token = hashlib.sha256((token + hashlib.sha256(scope_path.read_bytes()).hexdigest()).encode()).hexdigest()
    return {"kind": kind, "source": source, "folder": str(folder), "total": len(paths),
            "pending": inside, "out_of_scope": outside, "existing": existing, "invalid": invalid,
            "invalid_reasons": invalid_reasons,
            "run_id": payload.get("run_id", "") if kind != "review" else "", "scope": str(scope_path) if scope_path else "", "token": token}


def execute(payload, progress=None):
    info = preview(payload)
    if payload.get("token") != info["token"]:
        raise ValueError("File state changed; preview again")
    timeout = int(payload.get("timeout", 600))
    if not 30 <= timeout <= 7200:
        raise ValueError("Timeout must be between 30 and 7200 seconds")
    from app.model_config import selected
    kind, pending = info["kind"], list(info["pending"])
    provider = selected()["provider"] if kind != "cif" else "codex"
    extras = payload.get("extra_names", [])
    if not isinstance(extras, list) or len(extras) != len(set(extras)) or any(not isinstance(n, str) or n not in info["out_of_scope"] for n in extras):
        raise ValueError("Invalid out-of-scope selection; preview again")
    pending += extras
    result = {"kind": kind, "total": len(pending), "succeeded": 0, "failed": 0, "rows": []}
    if not pending:
        return result
    if kind == "document":
        before = set(si_needed_dois())
        from scripts.extract_md_folder import run
        summary = run(DOC_MD, cards_dir=CARDS / "document_card", limit=len(pending),
                      execute=True, timeout=timeout, overwrite=False, selected_names=pending, provider=provider,
                      on_start=(lambda doi: progress.current(doi)) if progress else None,
                      on_result=(lambda doi, ok: progress.completed()) if progress else None)
        result.update(summary or {})
        result["si_queue"] = si_needed_dois()
        result["needs_si"] = sorted(set((summary or {}).get("needs_si_dois", [])) & set(result["si_queue"]))
        result["new_needs_si"] = sorted(set(result["si_queue"]) - before)
    elif kind == "review":
        script = ROOT / "skills" / "review-knowledge-extractor" / "scripts" / "run_review_batch.py"
        spec = importlib.util.spec_from_file_location("review_runner", script)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        rows = [{"doi": _doi(Path(name).stem), "md_file": str((REVIEW_MD / name).resolve()), "title": ""} for name in pending]
        result.update(mod.run(rows, limit=len(rows), execute=True, timeout=timeout, provider=provider,
                              on_start=progress.current if progress else None,
                              on_result=(lambda name: progress.completed()) if progress else None))
    else:
        from scripts.extract_cif_structures import run_flexible
        metadata = ROOT / "data" / "list" / "structures.csv"
        if not metadata.is_file():
            metadata = ROOT / "data" / "list" / "cluster_complex.csv"
        rows = []
        for folder in (CIFS, SPLIT_CIFS):
            selected = [name for name in pending if (folder / name).is_file() and
                        (folder == CIFS or not (CIFS / name).is_file())]
            if not selected:
                continue
            rows.extend(run_flexible(folder, CARDS / "cif_card", CARDS / "document_card",
                                     metadata=metadata if metadata.is_file() else None,
                                     limit=len(selected), preview=False, selected_names=selected,
                                     on_start=progress.current if progress else None,
                                     on_result=(lambda name: progress.completed()) if progress else None))
        result["rows"] = rows
        result["succeeded"] = sum(row["status"] == "saved" for row in rows)
        result["failed"] = sum(row["status"] != "saved" for row in rows)
    return result


def si_needed_dois():
    """Active SI ledger entries with a saved card, excluding final SI decisions."""
    from scripts.si_review import excluded_dois
    ledger = ROOT / "data" / "list" / "si_required.csv"
    if not ledger.is_file():
        return []
    excluded = excluded_dois()
    found = set()
    with ledger.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            doi = (row.get("doi") or "").strip().lower()
            card = Path(row.get("card_path") or "")
            if doi and doi not in excluded and row.get("status", "").strip().lower() == "pending" and card.is_file():
                found.add(doi)
    return sorted(found)



