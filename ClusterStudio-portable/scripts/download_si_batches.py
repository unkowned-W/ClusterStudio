# -*- coding: utf-8 -*-
"""Discover publisher SI by DOI and save confirmed attachments with DOI-based names."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from .ccdc_data import doi_filename, normalize_doi
from .si_review import excluded_dois

ROOT = Path(__file__).resolve().parent.parent
SAVER = ROOT / "skills" / "html-page-saver" / "scripts" / "save_pdf_si.mjs"
SI_HINT = re.compile(
    r"supp(?:orting|lement(?:ary|al)?|l(?:ement)?)|suppl_file|downloadSupplement|"
    r"associated[-_ ](?:content|data|file)|additional[-_ ](?:information|material|data)|"
    r"(?:^|[/_.-])esi(?:[/_.?-]|$)|(?:^|[/_.-])si(?:[/_.?-]|$)", re.I,
)
SUPPORTED = {".pdf", ".doc", ".docx", ".zip", ".rtf", ".txt", ".cif", ".csv", ".xls", ".xlsx"}
LOG_FIELDS = ["time", "doi", "status", "files", "source_urls", "detail", "article_url"]


def _read_dois(path: Path) -> list[str]:
    if not path.is_file():
        raise FileNotFoundError(path)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or "doi" not in reader.fieldnames:
            raise ValueError(f"CSV 缺少 doi 列：{path}")
        return list(dict.fromkeys(
            normalize_doi(row.get("doi") or "").lower() for row in reader
            if normalize_doi(row.get("doi") or "")
        ))


def pending_dois(scope_csv: Path, ledger_csv: Path) -> list[str]:
    scope = set(_read_dois(scope_csv))
    review_excluded = excluded_dois()
    if not ledger_csv.is_file():
        raise FileNotFoundError(ledger_csv)
    result = []
    seen = set()
    with ledger_csv.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            doi = normalize_doi(row.get("doi") or "")
            key = doi.lower()
            if (key in scope and key not in seen and key not in review_excluded and
                    (row.get("status") or "").strip().lower() == "pending" and
                    (row.get("card_path") or "").strip() and Path(row["card_path"]).is_file()):
                result.append(doi)
                seen.add(key)
    return result


def _select_txt(dois: list[str], path: Path, excluded: set[str] | None = None) -> list[str]:
    if not path.is_file():
        raise FileNotFoundError(path)
    allowed = {doi.lower(): doi for doi in dois}
    result = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        doi = normalize_doi(line)
        if not doi or doi.startswith("#"):
            continue
        if doi.lower() in (excluded or set()):
            continue
        if doi.lower() not in allowed:
            raise ValueError(f"DOI 不在本批待补 SI 台账中：{doi}")
        if allowed[doi.lower()] not in result:
            result.append(allowed[doi.lower()])
    return result


def existing_si(doi: str, si_dir: Path, md_si_dir: Path) -> list[Path]:
    stem = Path(doi_filename(doi)).stem.lower() + "_si"
    return sorted(
        path for folder in (si_dir, md_si_dir) if folder.is_dir()
        for path in folder.iterdir() if path.is_file()
        and (path.stem.lower() == stem or path.stem.lower().startswith((stem + "_", stem + "-")))
    )


def _valid_attachment(path: Path) -> bool:
    if not path.is_file() or path.suffix.lower() not in SUPPORTED or path.stat().st_size < 8:
        return False
    with path.open("rb") as handle:
        head = handle.read(256)
    if head.lstrip().lower().startswith((b"<!doctype html", b"<html", b"<script")):
        return False
    if path.suffix.lower() == ".pdf":
        return head.startswith(b"%PDF-")
    if path.suffix.lower() in {".zip", ".docx", ".xlsx"}:
        return head.startswith(b"PK\x03\x04")
    return True


def _confirmed_link(item: dict) -> bool:
    # Discovery may include a plain article PDF when its parent DOM says "Supplementary".
    href = item.get("href") or ""
    label = " ".join(str(item.get(key) or "") for key in ("text",))
    return bool(SI_HINT.search(href) or SI_HINT.search(label))


def _append_log(path: Path, rows: list[dict[str, str]]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8-sig" if not path.exists() else "utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LOG_FIELDS)
        if handle.tell() == 0:
            writer.writeheader()
        writer.writerows(rows)


def run(
    *, scope_csv: Path, ledger_csv: Path, si_dir: Path, md_si_dir: Path,
    log_csv: Path, batch_size: int = 10, batch_index: int = 0,
    execute: bool = False, headed: bool = True, wait_ms: int = 5000,
    timeout: int = 600, node: str | None = None, saver: Path = SAVER,
    doi_txt: Path | None = None, explicit_dois: list[str] | None = None,
    browser: str = "chrome",
) -> list[dict[str, str]]:
    if batch_size < 1 or batch_index < 0:
        raise ValueError("batch_size 必须大于 0，batch_index 不能小于 0")
    # 灵活流程显式提供 DOI 时不读取主流程 scope/SI 缺项表；原入口保持原样。
    all_dois = list(dict.fromkeys(explicit_dois)) if explicit_dois is not None else pending_dois(Path(scope_csv), Path(ledger_csv))
    if doi_txt is not None:
        all_dois = _select_txt(all_dois, Path(doi_txt), excluded_dois())
    batch = all_dois[batch_index * batch_size:(batch_index + 1) * batch_size]
    print(f"本批待补 SI {len(all_dois)} 篇；批次 {batch_index}：{len(batch)} 篇")
    for doi in batch:
        found = existing_si(doi, Path(si_dir), Path(md_si_dir))
        print(f"  {doi} | {'已有 SI，跳过' if found else '尝试发现 SI'}")
    if not execute or not batch:
        print("预览模式：未访问出版社、未写文件。" if not execute else "空批次。")
        return []

    node_exe = node or shutil.which("node")
    if not node_exe or not saver.is_file():
        raise FileNotFoundError("需要 Node.js 和 html-page-saver/scripts/save_pdf_si.mjs")
    results = []
    for doi in batch:
        url = "https://doi.org/" + quote(doi, safe="/")
        found = existing_si(doi, Path(si_dir), Path(md_si_dir))
        status, detail, paths = "existing", "本地已有 SI，未重新下载", [str(p) for p in found]
        source_urls = []
        if not found:
            with tempfile.TemporaryDirectory(prefix="si_discovery_") as tmp:
                stage = Path(tmp)
                command = [node_exe, str(saver), url, "--mode", "discover-si",
                           "--output-dir", str(stage), "--cloudflare", "auto",
                           "--challenge-timeout", "120", "--wait", str(wait_ms), "--browser", browser]
                if headed:
                    command.append("--headed")
                try:
                    proc = subprocess.run(command, capture_output=True, text=True,
                                          encoding="utf-8", errors="replace", timeout=timeout)
                    report_path = stage / "discovery.json"
                    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else {}
                    saved = report.get("saved") or []
                    candidates = []
                    for item in saved:
                        path = Path(item.get("output") or "")
                        if (not _confirmed_link(item) or not path.is_file() or
                                path.parent.resolve() != stage.resolve() or not _valid_attachment(path) or
                                hashlib.sha256(path.read_bytes()).hexdigest() != item.get("sha256")):
                            continue
                        candidates.append((path, item.get("href") or ""))
                    if candidates:
                        si_dir = Path(si_dir)
                        si_dir.mkdir(parents=True, exist_ok=True)
                        stem = Path(doi_filename(doi)).stem + "_si"
                        targets = [si_dir / f"{stem}{'_' + str(i).zfill(2) if len(candidates) > 1 else ''}{path.suffix.lower()}"
                                   for i, (path, _) in enumerate(candidates, 1)]
                        for (path, _), target in zip(candidates, targets):
                            if target.exists():
                                # A previous interrupted run may have already published this attachment.
                                if hashlib.sha256(target.read_bytes()).hexdigest() != hashlib.sha256(path.read_bytes()).hexdigest():
                                    raise FileExistsError(f"已有不同内容，未覆盖：{target}")
                        paths = []
                        for (path, href), target in zip(candidates, targets):
                            if not target.exists():
                                # Publish attachments only after the copy completes.
                                staged = target.with_name(target.name + ".download")
                                try:
                                    shutil.copy2(path, staged)
                                    os.replace(staged, target)
                                finally:
                                    staged.unlink(missing_ok=True)
                            paths.append(str(target))
                            source_urls.append(href)
                        status, detail = "downloaded", f"确认 {len(paths)} 个 SI；发现链接 {len(saved)} 个"
                    else:
                        status = "review" if saved else "failed"
                        detail = (report.get("error") or f"发现 {len(saved)} 个文件，但无可确认的 SI 附件；exit={proc.returncode}")[:500]
                except (subprocess.TimeoutExpired, OSError, ValueError) as exc:
                    status, detail = "failed", str(exc)[:500]
        row = {"time": datetime.now(timezone.utc).isoformat(), "doi": doi, "status": status,
               "files": json.dumps(paths, ensure_ascii=False),
               "source_urls": json.dumps(source_urls, ensure_ascii=False),
               "detail": detail, "article_url": url}
        results.append(row)
        _append_log(Path(log_csv), [row])
        print(f"  {doi}: {status} | {detail}", flush=True)
    print(f"SI 日志：{log_csv}")
    return results
