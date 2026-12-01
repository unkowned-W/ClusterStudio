"""Extract DOI-named main-article Markdown from one folder, without a metadata catalog."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
import importlib.util
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOI_STEM = re.compile(r"^(10\.\d{4,9})_(.+)$", re.IGNORECASE)
SI_SUFFIX = re.compile(r"(?:^|[._-])si$", re.IGNORECASE)
RESULT_FIELDS = ["recorded_at", "folder", "doi", "result", "needs_si", "si_reason",
                 "card_path", "log_path", "failure_detail"]
RESULTS_CSV = ROOT / "data" / "list" / "folder_md_results.csv"


def select_articles(folder: Path, cards_dir: Path, overwrite: bool = False,
                    pdf_fallback: bool = False):
    folder, cards_dir = Path(folder), Path(cards_dir)
    if not folder.is_dir():
        raise NotADirectoryError(folder)
    rows, skipped, invalid, missing_pdf = [], [], [], []
    seen = {}
    for md in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        if not md.is_file() or md.suffix.lower() != ".md" or SI_SUFFIX.search(md.stem.strip()):
            continue
        stem = md.stem.strip()
        match = DOI_STEM.fullmatch(stem)
        if not match:
            invalid.append(md.name)
            continue
        doi = f"{match[1]}/{match[2]}".lower()
        if doi in seen:
            raise ValueError(f"同一 DOI 有多个 MD: {seen[doi]}；{md}")
        seen[doi] = md
        pdf = md.with_suffix(".pdf")
        if pdf_fallback and not pdf.is_file():
            missing_pdf.append(md.name)
            continue
        card = cards_dir / (stem.lower() + ".json")
        if card.exists() and not overwrite:
            skipped.append(md.name)
            continue
        rows.append({"doi": doi, "pdf_path": str(pdf.resolve()) if pdf_fallback else "",
                     "md_path": str(md.resolve()), "source_mode": "markdown", "si_paths": "[]",
                     "metadata_rows": "[]", "card_path": str(card.resolve()),
                     "status": "pending"})
    return rows, skipped, invalid, missing_pdf


def run(folder: Path, cards_dir: Path = ROOT / "rare_earth_cluster_skill" / "document_card",
        limit: int | None = None, execute: bool = False, timeout: int = 600,
        overwrite: bool = False, pdf_fallback: bool = False, selected_names: list[str] | None = None,
        provider: str = "codex", on_start=None, on_result=None):
    if limit is not None and limit < 1:
        raise ValueError("limit 必须为正整数或 None")
    rows, skipped, invalid, missing_pdf = select_articles(folder, cards_dir, overwrite, pdf_fallback)
    if selected_names is not None:
        chosen = set(selected_names)
        rows = [row for row in rows if Path(row["md_path"]).name in chosen]
    selected = rows[:limit]
    print(f"待提取 {len(rows)} 篇，本次 {len(selected)} 篇；已有 card 跳过 {len(skipped)}；缺少同名 PDF {len(missing_pdf)}；文件名无法解析 {len(invalid)}")
    for row in selected:
        print(f"  {row['doi']}  <-  {row['md_path']}")
    for name in missing_pdf:
        print(f"  缺少同名 PDF，跳过: {name}")
    for name in invalid:
        print(f"  文件名无法解析 DOI: {name}")
    if not execute:
        print("预览模式：未写队列或 card，未调用模型。")
        return None
    if not selected:
        print("没有待提取的文章 MD。")
        return {"total": 0, "succeeded": 0, "failed": 0}
    cards_dir = Path(cards_dir)
    cards_dir.mkdir(parents=True, exist_ok=True)
    queue = ROOT / "data" / "list" / "md_folder_queue.csv"
    queue.parent.mkdir(parents=True, exist_ok=True)
    with queue.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(selected[0]))
        writer.writeheader()
        writer.writerows(selected)
    scripts_dir = ROOT / "skills" / "rare-earth-literature-extractor" / "scripts"
    sys.path.insert(0, str(scripts_dir))
    spec = importlib.util.spec_from_file_location("run_codex_batch", scripts_dir / "run_codex_batch.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    by_doi = {row["doi"]: row for row in selected}
    attempts = []

    def record_result(doi: str, ok: bool) -> None:
        row = by_doi[doi]
        si = _si_entry(doi, Path(row["card_path"])) if ok else None
        log_path = ROOT / "data" / "log" / "extraction_logs" / (Path(row["card_path"]).stem + f".{provider}.log")
        detail = "" if ok else _failure_detail(log_path)
        result = {
            "recorded_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "folder": str(Path(folder).resolve()), "doi": doi,
            "result": "success" if ok else "failed", "needs_si": "yes" if si else "no" if ok else "",
            "si_reason": si["reason"] if si else "", "card_path": row["card_path"],
            "log_path": str(log_path.resolve()), "failure_detail": detail,
        }
        _append_result(RESULTS_CSV, result)
        attempts.append(result)
        if on_result is not None:
            on_result(doi, ok)
        print(f"  记录: {doi} -> {result['result']}，需要 SI: {result['needs_si'] or '未判定'}", flush=True)

    summary = module.run(queue=queue, limit=len(selected), timeout=timeout,
                         review_csv=None, on_result=record_result, on_start=on_start, provider=provider)
    summary["needs_si_dois"] = sorted({row["doi"] for row in attempts if row["result"] == "success" and row["needs_si"] == "yes"})
    print(f"本次成功 {summary['succeeded']}，失败 {summary['failed']}，需要 SI {len(summary['needs_si_dois'])}；逐篇记录: {RESULTS_CSV}")
    return summary


def _si_entry(doi: str, card_path: Path) -> dict[str, str] | None:
    ledger = ROOT / "data" / "list" / "si_required.csv"
    if not ledger.is_file():
        return None
    with ledger.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if (row.get("doi") or "").lower() == doi.lower() and row.get("card_path") \
                    and Path(row["card_path"]).resolve() == card_path.resolve():
                return row
    return None


def _failure_detail(log_path: Path) -> str:
    if not log_path.is_file():
        return "No extraction log was saved"
    lines = log_path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    meaningful = [line.strip() for line in lines if line.strip()]
    return " | ".join(meaningful[-4:])[:1000]


def _append_result(path: Path, row: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8-sig" if not path.exists() else "utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=RESULT_FIELDS)
        if handle.tell() == 0:
            writer.writeheader()
        writer.writerow(row)


def write_folder_report(folders: list[Path], output: Path = ROOT / "data" / "list" / "folder_md_report.csv",
                        cards_dir: Path = ROOT / "rare_earth_cluster_skill" / "document_card") -> dict[str, int]:
    """Reconstruct current folder state; missing card alone is not proof of failure."""
    report = []
    for folder in folders:
        rows, skipped, invalid, missing_pdf = select_articles(folder, cards_dir, overwrite=True)
        for row in rows:
            doi, card = row["doi"], Path(row["card_path"])
            log = ROOT / "data" / "log" / "extraction_logs" / (card.stem + ".codex.log")
            text = log.read_text(encoding="utf-8-sig", errors="replace") if log.is_file() else ""
            validated = "VALIDATOR RETURN CODE: 0" in text
            status = "success" if card.is_file() and validated else (
                "failed" if log.is_file() and not card.is_file() else "unverified")
            si = _si_entry(doi, card) if status == "success" else None
            report.append({"folder": str(Path(folder).resolve()), "doi": doi,
                           "result": status, "needs_si": "yes" if si else "no" if status == "success" else "",
                           "si_reason": si["reason"] if si else "", "card_path": str(card),
                           "log_path": str(log.resolve()) if log.is_file() else "",
                           "failure_detail": _failure_detail(log) if status == "failed" else ""})
        if invalid or missing_pdf:
            print(f"{folder}: 文件名无法解析 {len(invalid)}，缺同名 PDF {len(missing_pdf)}；未纳入报告")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["folder", *RESULT_FIELDS[2:]])
        writer.writeheader()
        writer.writerows(report)
    counts = {key: sum(row["result"] == key for row in report) for key in ("success", "failed", "unverified")}
    counts["needs_si"] = sum(row["needs_si"] == "yes" for row in report)
    print(f"现状报告: {output}；成功 {counts['success']}，失败 {counts['failed']}，未验证 {counts['unverified']}，需要 SI {counts['needs_si']}")
    return counts

