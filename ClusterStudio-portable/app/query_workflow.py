"""Single-identifier CSD lookup and reviewable import for the local workbench."""
from __future__ import annotations

import json
import re
import secrets
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from scripts.ledger_review import resolve_anomalies as resolver
from scripts.ccdc_data import csd_sqlite_paths, normalize_doi

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "data" / "runs"
REFCODE = re.compile(r"[A-Z]{6}[0-9]{0,2}\Z")
CCDC = re.compile(r"[0-9]{1,12}\Z")


class QueryError(ValueError):
    pass


def queue() -> list[dict]:
    """Current ledger anomalies plus document-card CCDC numbers lacking refcodes."""
    result = []
    for reason in ("reported_ccdc_without_local_cif", "reported_refcode_without_local_cif"):
        for row in resolver.active(reason):
            try:
                identifiers = list(resolver.identifiers(row))
            except ValueError:
                continue
            for kind, token in identifiers:
                result.append({"id": row["review_id"], "reason": reason, "doi": row.get("doi", ""),
                               "card": row.get("article_card", ""), "compound_key": row.get("compound_key", ""),
                               "kind": "ccdc" if kind == "ccdc_number" else "refcode", "token": token})
    for row in resolver.missing_article_refcodes():
        result.append({"id": row["review_id"], "reason": "article_missing_refcode", "doi": row["doi"],
                       "card": row["article_card"], "compound_key": row["compound_key"],
                       "kind": "ccdc", "token": row["ccdc_number"]})
    return result


def sqlite_lookup(kind: str, token: str) -> tuple[str, list[dict], str]:
    """Use the same local CSD SQLite installation as refcode filtering; no API licence needed."""
    databases = csd_sqlite_paths()
    if not databases:
        raise QueryError("未找到 CSD SQLite 数据库；请检查 CSD_DATA_DIR")
    hits = {}
    for database in databases:
        with sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True) as connection:
            if kind == "refcode":
                records = connection.execute("""SELECT i.Id, i.EntryIdentifier, d.CCDCNumber, f.Formula
                    FROM IDENTIFIER i LEFT JOIN DEPOSITION_INFO d ON d.EntryId=i.Id
                    LEFT JOIN FORMULA f ON f.EntryId=i.Id WHERE i.EntryIdentifier=?""", (token,))
            else:
                records = connection.execute("""SELECT i.Id, i.EntryIdentifier, d.CCDCNumber, f.Formula
                    FROM DEPOSITION_INFO d JOIN IDENTIFIER i ON i.Id=d.EntryId
                    LEFT JOIN FORMULA f ON f.EntryId=i.Id WHERE d.CCDCNumber=?""", (int(token),))
            for entry_id, refcode, number, formula in records:
                refcode = str(refcode or '').upper()
                if not REFCODE.fullmatch(refcode):
                    continue
                key = (refcode, str(number or ''))
                if key in hits:
                    continue
                publication = connection.execute("""SELECT p.DOI FROM ENTRY_PUBLICATION_LINKS l
                    JOIN PUBLICATIONS p ON p.Id=l.PublicationId WHERE l.EntryId=?
                    ORDER BY l.PublicationOrder LIMIT 1""", (entry_id,)).fetchone()
                hits[key] = {"refcode": refcode, "ccdc_number": str(number or ''),
                                 "doi": normalize_doi(publication[0]) if publication else '',
                                 "formula": str(formula or ''), "chemical_name": ''}
    rows = list(hits.values())
    return ('unique' if len(rows) == 1 else 'ambiguous' if rows else 'not_found'), rows, ''

def query(kind: str, token: str, context_id: str = "") -> dict:
    if kind not in ("refcode", "ccdc") or not isinstance(token, str):
        raise QueryError("查询类型或标识符无效")
    token = token.strip().upper()
    if not (REFCODE.fullmatch(token) if kind == "refcode" else CCDC.fullmatch(token)):
        raise QueryError("请输入有效的 refcode（六个字母，可带两位数字）或数字 CCDC 编号")
    context = None
    if context_id:
        context = next((r for r in queue() if r["id"] == context_id and r["kind"] == kind
                        and r["token"] == token), None)
        if context is None:
            raise QueryError("审核记录已变化，请刷新列表后重新查询")
    status, hits, detail = sqlite_lookup(kind, token)
    if status in ("blocked", "timeout"):
        raise QueryError(detail or status)
    candidates = []
    for hit in hits[:30]:
        number = str(hit.get("ccdc_number") or "")
        ref = str(hit.get("refcode") or "").upper()
        if not REFCODE.fullmatch(ref) or (number and not CCDC.fullmatch(number)):
            continue
        candidates.append({**hit, "refcode": ref, "ccdc_number": number,
                           "export_key": ref,
                           "doi_match": bool(context and resolver.normalized_doi(hit.get("doi"))
                                             and resolver.normalized_doi(hit.get("doi")) == resolver.normalized_doi(context["doi"])),
                           "local_cif": str(resolver.local_cif(number, "ccdc") or "")})
    return {"kind": kind, "token": token, "status": status, "detail": detail,
            "context": context, "candidates": candidates, "truncated": len(hits) > 30}


def import_candidate(kind: str, token: str, refcode: str, ccdc_number: str,
                     context_id: str = "", runs: Path = RUNS) -> dict:
    """Recheck CSD and stage a selected candidate, never write a card or CIF."""
    result = query(kind, token, context_id)
    choice = next((c for c in result["candidates"] if c["refcode"] == refcode
                   and c["ccdc_number"] == ccdc_number), None)
    if choice is None:
        raise QueryError("候选已变化，未导入；请重新查询")
    if (kind == "ccdc" and ccdc_number != result["token"]) or (kind == "refcode" and refcode != result["token"]):
        raise QueryError("候选标识与查询不一致")
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-query-" + secrets.token_hex(4)
    directory = runs / run_id / "list"
    directory.mkdir(parents=True, exist_ok=False)
    record = {"run_id": run_id, "query_kind": kind, "query_token": result["token"],
              "context": result["context"], "candidate": choice,
              "note": "已选定查询候选；尚未回填 card 或导出 CIF"}
    path = directory / "selected_structure.json"
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"run_id": run_id, "selection": str(path), "candidate": choice,
            "message": "已加入独立批次的结构选择清单；没有修改 card 或导出 CIF"}



def backfill_refcode(run_id: str, runs: Path = RUNS) -> dict:
    """Explicitly fill a document-card refcode from a reviewed, staged CCDC hit."""
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9]{8}-[0-9]{6}-query-[0-9a-f]{8}", run_id):
        raise QueryError("无效的查询批次")
    directory = runs / run_id / "list"
    selection = directory / "selected_structure.json"
    if not selection.is_file():
        raise QueryError("找不到已选定的候选")
    record = json.loads(selection.read_text(encoding="utf-8"))
    context, candidate = record.get("context"), record.get("candidate", {})
    if not context or context.get("reason") != "article_missing_refcode" or record.get("query_kind") != "ccdc":
        raise QueryError("此候选不是文献 card 缺 refcode 的回填记录")
    current = next((r for r in queue() if r == context), None)
    if not current or candidate.get("ccdc_number") != current["token"]:
        raise QueryError("待查记录已变化；未修改 card")
    ref = str(candidate.get("refcode") or "")
    if not REFCODE.fullmatch(ref):
        raise QueryError("候选 refcode 无效")
    card_name = current["card"]
    index_match = re.fullmatch(r".*#compound\[([0-9]+)\]", current["compound_key"])
    if not card_name or Path(card_name).name != card_name or not card_name.endswith(".json") or not index_match:
        raise QueryError("card 定位信息无效")
    path = resolver.ARTICLE / card_name
    data = json.loads(path.read_text(encoding="utf-8"))
    if resolver.normalized_doi(data.get("doi")) != resolver.normalized_doi(current["doi"]):
        raise QueryError("文献 DOI 已变化；未修改 card")
    compounds = data.get("list_of_rare_earth_compounds") or []
    index = int(index_match.group(1))
    if index >= len(compounds):
        raise QueryError("化合物索引已变化；未修改 card")
    compound = compounds[index]
    if str(current["token"]) not in [str(v).strip() for v in compound.get("ccdc_numbers") or []] or compound.get("ccdc_refcodes"):
        raise QueryError("card 已变化或已有 refcode；未修改 card")
    backup = directory / card_name
    shutil.copy2(path, backup)
    compound['ccdc_refcodes'] = [ref]
    staged = directory / (card_name + '.updated')
    staged.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding="utf-8")
    staged.replace(path)
    return {"card": str(path), "backup": str(backup), "refcode": ref,
            "message": "已回填文献 card 的 refcode；CIF 尚未导出，需重新生成审核报告"}


