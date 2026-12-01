"""Audit DOI-card/CIF number alignment and annotate the generated integrity ledger.

Never delete cifs or edit paper cards. Run after audit_integrity.py (or standalone).
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROCESS = ROOT / "data" / "list"
DEP_RE = re.compile(r"(?im)^[ \t]*_database_code_depnum_ccdc(?:_archive)?[ \t]*(?:\r?\n[ \t]*)?[\"']?(?:CCDC[ \t]*[-:]?[ \t]*)?(\d{5,8})\b")
CITE_RE = re.compile(r"(?im)^[ \t]*_citation_doi[ \t]*(?:\r?\n[ \t]*)?[\"']?(10\.\d{4,9}/[^\s;'\"]+)|^[ \t]*\d+[ \t]+(10\.\d{4,9}/[^\s;'\"]+)[ \t]+\d{4}\b")


def read_csv(path):
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path, rows, fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def rel(path):
    return path.relative_to(ROOT).as_posix()


def name_doi(path, stems):
    key = path.stem.lower()
    for stem, doi in stems:  # longest first to avoid prefix collisions
        if key == stem or key.startswith(stem + "_") or key.startswith(stem + "-"):
            return doi
    return ""


def scan(cif_folders=None):
    cards = {}
    for folder in (ROOT / "rare_earth_cluster_skill/document_card",):
        for path in folder.glob("*.json"):
            try:
                card = json.loads(path.read_text(encoding="utf-8-sig"))
                doi = card["doi"].strip().lower()
            except (OSError, ValueError, KeyError, TypeError):
                continue
            cards[doi] = (path, card)
    stems = sorted(((re.sub(r"[^a-z0-9.\-]+", "_", doi).strip("._"), doi)
                    for doi in cards), key=lambda item: len(item[0]), reverse=True)
    # Publisher-supplied filenames sometimes omit both slash and its replacement underscore.
    stems += sorted(((doi.replace("/", "").replace("_", ""), doi) for doi in cards),
                    key=lambda item: len(item[0]), reverse=True)

    cif_entries = []
    for folder in (cif_folders if cif_folders is not None else (ROOT / "cifs",)):
        for path in sorted(folder.glob("*.cif")):
            if not path.stat().st_size:
                continue
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            internal = set(DEP_RE.findall(text))
            filename_num = re.match(r"^(\d{5,8})(?:_|$)", path.stem)
            # Trust the deposition number in the CIF over a possibly misleading filename.
            numbers = internal or ({filename_num[1]} if filename_num else set())
            citations = {doi.rstrip(".,\'\"").lower() for groups in CITE_RE.findall(text) for doi in groups if doi}
            blocks = len(re.findall(r"(?im)^\s*data_\S+", text))
            cif_entries.append({"path": path, "numbers": numbers, "citations": citations,
                                "named_doi": name_doi(path, stems),
                                "blocks": blocks, "hash": hashlib.sha256(path.read_bytes()).hexdigest(),
                                "filename_num": filename_num[1] if filename_num else ""})
    by_num = defaultdict(list)
    by_doi = defaultdict(list)
    for entry in cif_entries:
        for num in entry["numbers"]:
            by_num[num].append(entry)
        if entry["named_doi"]:
            by_doi[entry["named_doi"]].append(entry)
    for entry in cif_entries:
        if entry["named_doi"]:
            continue
        # A split numeric CIF can inherit DOI only from an explicitly DOI-named source CIF.
        matches = {doi for num in entry["numbers"] for doi, items in by_doi.items()
                   if any(num in item["numbers"] for item in items)}
        if len(matches) == 1:
            by_doi[matches.pop()].append(entry)

    # Hash groups are file-level deletion candidates; deposition groups can overlap
    # when a single multi-block export contains several CCDC numbers.
    by_hash = defaultdict(list)
    for entry in cif_entries:
        by_hash[entry["hash"]].append(entry)
    exact_rows = []
    for digest, entries in sorted(by_hash.items()):
        if len(entries) > 1:
            exact_rows.append({"sha256": digest, "file_count": len(entries),
                               "ccdc_numbers": "|".join(sorted({n for e in entries for n in e["numbers"]})),
                               "files": "|".join(sorted(rel(e["path"]) for e in entries))})
    write_csv(PROCESS / "cif_exact_duplicate_files.csv", exact_rows,
              ["sha256", "file_count", "ccdc_numbers", "files"])

    duplicate_rows = []
    for num, entries in sorted(by_num.items(), key=lambda item: int(item[0])):
        if len(entries) < 2:
            continue
        dois = sorted({doi for doi, (_, card) in cards.items()
                       if any(num in {str(n).strip() for n in c.get("ccdc_numbers", [])}
                              for c in card.get("list_of_rare_earth_compounds", []))} |
                      {entry["named_doi"] for entry in entries if entry["named_doi"]})
        duplicate_rows.append({"ccdc_number": num, "card_dois": "|".join(dois),
                               "file_count": len(entries),
                               "same_bytes": "yes" if len({e["hash"] for e in entries}) == 1 else "no",
                               "contains_multi_block_source": "yes" if any(e["blocks"] > 1 for e in entries) else "no",
                               "files": "|".join(sorted(rel(e["path"]) for e in entries)),
                               "note": "Same deposition; different exports/partial cifs are not necessarily interchangeable. Inspect before deleting."})
    write_csv(PROCESS / "cif_duplicate_review.csv", duplicate_rows,
              ["ccdc_number", "card_dois", "file_count", "same_bytes", "contains_multi_block_source", "files", "note"])

    selected_dois = {row["doi"].strip().lower() for row in read_csv(PROCESS / "md_folder_queue.csv")
                     if row.get("doi")}
    selected_dois |= {doi for doi in cards if any(e["named_doi"] == doi for e in cif_entries)}
    audit_rows = []
    for doi in sorted(selected_dois):
        if doi not in cards:
            audit_rows.append({"doi": doi, "card": "", "card_ccdc": "",
                               "card_ccdc_with_local_cif": "", "card_ccdc_without_local_cif": "",
                               "doi_named_cif_ccdc_not_in_card": "", "doi_named_cifs_without_ccdc": "",
                               "doi_named_cif_citation_mismatch": "", "duplicate_ccdc": "",
                               "flags": "missing_card"})
            continue
        path, card = cards[doi]
        nums = {str(n).strip() for c in card.get("list_of_rare_earth_compounds", [])
                for n in c.get("ccdc_numbers", []) if str(n).strip()}
        attached = by_doi.get(doi, [])
        attached_nums = {n for e in attached for n in e["numbers"]}
        no_num_files = {rel(e["path"]) for e in attached if not e["numbers"]}
        citation_mismatch = {rel(e["path"]) + ":" + "|".join(sorted(e["citations"]))
                             for e in attached if e["citations"] and doi not in e["citations"]}
        matched = nums & set(by_num)
        gap = nums - set(by_num)
        unrecorded = attached_nums - nums
        duplicates = {n for n in nums | attached_nums if len(by_num.get(n, [])) > 1}
        flags = []
        if gap: flags.append("card_number_without_local_cif")
        if unrecorded: flags.append("doi_named_cif_number_not_in_card")
        if no_num_files: flags.append("doi_named_cif_has_no_deposition_number")
        if citation_mismatch: flags.append("cif_citation_doi_differs")
        if not nums and not attached: flags.append("no_card_ccdc_or_doi_named_cif")
        audit_rows.append({"doi": doi, "card": rel(path), "card_ccdc": "|".join(sorted(nums)),
                           "card_ccdc_with_local_cif": "|".join(sorted(matched)),
                           "card_ccdc_without_local_cif": "|".join(sorted(gap)),
                           "doi_named_cif_ccdc_not_in_card": "|".join(sorted(unrecorded)),
                           "doi_named_cifs_without_ccdc": "|".join(sorted(no_num_files)),
                           "doi_named_cif_citation_mismatch": "|".join(sorted(citation_mismatch)),
                           "duplicate_ccdc": "|".join(sorted(duplicates)),
                           "flags": "|".join(flags) or "number_match_or_no_issue_found"})
    fields = ["doi", "card", "card_ccdc", "card_ccdc_with_local_cif", "card_ccdc_without_local_cif",
              "doi_named_cif_ccdc_not_in_card", "doi_named_cifs_without_ccdc",
              "doi_named_cif_citation_mismatch", "duplicate_ccdc", "flags"]
    write_csv(PROCESS / "cif_card_audit.csv", audit_rows, fields)

    ledger = ROOT / "data/list/final_integrity_ledger.csv"
    ledger_rows = read_csv(ledger)
    if ledger_rows:
        original = list(ledger_rows[0]); extra = ["duplicate_cif_ccdc", "duplicate_cif_files"]
        for row in ledger_rows:
            doi = row["doi"].strip().lower()
            numbers = {str(n).strip() for c in cards.get(doi, (None, {}))[1].get("list_of_rare_earth_compounds", [])
                       for n in c.get("ccdc_numbers", [])}
            numbers |= {n for e in by_doi.get(doi, []) for n in e["numbers"]}
            dup = {n for n in numbers if len(by_num.get(n, [])) > 1}
            row["duplicate_cif_ccdc"] = "|".join(sorted(dup))
            row["duplicate_cif_files"] = "|".join(sorted({rel(e["path"]) for n in dup for e in by_num[n]}))
        write_csv(ledger, ledger_rows, list(dict.fromkeys(original + extra)))
    print(f"CIF audit: {len(audit_rows)} folder-selected DOIs, {len(duplicate_rows)} duplicate deposition groups, {len(exact_rows)} exact file groups; "
          f"{sum(bool(x['doi_named_cif_ccdc_not_in_card']) for x in audit_rows)} DOI-named CIF/card gaps, "
          f"{sum(bool(x['doi_named_cif_citation_mismatch']) for x in audit_rows)} citation mismatches.")
    return audit_rows, duplicate_rows


if __name__ == "__main__":
    scan()
