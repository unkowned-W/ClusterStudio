"""Rebuild local PDF/SI/MD/card/CIF reconciliation without altering source files."""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

try:
    from .merge_structures import _excluded
    from .si_review import excluded_dois as si_review_excluded
except ImportError:
    from merge_structures import _excluded
    from si_review import excluded_dois as si_review_excluded

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def stem(doi):
    return re.sub(r"[^A-Za-z0-9.\-]+", "_", doi.strip()).strip("._").lower()


def files(folder, suffixes):
    return {path.stem.lower(): path for path in (ROOT / folder).glob("*")
            if path.is_file() and path.suffix.lower() in suffixes and path.stat().st_size}


def paths(paths):
    return "|".join(sorted(str(path.relative_to(ROOT)).replace("\\", "/") for path in paths))


def si_doi_key(filename, doi_keys):
    prefix = re.split(r"_si(?:[_-]|$)", filename, maxsplit=1, flags=re.IGNORECASE)[0].lower()
    if prefix in doi_keys:
        return prefix
    publisher = re.match(r"^(anie\d{8,9}|cg\dc\d{5})", prefix)
    if publisher:
        token = publisher[1]
        suffix = ("anie." + token[4:]) if token.startswith("anie") else ("acs.cgd." + token[2:])
        matches = [key for doi, key in doi_keys.items() if doi.endswith(suffix)]
        if len(matches) == 1:
            return matches[0]
    return prefix


def excluded_si_file(path, excluded_keys):
    key = si_doi_key(path.stem, excluded_keys)
    return any(key == excluded or re.fullmatch(re.escape(excluded) + r"[_-]\d+", key)
               for excluded in excluded_keys.values())


def write_csv(path, rows, fields):
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def stage_issues(pdf, md, si, si_md, cards, cif_paths, structure_cards, excluded_dois=(), si_review_dois=()):
    """Check file-level extraction handoffs in canonical directories."""
    findings = []
    excluded_keys = {doi: stem(doi) for doi in excluded_dois}
    excluded_stems = set(excluded_keys.values())
    reviewed_si_keys = {doi: stem(doi) for doi in si_review_dois}

    def add(doi, kind, path, detail):
        findings.append({"doi": doi, "issue": kind, "compound": "", "ccdc_number": "",
                         "refcode": "", "detail": f"{paths([path])}: {detail}"})

    main_md = {key: path for key, path in md.items()
               if not re.search(r"_si(?:[_-]|$)", key, re.IGNORECASE)}
    card_keys = {stem(doi): doi for doi in cards}
    for key, path in pdf.items():
        if key in excluded_stems:
            continue
        if key not in main_md:
            add(card_keys.get(key, ""), "pdf_without_md", path, "no same-stem main-text Markdown")
    for key, path in main_md.items():
        if key in excluded_stems:
            continue
        if key not in card_keys:
            add("", "md_without_article_card", path, "no matching DOI article card")

    converted = {path.stem.lower() for path in (*si_md, *si) if path.suffix.lower() == ".md"}
    source_stems = {path.stem.lower() for path in si if path.suffix.lower() in {".pdf", ".doc", ".docx"}}
    for path in si:
        if excluded_si_file(path, excluded_keys):
            continue
        if excluded_si_file(path, reviewed_si_keys):
            continue
        source_stem = path.stem.lower()
        # A lone numbered SI source may have been converted to the unnumbered name.
        base = re.sub(r"_si_01$", "_si", source_stem)
        single_numbered_source = (base != source_stem and base in converted
                                  and not any(re.fullmatch(re.escape(base) + r"_\d+", name)
                                              for name in source_stems if name != source_stem))
        if (path.suffix.lower() in {".pdf", ".doc", ".docx"}
                and source_stem not in converted and not single_numbered_source):
            add("", "si_source_without_md", path, "no same-stem SI Markdown")
    for path in {p.resolve(): p for p in (*si_md, *(p for p in si if p.suffix.lower() == ".md"))}.values():
        if excluded_si_file(path, excluded_keys):
            continue
        if not any(path.stem.lower().startswith(key + "_si") for key in card_keys):
            add("", "si_md_without_article_card", path, "no matching DOI article card")

    # Provenance is per file: another card with the same number cannot hide a missed CIF.
    cif_by_path = {path.resolve(): path for path in cif_paths}
    split_root = (ROOT / "data/list/flexible_cif_blocks").resolve()
    for path in split_root.glob("*.cif"):
        if path.is_file() and path.stat().st_size:
            cif_by_path[path.resolve()] = path
    # A card for a verified split block also represents its unsplit original.
    split_origins = {}
    block_map = ROOT / "data/list/flexible_cif_block_map.csv"
    if block_map.is_file():
        with block_map.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if not row.get("output_cif") or not row.get("source_cif"):
                    continue
                output = Path(row["output_cif"])
                origin = Path(row["source_cif"])
                # Preview may overwrite the report; the on-disk split file is authoritative.
                if (output.is_file() and output.stat().st_size
                        and output.resolve().is_relative_to(split_root)
                        and origin.resolve().is_relative_to((ROOT / "cifs").resolve())):
                    split_origins[output.resolve()] = origin.resolve()
    project_cifs_by_name = defaultdict(list)
    for path in ROOT.rglob("*.cif"):
        if (path.is_file() and path.stat().st_size
                and path.resolve().is_relative_to(ROOT.resolve())
                and ".git" not in path.relative_to(ROOT).parts):
            project_cifs_by_name[path.name.lower()].append(path)
    represented = set()
    for card_path, structure in structure_cards:
        source = str(structure.get("source_cif") or "").strip()
        if not source:
            add("", "structure_card_without_source_cif", card_path, "source_cif is empty")
            continue
        source_path = Path(source.replace("\\", "/"))
        if not source_path.is_absolute():
            source_path = ROOT / source_path
        resolved = source_path.resolve()
        name = source_path.name.lower()
        candidates = project_cifs_by_name.get(name, [])
        canonical = [path for path in candidates if path.resolve() in cif_by_path]
        if resolved.is_relative_to(ROOT.resolve()) and resolved.is_file() and resolved.suffix.lower() == ".cif":
            cif = cif_by_path.get(resolved, source_path)
        elif len(canonical) == 1:
            cif = canonical[0]
        elif len(candidates) == 1:
            cif = candidates[0]
        elif candidates:
            add("", "structure_card_source_ambiguous", card_path,
                f"source_cif {source} has multiple project files: {paths(candidates)}")
            continue
        else:
            add("", "structure_card_source_cif_missing", card_path,
                f"source_cif has no same-name CIF in project: {source}")
            continue
        represented.add(cif.resolve())
        # A moved source in another project folder still represents the canonical CIF.
        represented.update(path.resolve() for path in canonical)
        if cif.resolve() in split_origins:
            represented.add(split_origins[cif.resolve()])
        text = cif.read_text(encoding="utf-8-sig", errors="replace")
        internal = set(re.findall(r"(?im)^\s*_database_code_depnum_ccdc(?:_archive)?\s+(?:['\"]?CCDC\s*[-:]?\s*)?(\d{5,8})\b", text))
        filename = re.match(r"^(\d{5,8})(?:_|$)", cif.stem)
        number = str(structure.get("ccdc_number") or "").strip().removesuffix(".0")
        expected = internal or ({filename[1]} if filename else set())
        if number and expected and number not in expected:
            add("", "structure_card_ccdc_mismatch", card_path, f"source_cif {paths([cif])} has CCDC {sorted(expected)}, card has {number}")
        ref = str(structure.get("refcode") or "").strip().upper()
        source_block = str(structure.get("source_data_block") or "").strip().upper()
        blocks = {block.upper() for block in re.findall(r"(?im)^\s*data_([A-Z]{6}\d{0,2})\s*$", text)
                  if block.upper() != "GLOBAL"}
        expected_block = source_block or ref
        if expected_block and not expected_block.startswith("LOCAL_") and blocks and expected_block not in blocks:
            add("", "structure_card_refcode_mismatch", card_path,
                f"source_cif {paths([cif])} has data block {sorted(blocks)}, card expects {expected_block}")
    for cif in cif_paths:
        if cif.resolve() not in represented:
            add("", "cif_without_structure_card", cif, "no structure card with this source_cif")
    return findings


def main(metadata_csv: Path | None = None):
    metadata_csv = metadata_csv or DATA / "list" / "structures.csv"
    if not metadata_csv.is_file():
        raise FileNotFoundError(f"Export metadata CSV first: {metadata_csv}")
    excluded_dois = _excluded(DATA / "list" / "excluded_dois.csv")
    excluded_keys = {doi: stem(doi) for doi in excluded_dois}
    excluded_stems = set(excluded_keys.values())
    pdf = files("documents/main text", {".pdf"})
    md = files("documents/main text/md", {".md"})
    si = [path for path in (ROOT / "documents/si").glob("*")
          if path.is_file() and path.stat().st_size and path.suffix.lower() in {".pdf", ".doc", ".docx", ".md", ".cif"}]
    si_md = [path for folder in (ROOT / "documents/main text/md", ROOT / "documents/si/md")
             for path in folder.glob("*.md") if path.is_file() and path.stat().st_size
             and re.search(r"_si(?:[_-]|$)", path.stem, re.IGNORECASE)]
    si_pending = [path for path in (DATA / "list/si_review_pending/si_md").glob("*.md") if path.stat().st_size]
    by_si = defaultdict(list)

    cifs_by_number, cifs_by_refcode = defaultdict(list), defaultdict(list)
    cif_files = [path for path in (ROOT / "cifs").glob("*.cif") if path.is_file() and path.stat().st_size]
    for path in cif_files:
        match = re.fullmatch(r"(\d+)(?:_([a-zA-Z]{6}\d{0,2}))?", path.stem)
        if match:
            cifs_by_number[match[1]].append(path)
            if match[2]:
                cifs_by_refcode[match[2].upper()].append(path)

    catalog = defaultdict(list)
    with metadata_csv.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            doi = row["doi"].strip().lower()
            if doi not in excluded_dois:
                catalog[doi].append(row)
    article_cards_dir = ROOT / "rare_earth_cluster_skill" / "document_card"
    structure_cards_dir = ROOT / "rare_earth_cluster_skill" / "cif_card"
    cards = {}
    for path in article_cards_dir.glob("*.json"):
        try:
            card = json.loads(path.read_text(encoding="utf-8-sig"))
            doi = card["doi"].strip().lower()
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if doi in excluded_dois:
            continue
        if doi in cards:
            raise ValueError(f"duplicate DOI card: {doi}: {cards[doi][0]} and {path}")
        cards[doi] = (path, card)

    structure_cards_by_doi, structure_cards_by_number = defaultdict(set), defaultdict(set)
    structure_cards = []
    for path in structure_cards_dir.glob("*.json"):
        try:
            structure = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(structure, dict):
            continue
        structure_cards.append((path, structure))
        number = str(structure.get("ccdc_number") or "").strip()
        if number:
            structure_cards_by_number[number].add(path)
        for doi in structure.get("dois") or []:
            if isinstance(doi, str) and doi.strip():
                structure_cards_by_doi[doi.strip().lower()].add(path)

    required = {}
    si_required_path = DATA / "list" / "si_required.csv"
    if si_required_path.is_file():
        with si_required_path.open(encoding="utf-8-sig", newline="") as handle:
            required = {row["doi"].strip().lower(): row for row in csv.DictReader(handle)}

    synthesis_gaps = defaultdict(list)
    for doi, (_, card) in cards.items():
        for index, compound in enumerate(card.get("list_of_rare_earth_compounds", []), 1):
            synthesis = compound.get("synthesis") or {}
            if synthesis.get("main_text_has_explicit_synthesis") or synthesis.get("si_used"):
                continue
            reagents = synthesis.get("reagents") or []
            missing = []
            if not any(str(item.get("name") or "").strip() for item in reagents if isinstance(item, dict)):
                missing.append("reagent names")
            if not any(re.search(r"\d", str(item.get("amount") or "")) for item in reagents if isinstance(item, dict)):
                missing.append("reagent amounts")
            if not str(synthesis.get("procedure") or "").strip():
                missing.append("procedure")
            if not missing:
                missing = ["synthesis provenance flag"]
            synthesis_gaps[doi].append({"doi": doi, "compound_index": index,
                                        "compound_label": compound.get("compound_label") or f"compound {index}",
                                        "missing": "; ".join(missing)})

    ledger, issues = [], []
    def issue(doi, kind, detail, compound="", ccdc="", refcode=""):
        issues.append({"doi": doi, "issue": kind, "compound": compound, "ccdc_number": ccdc,
                       "refcode": refcode, "detail": detail})

    all_dois = sorted(set(catalog) | set(cards))
    doi_keys = {doi: stem(doi) for doi in all_dois}
    for path in (*si, *si_md, *si_pending):
        if excluded_si_file(path, excluded_keys):
            continue
        by_si[si_doi_key(path.stem, doi_keys)].append(path)
    for doi in all_dois:
        key = stem(doi)
        paper_pdf = pdf.get(key)
        paper_md = md.get(key)
        paper_si = by_si.get(key, [])
        card_path, card = cards.get(doi, (None, {}))
        compounds = card.get("list_of_rare_earth_compounds") or []
        known = catalog.get(doi, [])
        by_number = defaultdict(set)
        for row in known:
            by_number[row["ccdc_number"].strip().removesuffix(".0")].add(row["refcode"].upper())
        card_numbers, card_refs, unnumbered, missing_cifs = set(), set(), 0, set()
        for index, compound in enumerate(compounds, 1):
            label = f"{index}: {compound.get('compound_label') or f'compound {index}'}"
            numbers = {str(number).strip().removesuffix(".0") for number in (compound.get("ccdc_numbers") or []) if str(number).strip()}
            refs = {str(ref).strip().upper() for ref in (compound.get("ccdc_refcodes") or []) if str(ref).strip()}
            card_refs.update(refs)
            if not numbers and not refs:
                unnumbered += 1
                issue(doi, "card_structure_without_ccdc", "card compound has no CCDC number or refcode; cannot link to CIF reliably", label)
            for number in numbers:
                card_numbers.add(number)
                if not cifs_by_number.get(number):
                    missing_cifs.add(number)
                    issue(doi, "card_ccdc_without_local_cif", "CCDC number recorded in card, no local CIF; CCDC availability not inferred", label, number)
                if number not in by_number:
                    issue(doi, "card_ccdc_not_in_catalog", "card number is absent from the selected structures catalog for this DOI", label, number)
            for ref in refs:
                if ref not in {code for number in numbers for code in by_number.get(number, set())}:
                    issue(doi, "card_refcode_unverified", "refcode not paired with card CCDC number in catalog", label, "|".join(sorted(numbers)), ref)
        extra = sorted(number for number, refs in by_number.items()
                       if number not in card_numbers and not refs.intersection(card_refs))
        structure_paths = structure_cards_by_doi.get(doi, set()) | {
            path for number in card_numbers for path in structure_cards_by_number.get(number, set())}
        missing_structure_cards = sorted(number for number in card_numbers
                                         if cifs_by_number.get(number) and not structure_cards_by_number.get(number))
        for number in missing_structure_cards:
            issue(doi, "local_cif_without_structure_card", "local CIF exists but no extracted CIF structure card", "", number)
        for number in extra:
            for ref in sorted(by_number[number]):
                issue(doi, "catalog_structure_not_in_card", "catalog contains DOI-linked structure not represented by a card CCDC number", "", number, ref)
        for number in by_number:
            if not cifs_by_number.get(number):
                issue(doi, "catalog_ccdc_without_local_cif", "catalog CCDC number has no local CIF", "", number,
                      "|".join(sorted(by_number[number])))
        if not paper_pdf:
            issue(doi, "missing_pdf", "no same-DOI local article PDF")
        if not paper_md:
            issue(doi, "missing_md", "no same-DOI nonempty main-text Markdown")
        if not card_path:
            issue(doi, "missing_card", "no local DOI paper card")
        ledger.append({"doi": doi, "pdf": paths([paper_pdf]) if paper_pdf else "",
                       "si": paths(paper_si), "md": paths([paper_md]) if paper_md else "",
                       "card": paths([card_path]) if card_path else "",
                       "cif_card": paths(structure_paths),
                       "structure_cards": len(structure_paths),
                       "card_ccdc_without_structure_card": "|".join(missing_structure_cards),
                       "cif_files": paths({path for number in set(by_number) | card_numbers
                                           for path in cifs_by_number.get(number, [])} |
                                          {path for ref in card_refs for path in cifs_by_refcode.get(ref, [])}),
                       "compounds": len(compounds), "card_structures_without_ccdc": unnumbered,
                       "card_ccdc_without_cif": "|".join(sorted(missing_cifs)),
                       "catalog_structures_not_in_card": "|".join(extra),
                       "catalog_structures": len(known),
                       "catalog_cifs": sum(bool(cifs_by_number.get(number)) for number in by_number),
                       "synthesis_gaps": len(synthesis_gaps.get(doi, [])),
                       "legacy_si_required": "pending" if doi in required else ""})

    card_stems = {stem(doi) for doi in cards}
    for collection, kind in ((pdf, "pdf_without_card"), (md, "md_without_card")):
        for filename, path in collection.items():
            if filename in excluded_stems:
                continue
            if kind == "md_without_card" and re.search(r"_si(?:[_-]|$)", filename):
                continue
            if filename not in card_stems:
                issue("", kind, str(path.relative_to(ROOT)))
    for si_stem, si_paths in by_si.items():
        if si_stem not in card_stems:
            issue("", "si_without_card", paths(si_paths))
    catalog_numbers = {row["ccdc_number"].strip().removesuffix(".0") for rows in catalog.values() for row in rows}
    card_numbers_global = {str(number).strip().removesuffix(".0") for _, card in cards.values()
                           for compound in card.get("list_of_rare_earth_compounds", [])
                           for number in (compound.get("ccdc_numbers") or [])}
    for number, cif_paths in cifs_by_number.items():
        if number not in catalog_numbers:
            issue("", "cif_not_in_catalog", paths(cif_paths), "", number)
        if number not in card_numbers_global:
            issue("", "cif_without_card_reference", paths(cif_paths), "", number)
        for cif_path in cif_paths:
            text = cif_path.read_text(encoding="utf-8-sig", errors="replace")
            if not re.search(r"(?m)^_chemical_formula_(?:sum|moiety)\s+(?![.?](?:\s|$))\S", text, re.IGNORECASE):
                issue("", "cif_formula_unavailable", str(cif_path.relative_to(ROOT)), "", number)

    extraction_gaps = stage_issues(pdf, md, si, si_md, cards, cif_files, structure_cards,
                                   excluded_dois, si_review_excluded(DATA / "list" / "si_review_decisions.csv"))
    issues.extend(extraction_gaps)
    ledger_fields = ["doi", "pdf", "si", "md", "card", "cif_card", "structure_cards",
                     "card_ccdc_without_structure_card", "cif_files", "compounds",
                     "card_structures_without_ccdc", "card_ccdc_without_cif",
                     "catalog_structures_not_in_card", "catalog_structures", "catalog_cifs",
                     "synthesis_gaps", "legacy_si_required"]
    (DATA / "list").mkdir(parents=True, exist_ok=True)
    write_csv(DATA / "list" / "final_integrity_ledger.csv", ledger, ledger_fields)
    write_csv(DATA / "list" / "final_integrity_issues.csv", issues, ["doi", "issue", "compound", "ccdc_number", "refcode", "detail"])
    write_csv(DATA / "list" / "final_extraction_gaps.csv", extraction_gaps,
              ["doi", "issue", "compound", "ccdc_number", "refcode", "detail"])
    write_csv(DATA / "list" / "final_synthesis_gaps.csv",
              [item for items in synthesis_gaps.values() for item in items],
              ["doi", "compound_index", "compound_label", "missing"])
    targets = sorted({(item["ccdc_number"], item["doi"]) for item in issues
                      if item["issue"] == "card_ccdc_without_local_cif"})
    write_csv(DATA / "list" / "final_missing_cif_targets.csv",
              [{"ccdc_number": number, "doi": doi} for number, doi in targets], ["ccdc_number", "doi"])
    counts = Counter(item["issue"] for item in issues)
    # Preserve CIF duplicate columns whenever the generated ledger is rebuilt.
    if __package__:
        from .audit_cif_alignment import scan as audit_cif_alignment
    else:
        from audit_cif_alignment import scan as audit_cif_alignment
    audit_cif_alignment(cif_folders=(ROOT / "cifs",))
    print(f"Extraction gaps={len(extraction_gaps)} report={DATA / 'list' / 'final_extraction_gaps.csv'}")
    print(f"DOIs={len(ledger)} issues={len(issues)} counts={dict(counts)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metadata", type=Path, default=DATA / "list" / "structures.csv")
    main(parser.parse_args().metadata)
