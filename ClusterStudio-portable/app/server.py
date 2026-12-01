"""Local workbench server for the staged desktop UI."""
from __future__ import annotations

import argparse
import hashlib
import tempfile
from datetime import datetime
import csv
import io
import zipfile
import json
import mimetypes
import os
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, unquote, parse_qs, quote

from csd_environment import status as csd_status, save as save_csd, browse as browse_csd, configured_home
os.environ["CSD_HOME"] = str(configured_home().parent.parent)
from filter_workflow import InputError, execute, preview_merge, merge_batch
from query_workflow import QueryError, queue as query_queue, query as query_structure, import_candidate, backfill_refcode
from export_workflow import selections, export_selected, preview_batch, export_batch
from batch_picker import browse as browse_batch, latest as latest_batch
import export_progress
import download_progress
from download_browser import detect as detect_download_browser
from download_workflow import DownloadError, preview as preview_download, execute as execute_download, failure_cases
from md_workflow import MdError, preview as preview_md, execute as execute_md, upload as upload_md, safe_name as safe_pdf_name, MAX_PDF_BYTES, MAX_DOCX_BYTES
from card_workflow import preview as preview_cards, execute as execute_cards, si_needed_dois
from si_workflow import preview as preview_si, execute as execute_si
import md_progress
from md_audit import scan as scan_md, detail as detail_md
import card_progress
import cif_link_repair
import cif_split_workflow
CARD_LOCKS = {kind: threading.Lock() for kind in ("document", "review", "cif")}
import review_workflow
import cleanup_workflow
import exclusion_workflow
import compound_match
from mineru_key_config import status as mineru_key_status, save as save_mineru_key
from model_config import status as model_status, save as save_model
from model_runtime import test_connection

APP = Path(__file__).resolve().parent
ROOT = APP.parent
CARDS = ROOT / "rare_earth_cluster_skill"
REPORT = ROOT / "data" / "list" / "ledger_review" / "ledger_review.csv"
SI_REPORT = ROOT / "data" / "list" / "si_review" / "si_review.csv"
SI_DECISIONS = ROOT / "data" / "list" / "si_review_decisions.csv"
INVENTORY_DIR = ROOT / "data" / "list" / "local_linkage_reconciled"
FILTER_LOCK = threading.Lock()
# Independent literature stages. MD writes and card extraction for the same material
# share the corresponding card lock; SI patches also share the document-card lock.
DOWNLOAD_LOCK = threading.Lock()
MD_LOCK = threading.Lock()
MD_CARD_KIND = {'article': 'document', 'review': 'review', 'si': 'document'}
STATIC = {"/": "index.html", "/index.html": "index.html", "/styles.css": "styles.css", "/app.js": "app.js"}


def rows(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def inventory(kind: str = "linked", query: str = "", hide_linked: bool = False) -> dict:
    """Read existing fixed-location inventory reports without rebuilding them."""
    if kind not in {"linked", "unlinked"}:
        raise ValueError("Unknown inventory type")
    path = INVENTORY_DIR / ("local_linkage.csv" if kind == "linked" else "unlinked_local_files.csv")
    if not path.is_file():
        return {"rows": [], "total": 0, "matched": 0, "exists": False, "output": str(path)}
    matches = []
    decisions = review_workflow.inventory_decisions()
    total = matched = 0
    needle = query.strip().lower()[:200]
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            if kind == "linked" and hide_linked and row.get("status", "").strip().lower() == "linked":
                continue
            total += 1
            rid = review_workflow.inventory_id(kind, row)
            row['inventory_id'] = rid
            decision = decisions.get((kind, rid), {})
            row['human_decision'] = decision.get('decision', '')
            row['human_note'] = decision.get('note', '')
            if needle and not any(needle in (value or "").lower() for value in row.values()):
                continue
            matched += 1
            if len(matches) < 300:
                matches.append(row)
    return {"rows": matches, "total": total, "matched": matched, "exists": True, "output": str(path)}


INVENTORY_SOURCE_FIELDS = {'linked': {'pdf', 'md', 'article_card', 'cif', 'cif_card'}, 'unlinked': {'path'}}
INVENTORY_SOURCE_ROOTS = (ROOT / 'documents', ROOT / 'cifs', ROOT / 'rare_earth_cluster_skill')
INVENTORY_SOURCE_EXTENSIONS = {'.pdf', '.md', '.cif', '.json', '.docx'}


def inventory_source(kind: str, inventory_id: str, field: str, index: int) -> Path | None:
    """Resolve a current inventory entry, never an arbitrary browser-supplied path."""
    if kind not in INVENTORY_SOURCE_FIELDS or field not in INVENTORY_SOURCE_FIELDS[kind] or not 0 <= index < 100:
        return None
    report = INVENTORY_DIR / ('local_linkage.csv' if kind == 'linked' else 'unlinked_local_files.csv')
    if not report.is_file():
        return None
    with report.open(encoding='utf-8-sig', newline='') as stream:
        row = next((r for r in csv.DictReader(stream) if review_workflow.inventory_id(kind, r) == inventory_id), None)
    if row is None:
        return None
    names = [name.strip() for name in (row.get(field) or '').split('|') if name.strip()]
    if index >= len(names):
        return None
    path = Path(names[index])
    if path.suffix.lower() not in INVENTORY_SOURCE_EXTENSIONS or not path.is_file() or path.is_symlink():
        return None
    resolved = path.resolve()
    if not any(resolved.is_relative_to(root.resolve()) for root in INVENTORY_SOURCE_ROOTS):
        return None
    return resolved


def inventory_card_target(kind: str, inventory_id: str, field: str, index: int) -> dict | None:
    """Only expose a card that the current inventory report explicitly references."""
    if (kind == 'linked' and field not in {'article_card', 'cif_card'}) or (kind == 'unlinked' and field != 'path'):
        return None
    path = inventory_source(kind, inventory_id, field, index)
    if path is None or path.suffix.lower() != '.json':
        return None
    try:
        relative = path.relative_to(CARDS.resolve())
    except ValueError:
        return None
    if len(relative.parts) != 2 or relative.parts[0] not in {'document_card', 'cif_card'}:
        return None
    if kind == 'linked' and relative.parts[0] != ('document_card' if field == 'article_card' else 'cif_card'):
        return None
    identifier = relative.as_posix()
    if card_path(identifier) is None:
        return None
    return {'id': identifier, 'title': path.stem}


def cards() -> list[dict]:
    result = []
    for kind, label in (("document_card", "文献"), ("cif_card", "CIF"), ("review_card", "综述")):
        for path in sorted((CARDS / kind).glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                if not isinstance(data, dict):
                    continue
            except (OSError, ValueError):
                continue
            compounds = data.get("list_of_rare_earth_compounds")
            result.append({
                "id": f"{kind}/{path.name}", "kind": kind, "kindLabel": label,
                "title": str(data.get("title") or data.get("compound_name") or data.get("refcode") or path.stem),
                "doi": str(data.get("doi") or data.get("source_doi") or ""),
                "count": len(compounds) if isinstance(compounds, list) else None,
            })
    return result


def card_detail(identifier: str) -> dict | None:
    parts = identifier.split("/")
    if len(parts) != 2 or parts[0] not in {"document_card", "cif_card", "review_card"}:
        return None
    name = parts[1]
    if name in {".", ".."} or not name.endswith(".json") or Path(name).name != name or "\\" in name or ":" in name:
        return None
    path = CARDS / parts[0] / name
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def card_path(identifier: str) -> Path | None:
    parts = identifier.split("/")
    if len(parts) != 2 or parts[0] not in CARD_LOCKS_BY_FOLDER:
        return None
    name = parts[1]
    if name in {".", ".."} or not name.endswith(".json") or Path(name).name != name or "\\" in name or ":" in name:
        return None
    return CARDS / parts[0] / name


CARD_LOCKS_BY_FOLDER = {"document_card": "document", "cif_card": "cif", "review_card": "review"}


def card_source(identifier: str) -> dict | None:
    path = card_path(identifier)
    if path is None or not path.is_file() or path.is_symlink():
        return None
    raw = path.read_bytes()
    return {"content": raw.decode("utf-8-sig"), "token": hashlib.sha256(raw).hexdigest()}


def save_card(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("Invalid card request")
    identifier, content, token = payload.get("id"), payload.get("content"), payload.get("token")
    path = card_path(identifier) if isinstance(identifier, str) else None
    if path is None or not path.is_file() or path.is_symlink():
        raise ValueError("Card file not found")
    if not isinstance(content, str) or len(content.encode("utf-8")) > 1_500_000:
        raise ValueError("Card content is too large or invalid")
    parsed = json.loads(content)
    if not isinstance(parsed, dict):
        raise ValueError("Card must be a JSON object")
    lock = CARD_LOCKS[CARD_LOCKS_BY_FOLDER[identifier.split("/")[0]]]
    if not lock.acquire(blocking=False):
        raise RuntimeError("Card extraction is running; try again later")
    try:
        original = path.read_bytes()
        if hashlib.sha256(original).hexdigest() != token:
            raise RuntimeError("Card changed since opening; reload before editing")
        target = (json.dumps(parsed, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        if target == original:
            return {"saved": False, "token": token}
        backup_dir = CARDS / "card_edit_backups" / identifier.split("/")[0]
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup = backup_dir / f"{path.stem}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.json"
        backup.write_bytes(original)
        fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".card-edit-", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(target)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return {"saved": True, "backup": str(backup), "token": hashlib.sha256(target).hexdigest()}
    finally:
        lock.release()


def snapshot() -> dict:
    all_cards = cards()
    anomalies = rows(REPORT)
    from scripts.ledger_review.review_decisions import review_id, load as load_ledger_decisions
    opinions = load_ledger_decisions()
    for item in anomalies:
        item["review_id"] = review_id(item)
        opinion = opinions.get(item["review_id"], {})
        item["human_decision"] = opinion.get("decision", "")
        item["human_note"] = opinion.get("note", "")
    decisions = {row["doi"].strip().lower(): row for row in rows(SI_DECISIONS) if row.get("doi")}
    si = []
    for row in rows(SI_REPORT):
        decision = decisions.get((row.get("doi") or "").strip().lower(), {})
        si.append({**row, "decision": decision.get("decision", ""),
                   "note": decision.get("note", ""),
                   "decision_updated_at": decision.get("updated_at", "")})
    return {
        "cards": all_cards,
        "anomalies": anomalies,
        "anomalyReport": {
            "exists": REPORT.is_file(),
            "total": len(anomalies),
            "updatedAt": REPORT.stat().st_mtime if REPORT.is_file() else None,
            "inventoryUpdatedAt": (INVENTORY_DIR / "local_linkage.csv").stat().st_mtime if (INVENTORY_DIR / "local_linkage.csv").is_file() else None,
            "path": str(REPORT),
        },
        "si": si,
        "counts": {
            "documents": sum(c["kind"] == "document_card" for c in all_cards),
            "cifs": sum(c["kind"] == "cif_card" for c in all_cards),
            "reviews": sum(c["kind"] == "review_card" for c in all_cards),
            "anomalies": len(anomalies), "si": len(si),
        },
        "workspace": str(ROOT),
    }


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        route = urlsplit(self.path).path
        if route == "/api/model/status":
            self.json_response(model_status(), 200)
        elif route == "/api/mineru-key/status":
            self.json_response(mineru_key_status(), 200)
        elif route == "/api/card-progress":
            self.json_response(card_progress.snapshot(parse_qs(urlsplit(self.path).query).get('kind', ['document'])[0]), 200)
        elif route == "/api/md/audit":
            params = parse_qs(urlsplit(self.path).query)
            try:
                self.json_response(scan_md(int(params.get('threshold', ['1024'])[0])), 200)
            except (ValueError, OSError) as exc:
                self.json_response({'error': str(exc)}, 400)
        elif route == "/api/md/content":
            params = parse_qs(urlsplit(self.path).query)
            try:
                self.json_response(detail_md(params.get('path', [''])[0]), 200)
            except (ValueError, OSError) as exc:
                self.json_response({'error': str(exc)}, 400)
        elif route == "/api/md-progress":
            self.json_response(md_progress.snapshot(), 200)
        elif route == "/api/download-browser":
            self.json_response(detect_download_browser(), 200)
        elif route == "/api/download/failures":
            params = parse_qs(urlsplit(self.path).query)
            try:
                self.json_response(failure_cases(params.get('run_id', [''])[0]), 200)
            except DownloadError as exc:
                self.json_response({'error': str(exc)}, 400)
        elif route == "/api/download-progress":
            self.json_response(download_progress.snapshot(), 200)
        elif route == "/api/export-progress":
            self.json_response(export_progress.snapshot(), 200)
        elif route == "/api/csd-env":
            self.json_response(csd_status(), 200)
        elif route == "/api/export-selections":
            self.json_response({"rows": selections()}, 200)
        elif route == "/api/query-queue":
            self.json_response({"rows": query_queue()}, 200)
        elif route == "/api/export-skill.zip":
            self._export_skill()
        elif route == "/api/review/source":
            params = parse_qs(urlsplit(self.path).query)
            try:
                path = inventory_source(params.get('kind', [''])[0], params.get('id', [''])[0],
                                        params.get('field', [''])[0], int(params.get('index', ['0'])[0]))
                if path is None:
                    self.send_error(404)
                elif path.suffix.lower() == '.pdf':
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/pdf')
                    self.send_header('Content-Length', str(path.stat().st_size))
                    self.send_header('Content-Disposition', 'inline')
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    self.end_headers()
                    with path.open('rb') as stream:
                        while chunk := stream.read(1024 * 1024):
                            self.wfile.write(chunk)
                elif path.suffix.lower() == '.docx':
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')
                    self.send_header('Content-Length', str(path.stat().st_size))
                    self.send_header('Content-Disposition', "attachment; filename*=UTF-8''" + quote(path.name))
                    self.send_header('Cache-Control', 'no-store')
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    self.end_headers()
                    with path.open('rb') as stream:
                        while chunk := stream.read(1024 * 1024):
                            self.wfile.write(chunk)
                elif path.stat().st_size > 2_000_000:
                    self.json_response({'error': '原文超过 2 MB，请在本地打开'}, 413)
                else:
                    self.json_response({'name': path.name, 'content': path.read_text(encoding='utf-8-sig', errors='replace')}, 200)
            except (ValueError, OSError) as exc:
                self.json_response({'error': str(exc)}, 400)
        elif route == "/api/review/card-target":
            params = parse_qs(urlsplit(self.path).query)
            try:
                target = inventory_card_target(params.get('kind', [''])[0], params.get('id', [''])[0],
                                               params.get('field', [''])[0], int(params.get('index', ['0'])[0]))
                if target is None:
                    self.json_response({'error': 'This inventory entry has no editable article/CIF card'}, 404)
                else:
                    self.json_response(target, 200)
            except (ValueError, OSError) as exc:
                self.json_response({'error': str(exc)}, 400)
        elif route == "/api/review/compound-options":
            params = parse_qs(urlsplit(self.path).query)
            try:
                self.json_response(compound_match.options(params.get("review_id", [""])[0]), 200)
            except (ValueError, OSError) as exc:
                self.json_response({"error": str(exc)}, 400)
        elif route == "/api/review/inventory":
            params = parse_qs(urlsplit(self.path).query)
            try:
                self.json_response(inventory(params.get("kind", ["linked"])[0], params.get("q", [""])[0], params.get("hide_linked", ["0"])[0] == "1"), 200)
            except ValueError as exc:
                self.json_response({"error": str(exc)}, 400)
        elif route.startswith("/api/docs/"):
            name = route[len("/api/docs/"):]
            if name not in {"manual_web.md"}:
                self.send_error(404)
            else:
                guide = ROOT / "docs" / name
                if guide.is_file():
                    self.respond(guide.read_bytes(), "text/plain; charset=utf-8")
                else:
                    self.send_error(404, "Manual not found")
        elif route == "/api/snapshot":
            self.respond(json.dumps(snapshot(), ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
        elif route.startswith("/api/card-edit/"):
            try:
                source = card_source(route[len("/api/card-edit/"):])
                if source is None:
                    self.send_error(404)
                else:
                    self.json_response(source, 200)
            except (OSError, UnicodeError) as exc:
                self.json_response({"error": str(exc)}, 400)
        elif route.startswith("/api/card/"):
            detail = card_detail(route[len("/api/card/"):])
            if detail is None:
                self.send_error(404)
            else:
                self.respond(json.dumps(detail, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
        elif route in STATIC:
            path = APP / STATIC[route]
            content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            if path.suffix in {".html", ".css", ".js"}:
                content_type += "; charset=utf-8"
            self.respond(path.read_bytes(), content_type)
        else:
            self.send_error(404)

    def _export_skill(self):
        folder = ROOT / "rare_earth_cluster_skill"
        if not folder.is_dir():
            self.json_response({"error": "Skill folder is missing"}, 404)
            return
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(folder.rglob("*")):
                if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
                    continue
                archive.write(path, Path("rare_earth_cluster_skill") / path.relative_to(folder))
        body = buffer.getvalue()
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Disposition", "attachment; filename=rare-earth-cluster-skill.zip")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _put_md(self):
        if urlsplit(self.path).path != '/api/md/upload':
            self.json_response({'error': '未知接口'}, 404)
            return
        origin, host = self.headers.get('Origin', ''), self.headers.get('Host', '')
        if host not in {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'} or origin != f'http://{host}':
            self.json_response({'error': '请求来源不匹配'}, 403)
            return
        kind = self.headers.get('X-Md-Kind', 'article')
        content_type = self.headers.get('Content-Type', '').split(';')[0]
        if content_type not in ({'application/pdf', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'} if kind == 'si' else {'application/pdf'}):
            self.json_response({'error': '只接受 PDF'}, 415)
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if size > MAX_PDF_BYTES:
                self.json_response({'error': 'PDF ?? 200 MB'}, 413)
                return
            name = safe_pdf_name(unquote(self.headers.get('X-PDF-Name', '')), kind)
            if (name.lower().endswith('.docx')) != (content_type == 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'):
                raise ValueError('文件扩展名与类型不匹配')
            if size > (MAX_DOCX_BYTES if name.lower().endswith('.docx') else MAX_PDF_BYTES):
                raise ValueError('文件超过大小上限')
            if not MD_LOCK.acquire(blocking=False):
                self.json_response({'error': '已有任务运行中'}, 409)
                return
            card_lock = CARD_LOCKS[MD_CARD_KIND[kind]]
            if not card_lock.acquire(blocking=False):
                MD_LOCK.release()
                self.json_response({'error': '对应材料正在提取卡片或补充 SI，请稍后再上传'}, 409)
                return
            try:
                self.json_response(upload_md(name, self.rfile, size, kind=kind), 200)
            finally:
                card_lock.release()
                MD_LOCK.release()
        except (ValueError, OSError) as exc:
            self.json_response({'error': str(exc)}, 400)
        except Exception:
            traceback.print_exc()
            self.json_response({'error': '上传 PDF 失败，请查看服务终端日志'}, 500)

    def do_PUT(self):
        route = urlsplit(self.path).path
        if route == '/api/md/upload':
            return self._put_md()
        if route != '/api/cards/upload':
            self.json_response({'error': '未知接口'}, 404); return
        host, origin = self.headers.get('Host',''), self.headers.get('Origin','')
        if host not in {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'} or origin != f'http://{host}':
            self.json_response({'error': '请求来源不匹配'}, 403); return
        try:
            kind = self.headers.get('X-Card-Kind','')
            if kind not in {'document','review','cif'}: raise ValueError('卡片类型无效')
            from card_workflow import _safe, DOC_MD, REVIEW_MD, CIFS
            name = _safe(unquote(self.headers.get('X-Card-Name','')))
            expected = '.cif' if kind == 'cif' else '.md'
            if not name.lower().endswith(expected): raise ValueError('文件扩展名不匹配')
            size = int(self.headers.get('Content-Length','0'))
            if size <= 0 or size > 200 * 1024 * 1024: raise ValueError('文件为空或超过 200 MB')
            folder = {'document':DOC_MD,'review':REVIEW_MD,'cif':CIFS}[kind]; folder.mkdir(parents=True, exist_ok=True)
            target = folder / name
            data = self.rfile.read(size)
            if kind == 'cif' and not data.lstrip().startswith((b'data_', b'global_')): raise ValueError('文件不是有效 CIF')
            lock = CARD_LOCKS[kind]
            if not lock.acquire(blocking=False):
                self.json_response({'error':'同类卡片任务正在运行'}, 409); return
            try:
                target.write_bytes(data)
                self.json_response({'name':name}, 200)
            finally: lock.release()
        except (ValueError, OSError) as exc: self.json_response({'error':str(exc)}, 400)
        return
    def do_POST(self):
        route = urlsplit(self.path).path
        if route not in {"/api/filter-gcd", "/api/filter-gcd/merge-preview", "/api/filter-gcd/merge", "/api/query-csd", "/api/query-csd/import", "/api/query-csd/backfill", "/api/export-cifs", "/api/export-cifs/batch-preview", "/api/export-cifs/batch", "/api/batch-file/browse", "/api/batch-file/latest", "/api/csd-env/save", "/api/csd-env/browse", "/api/download/preview", "/api/download/run", "/api/md/preview", "/api/md/run", "/api/cards/preview", "/api/cards/run", "/api/card/save", "/api/cif-split/preview", "/api/cif-split/run", "/api/cards/cif-links/preview", "/api/cards/cif-links/run", "/api/si/queue", "/api/si/preview", "/api/si/run", "/api/mineru-key/save", "/api/model/save", "/api/model/test", "/api/review/compound-choose", "/api/review/si-decision", "/api/review/ledger-decision", "/api/review/inventory-decision", "/api/review/inventory", "/api/review/anomalies", "/api/review/si-refresh", "/api/review/publish", "/api/review/cleanup-preview", "/api/review/cleanup-run", "/api/review/exclude-preview", "/api/review/exclude-run"}:
            self.json_response({"error": "未知接口；请从本地工作台入口打开页面"}, 404)
            return
        origin = self.headers.get("Origin", "")
        host = self.headers.get("Host", "")
        allowed_hosts = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        if host not in allowed_hosts or origin != f"http://{host}":
            self.json_response({"error": "请求来源不匹配；请从当前本地工作台页面提交"}, 403)
            return
        if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
            self.json_response({"error": "请求格式应为 JSON"}, 415)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.json_response({"error": "请求长度无效"}, 400)
            return
        if length <= 0 or length > 2_000_000:
            self.json_response({"error": "请求为空或文件过大"}, 413)
            return
        try:
            payload = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeDecodeError):
            self.json_response({"error": "无法解析请求数据"}, 400)
            return
        if route == "/api/card/save":
            try:
                self.json_response(save_card(payload), 200)
            except RuntimeError as exc:
                self.json_response({"error": str(exc)}, 409)
            except (ValueError, OSError, TypeError) as exc:
                self.json_response({"error": str(exc)}, 400)
            return
        if route in {"/api/model/save", "/api/model/test"}:
            try:
                self.json_response(save_model(payload) if route.endswith('/save') else test_connection(), 200)
            except (ValueError, OSError) as exc:
                self.json_response({"error": str(exc)}, 400)
            except Exception:
                traceback.print_exc()
                self.json_response({"error": "模型配置或连接测试失败"}, 500)
            return
        if route == "/api/mineru-key/save":
            try:
                if not isinstance(payload, dict):
                    raise ValueError("请求格式无效")
                self.json_response(save_mineru_key(payload.get("key")), 200)
            except ValueError as exc:
                self.json_response({"error": str(exc)}, 400)
            except Exception:
                self.json_response({"error": "保存密钥失败，请检查 .env 文件权限"}, 500)
            return
        if route.startswith('/api/review/'):
            if not FILTER_LOCK.acquire(blocking=False):
                self.json_response({'error': '已有任务运行中'}, 409)
                return
            try:
                if route == '/api/review/exclude-preview':
                    result = exclusion_workflow.preview(payload)
                elif route == '/api/review/exclude-run':
                    result = exclusion_workflow.execute(payload)
                elif route == '/api/review/cleanup-preview':
                    result = cleanup_workflow.preview(payload)
                elif route == '/api/review/cleanup-run':
                    result = cleanup_workflow.execute(payload)
                elif route == '/api/review/compound-choose':
                    result = compound_match.choose(payload)
                elif route == '/api/review/si-decision':
                    result = review_workflow.decide_si(payload)
                elif route == '/api/review/ledger-decision':
                    result = review_workflow.decide_ledger(payload)
                elif route == '/api/review/inventory-decision':
                    result = review_workflow.decide_inventory(payload)
                elif route == '/api/review/si-refresh':
                    result = {'count': review_workflow.si_rows()}
                elif route == '/api/review/inventory':
                    result = review_workflow.run_step('inventory')
                elif route == '/api/review/anomalies':
                    result = review_workflow.run_step('anomalies')
                elif route == '/api/review/publish':
                    result = review_workflow.publish_ledger(force=payload.get('force') is True)
                self.json_response(result, 200)
            except (ValueError, OSError) as exc:
                self.json_response({'error': str(exc)}, 400)
            except Exception:
                traceback.print_exc()
                self.json_response({'error': '审核执行失败，请查看服务终端日志'}, 500)
            finally:
                FILTER_LOCK.release()
            return
        if route in {"/api/download/preview", "/api/download/run"}:
            if not DOWNLOAD_LOCK.acquire(blocking=False):
                self.json_response({"error": "已有任务运行中，请稍后重试"}, 409)
                return
            is_run = route.endswith('/run')
            if is_run:
                download_progress.start()
            try:
                result = (execute_download(payload, progress=download_progress.bind) if is_run
                          else preview_download(payload))
                if is_run:
                    download_progress.finish()
                self.json_response(result, 200)
            except (DownloadError, ValueError, OSError) as exc:
                if is_run:
                    download_progress.finish(str(exc))
                self.json_response({"error": str(exc)}, 400)
            except Exception:
                traceback.print_exc()
                if is_run:
                    download_progress.finish('下载出错，请查看服务终端日志')
                self.json_response({"error": "下载出错，请查看服务终端日志"}, 500)
            finally:
                DOWNLOAD_LOCK.release()
            return
        if route in {"/api/si/queue", "/api/si/preview", "/api/si/run"}:
            # SI completion mutates document cards; never overlap document-card extraction.
            lock = CARD_LOCKS['document'] if route.endswith('/run') else None
            if lock and not lock.acquire(blocking=False):
                self.json_response({'error': '正文 card 正在提取或 SI 补充正在运行'}, 409); return
            progress = card_progress.Progress('si') if lock else None
            if progress:
                progress.start(len(payload.get('dois', [])) if isinstance(payload, dict) and isinstance(payload.get('dois'), list) else 0)
            try:
                result = ({"dois": si_needed_dois()} if route.endswith('/queue') else
                          execute_si(payload, progress=progress) if lock else preview_si(payload))
                if progress:
                    progress.finish()
                self.json_response(result, 200)
            except (ValueError, OSError) as exc:
                if progress: progress.finish(str(exc))
                self.json_response({"error": str(exc)}, 400)
            except Exception:
                if progress: progress.finish('SI ??????')
                traceback.print_exc(); self.json_response({"error": "SI task failed; check server log"}, 500)
            finally:
                if lock: lock.release()
            return
        if route in {"/api/cards/cif-links/preview", "/api/cards/cif-links/run"}:
            lock = CARD_LOCKS['cif']
            if not lock.acquire(blocking=False):
                self.json_response({"error": "CIF 卡片任务正在运行"}, 409); return
            try:
                result = (cif_link_repair.execute(payload.get('token')) if route.endswith('/run')
                          else cif_link_repair.preview())
                self.json_response(result, 200)
            except (ValueError, OSError) as exc:
                self.json_response({"error": str(exc)}, 400)
            except Exception:
                traceback.print_exc(); self.json_response({"error": "关联补齐失败，请查看服务终端日志"}, 500)
            finally: lock.release()
            return
        if route in {"/api/cif-split/preview", "/api/cif-split/run"}:
            if not CARD_LOCKS['cif'].acquire(blocking=False):
                self.json_response({'error': 'CIF 提取或分离任务正在运行'}, 409); return
            try:
                result = (cif_split_workflow.execute(payload.get('token')) if route.endswith('/run')
                          else cif_split_workflow.preview())
                self.json_response(result, 200)
            except (ValueError, OSError) as exc:
                self.json_response({'error': str(exc)}, 400)
            except Exception:
                traceback.print_exc(); self.json_response({'error': 'CIF 分离失败，请查看服务终端日志'}, 500)
            finally:
                CARD_LOCKS['cif'].release()
            return
        if route in {"/api/cards/preview", "/api/cards/run"}:
            kind = payload.get('kind') if isinstance(payload, dict) else None
            if kind not in CARD_LOCKS:
                self.json_response({"error": "卡片类型无效"}, 400); return
            lock = CARD_LOCKS[kind]
            if not lock.acquire(blocking=False):
                self.json_response({"error": "同类卡片任务正在运行，请稍后重试"}, 409); return
            is_run = route.endswith('/run')
            progress = card_progress.Progress(kind)
            if is_run: progress.start(0)
            try:
                if is_run:
                    info = preview_cards(payload)
                    progress.start(len(info['pending']) + len(payload.get('extra_names', [])))
                    result = execute_cards(payload, progress=progress)
                    progress.finish()
                else:
                    result = preview_cards(payload)
                self.json_response(result, 200)
            except (ValueError, OSError) as exc:
                if is_run: progress.finish(str(exc))
                self.json_response({"error": str(exc)}, 400)
            except Exception:
                if is_run: progress.finish('卡片提取失败')
                traceback.print_exc(); self.json_response({"error": "卡片提取失败，请查看服务终端日志"}, 500)
            finally: lock.release()
            return
        if route in {"/api/md/preview", "/api/md/run"}:
            is_run = route.endswith('/run')
            kind = payload.get('kind', 'article') if isinstance(payload, dict) else 'article'
            if kind not in MD_CARD_KIND:
                self.json_response({'error': '转换类型无效'}, 400); return
            card_lock = CARD_LOCKS[MD_CARD_KIND[kind]] if is_run else None
            if is_run and not MD_LOCK.acquire(blocking=False):
                self.json_response({'error': '已有 Markdown 转换任务正在运行'}, 409); return
            if card_lock and not card_lock.acquire(blocking=False):
                MD_LOCK.release()
                self.json_response({'error': '对应材料正在提取卡片或补充 SI'}, 409); return
            if is_run:
                md_progress.start()
            try:
                result = (execute_md(payload, progress=md_progress.update) if is_run
                          else preview_md(payload))
                if is_run:
                    md_progress.finish()
                self.json_response(result, 200)
            except (MdError, ValueError, OSError) as exc:
                if is_run:
                    md_progress.finish(str(exc))
                self.json_response({"error": str(exc)}, 400)
            except Exception:
                traceback.print_exc()
                if is_run:
                    md_progress.finish('转换出错，请查看服务终端日志')
                self.json_response({"error": "转换出错，请查看服务终端日志"}, 500)
            finally:
                if card_lock: card_lock.release()
                if is_run: MD_LOCK.release()
            return
        if route.startswith("/api/csd-env/"):
            try:
                if not isinstance(payload, dict):
                    raise ValueError("请求格式无效")
                if route.endswith("/browse"):
                    result = {"home": browse_csd()}
                elif route.endswith("/save"):
                    result = save_csd(payload.get("home"))
                self.json_response(result, 200)
            except ValueError as exc:
                self.json_response({"error": str(exc)}, 400)
            except Exception:
                traceback.print_exc()
                self.json_response({"error": "环境检测失败，请查看服务终端日志"}, 500)
            return
        if route in {"/api/batch-file/browse", "/api/batch-file/latest"}:
            try:
                if not isinstance(payload, dict):
                    raise InputError("请求格式无效")
                self.json_response((latest_batch if route.endswith("/latest") else browse_batch)(payload.get("purpose")), 200)
            except (InputError, ValueError) as exc:
                self.json_response({"error": str(exc)}, 400)
            except Exception:
                traceback.print_exc()
                self.json_response({"error": "无法打开本机文件选择窗口"}, 500)
            return
        if route in {"/api/export-cifs/batch-preview", "/api/export-cifs/batch"}:
            if not FILTER_LOCK.acquire(blocking=False):
                self.json_response({"error": "已有筛选、合并或导出任务运行中"}, 409)
                return
            is_export = route.endswith("/batch")
            if is_export:
                export_progress.start("batch")
            try:
                if not isinstance(payload, dict):
                    raise QueryError("请求格式无效")
                result = (preview_batch(payload.get("run_id")) if not is_export
                          else export_batch(payload.get("run_id"), payload.get("token"),
                                            progress=export_progress.bind))
                if is_export:
                    export_progress.finish()
                self.json_response(result, 200)
            except (QueryError, ValueError, OSError) as exc:
                if is_export:
                    export_progress.finish(str(exc))
                self.json_response({"error": str(exc)}, 400)
            except Exception:
                traceback.print_exc()
                if is_export:
                    export_progress.finish("批量导出失败，请查看服务终端日志")
                self.json_response({"error": "批量导出失败，请查看服务终端日志"}, 500)
            finally:
                FILTER_LOCK.release()
            return
        if route in {"/api/filter-gcd/merge-preview", "/api/filter-gcd/merge"}:
            if not FILTER_LOCK.acquire(blocking=False):
                self.json_response({"error": "已有筛选、合并或导出任务运行中"}, 409)
                return
            try:
                if not isinstance(payload, dict):
                    raise InputError("请求格式无效")
                if route.endswith("merge-preview"):
                    result = preview_merge(payload.get("run_id"))
                else:
                    result = merge_batch(payload.get("run_id"), payload.get("token"))
                self.json_response(result, 200)
            except (InputError, ValueError) as exc:
                self.json_response({"error": str(exc)}, 400)
            except Exception:
                traceback.print_exc()
                self.json_response({"error": "合并预览或写入失败，请查看服务终端日志"}, 500)
            finally:
                FILTER_LOCK.release()
            return
        if route != "/api/filter-gcd":
            try:
                if not isinstance(payload, dict):
                    raise QueryError("请求格式无效")
                fields = ("kind", "token", "context_id")
                args = {key: payload.get(key, "") for key in fields}
                if not all(isinstance(value, str) for value in args.values()):
                    raise QueryError("请求字段格式无效")
                if route == "/api/export-cifs":
                    if not FILTER_LOCK.acquire(blocking=False):
                        raise QueryError("已有筛选或导出任务运行中")
                    export_progress.start("selected")
                    try:
                        result = export_selected(payload.get("run_ids"), progress=export_progress.bind)
                        export_progress.finish()
                    except Exception as exc:
                        export_progress.finish(str(exc))
                        raise
                    finally:
                        FILTER_LOCK.release()
                elif route.endswith("/backfill"):
                    result = backfill_refcode(payload.get("run_id"))
                elif route.endswith("/import"):
                    refcode, number = payload.get("refcode"), payload.get("ccdc_number")
                    if not isinstance(refcode, str) or not isinstance(number, str):
                        raise QueryError("请选择有效候选")
                    result = import_candidate(**args, refcode=refcode, ccdc_number=number)
                else:
                    result = query_structure(**args)
                self.json_response(result, 200)
            except QueryError as exc:
                self.json_response({"error": str(exc)}, 400)
            except Exception:
                traceback.print_exc()
                self.json_response({"error": "处理失败，请查看服务终端日志"}, 500)
            return
        if not FILTER_LOCK.acquire(blocking=False):
            self.json_response({"error": "已有筛选任务运行中，请稍后重试"}, 409)
            return
        try:
            result = execute(payload)
        except InputError as exc:
            self.json_response({"error": str(exc)}, 400)
            return
        except Exception as exc:
            traceback.print_exc()
            self.json_response({"error": f"筛选失败：{exc}"}, 500)
            return
        finally:
            FILTER_LOCK.release()
        self.json_response(result, 200)

    def json_response(self, data: dict, status: int):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def respond(self, data: bytes, content_type: str):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)


def main():
    parser = argparse.ArgumentParser(description="Card extraction desktop UI preview")
    parser.add_argument("--port", type=int, default=8788)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Preview: http://127.0.0.1:{server.server_port}/  (Ctrl+C to stop)", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()


















