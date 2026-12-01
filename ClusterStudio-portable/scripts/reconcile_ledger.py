"""Read-only reconciliation of a structure ledger with local cards and CIF files."""
from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIELDS = ["doi", "ccdc_number", "refcode", "source", "issue", "detail"]


def number(value):
    text = str(value or "").strip()
    return text[:-2] if text.endswith(".0") else text


def read_jsons(folders):
    for folder in folders:
        for path in sorted(Path(folder).glob("*.json")):
            try:
                value = json.loads(path.read_text(encoding="utf-8-sig"))
                if not isinstance(value, dict):
                    raise ValueError("JSON root is not an object")
                yield path, value, ""
            except (OSError, ValueError) as exc:
                yield path, {}, str(exc)


def audit(metadata, article_dirs, structure_dirs, cif_dirs):
    metadata = Path(metadata)
    if not metadata.is_file():
        raise FileNotFoundError(metadata)
    with metadata.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"doi", "ccdc_number", "refcode"}
        if not required <= set(reader.fieldnames or []):
            raise ValueError(f"总账缺少列: {sorted(required - set(reader.fieldnames or []))}")
        ledger = list(reader)
    issues = []

    def add(doi, num, ref, source, issue, detail=""):
        issues.append(dict(doi=doi, ccdc_number=num, refcode=ref, source=str(source), issue=issue, detail=detail))

    by_doi = defaultdict(list)
    by_number = defaultdict(list)
    keys = Counter()
    for index, row in enumerate(ledger, 2):
        doi = (row.get("doi") or "").strip().lower()
        num = number(row.get("ccdc_number"))
        ref = (row.get("refcode") or "").strip().upper()
        if not doi or not num or not ref:
            add(doi, num, ref, f"{metadata}:{index}", "incomplete_ledger_row")
            continue
        record = dict(doi=doi, ccdc_number=num, refcode=ref)
        by_doi[doi].append(record)
        by_number[num].append(record)
        keys[(doi, num, ref)] += 1
    for (doi, num, ref), count in keys.items():
        if count > 1:
            add(doi, num, ref, metadata, "duplicate_ledger_row", str(count))
    for num, records in by_number.items():
        if len({(r["doi"], r["refcode"]) for r in records}) > 1:
            add("|".join(sorted({r["doi"] for r in records})), num, "|".join(sorted({r["refcode"] for r in records})), metadata, "ledger_number_conflict")

    articles = defaultdict(list)
    card_numbers = defaultdict(set)
    for path, card, error in read_jsons(article_dirs):
        if error:
            add("", "", "", path, "invalid_article_card", error)
            continue
        doi = (card.get("doi") or "").strip().lower()
        if not doi:
            add("", "", "", path, "article_card_without_doi")
            continue
        articles[doi].append(path)
        if doi not in by_doi:
            add(doi, "", "", path, "article_doi_not_in_ledger")
        for item in card.get("list_of_rare_earth_compounds") or []:
            if not isinstance(item, dict):
                continue
            label = str(item.get("compound_label") or "")
            for value in item.get("ccdc_numbers") or []:
                num = number(value)
                if num:
                    card_numbers[doi].add(num)
                    if not any(row["ccdc_number"] == num for row in by_doi[doi]):
                        add(doi, num, "", path, "card_number_not_in_ledger", label)
    for doi, paths in articles.items():
        if len(paths) > 1:
            add(doi, "", "", "|".join(map(str, paths)), "duplicate_article_cards")
    for doi, rows in by_doi.items():
        if doi not in articles:
            add(doi, "", "", metadata, "ledger_doi_without_article_card")
        for row in rows:
            if row["ccdc_number"] not in card_numbers[doi]:
                add(doi, row["ccdc_number"], row["refcode"], metadata, "ledger_number_not_in_article_card")

    cifs = defaultdict(list)
    for folder in cif_dirs:
        for path in sorted(Path(folder).glob("*.cif")):
            if not path.stat().st_size:
                add("", "", "", path, "empty_cif")
                continue
            match = re.match(r"^(\d{5,8})(?:_|$)", path.stem)
            if match:
                cifs[match[1]].append(path)
            else:
                # DOI-named files need an internal deposition number; do not guess from DOI.
                text = path.read_text(encoding="utf-8-sig", errors="replace")
                nums = set(re.findall(r"(?im)^\s*_database_code_depnum_ccdc(?:_archive)?\s+(?:['\"]?CCDC\s*)?(\d{5,8})\b", text))
                if not nums:
                    add("", "", "", path, "cif_without_ccdc_number", "Cannot link to a ledger row automatically")
                for num in nums:
                    cifs[num].append(path)
    for num, paths in cifs.items():
        if num not in by_number:
            add("", num, "", "|".join(map(str, paths)), "cif_number_not_in_ledger")
        if len(paths) > 1:
            add("", num, "", "|".join(map(str, paths)), "multiple_cifs_for_number")
    for num, rows in by_number.items():
        if num not in cifs:
            for row in rows:
                add(row["doi"], num, row["refcode"], metadata, "ledger_number_without_local_cif")

    structures = defaultdict(list)
    for path, card, error in read_jsons(structure_dirs):
        if error:
            add("", "", "", path, "invalid_structure_card", error)
            continue
        num = number(card.get("ccdc_number"))
        ref = str(card.get("refcode") or "").strip().upper()
        dois = {str(d).strip().lower() for d in (card.get("dois") or []) if isinstance(d, str)}
        if not num:
            # Cards derived from DOI-named external cifs may not have a CCDC number.
            continue
        structures[num].append(path)
        expected = by_number.get(num, [])
        if not expected:
            add("|".join(sorted(dois)), num, ref, path, "structure_number_not_in_ledger")
        elif not any(r["refcode"] == ref and r["doi"] in dois for r in expected):
            add("|".join(sorted(dois)), num, ref, path, "structure_identity_mismatch",
                "Expected " + "|".join(f'{r["doi"]}:{r["refcode"]}' for r in expected))
    for num, rows in by_number.items():
        if num not in structures:
            for row in rows:
                add(row["doi"], num, row["refcode"], metadata, "ledger_number_without_structure_card")
        if len(structures[num]) > 1:
            add("", num, "", "|".join(map(str, structures[num])), "multiple_structure_cards_for_number")
    return ledger, issues


def save_report(ledger, issues, output_dir):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / "ledger_reconciliation_issues.csv"
    with target.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(issues)
    summary = output_dir / "ledger_reconciliation_summary.csv"
    counts = Counter(row["issue"] for row in issues)
    with summary.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["issue", "count"])
        writer.writeheader()
        writer.writerows({"issue": key, "count": val} for key, val in sorted(counts.items()))
    return target, summary
