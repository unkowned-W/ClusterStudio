"""Split multi-data-block CIF files into independent process files.

The source CIF files are read-only for this operation.  Each non-GLOBAL
``data_`` block is written to a separate CIF, and a CSV records the exact
source file, block name, CCDC number, and refcode discovered from that block.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from scripts.extract_cif_structures import cif_blocks, parse_cif, value


def _identifier(block_name: str, block_text: str) -> tuple[str, str]:
    """Return ``(ccdc_number, refcode)`` when either is present."""
    scalars, _ = parse_cif(Path("__block__.cif"), block_text)
    archive = value(scalars.get("_database_code_depnum_ccdc_archive")) or ""
    number_match = re.search(r"(?:CCDC\s*)?(\d{5,8})\b", archive, re.IGNORECASE)
    number = number_match.group(1) if number_match else ""
    candidates = [
        block_name.removeprefix("CSD_CIF_").upper(),
        value(scalars.get("_database_code_csd")),
    ]
    refcodes = [item.upper() for item in candidates
                if item and re.fullmatch(r"[A-Z]{6}\d{0,2}", item.upper())]
    return number, (refcodes[0] if refcodes else "")


def split_directory(source_dir: str | Path, output_dir: str | Path,
                    report_path: str | Path | None = None,
                    source_report_path: str | Path | None = None,
                    execute: bool = False, selected_names: list[str] | None = None) -> list[dict[str, str]]:
    """Inspect and optionally split all cifs in ``source_dir``.

    Existing split files with the same content are left untouched.  The
    report is always written when ``report_path`` is provided.
    """
    source_dir, output_dir = Path(source_dir), Path(output_dir)
    if not source_dir.is_dir():
        raise FileNotFoundError(source_dir)
    rows: list[dict[str, str]] = []
    source_rows: list[dict[str, str]] = []
    if selected_names is None:
        sources = sorted(source_dir.glob("*.cif"), key=lambda p: p.name.casefold())
    else:
        if any(not isinstance(name, str) or Path(name).name != name or not name.endswith(".cif") for name in selected_names):
            raise ValueError("invalid selected CIF filename")
        sources = [source_dir / name for name in sorted(set(selected_names), key=str.casefold)
                   if (source_dir / name).is_file() and not (source_dir / name).is_symlink()]
    for source in sources:
        try:
            blocks = [(name, body) for name, body in cif_blocks(source)
                      if name.upper() != "GLOBAL"]
        except OSError as exc:
            rows.append({"source_cif": source.name, "output_cif": "", "data_block": "",
                         "ccdc_number": "", "refcode": "", "status": "failed",
                         "detail": str(exc)})
            source_rows.append({"source_cif": str(source), "block_count": "", "block_names": "",
                                "status": "failed", "detail": str(exc)})
            continue
        if len(blocks) <= 1:
            rows.append({"source_cif": source.name, "output_cif": "", "data_block": "",
                         "ccdc_number": "", "refcode": "", "status": "single_block",
                         "detail": "not split"})
            source_rows.append({"source_cif": str(source), "block_count": str(len(blocks)),
                                "block_names": "|".join(name for name, _ in blocks),
                                "status": "single_block", "detail": "not split"})
            continue
        source_rows.append({"source_cif": str(source), "block_count": str(len(blocks)),
                            "block_names": "|".join(name for name, _ in blocks),
                            "status": "needs_split", "detail": "more than one non-GLOBAL data block"})
        # Distinct blocks may have identical or similarly sanitized names.
        # Give colliding outputs stable ordinal suffixes instead of overwriting.
        from collections import Counter
        safe_names = [re.sub(r"[^A-Za-z0-9_.-]+", "_", name) or f"BLOCK{i}"
                      for i, (name, _) in enumerate(blocks, 1)]
        repeated = Counter(name.casefold() for name in safe_names)
        for index, (block_name, body) in enumerate(blocks, 1):
            number, refcode = _identifier(block_name, body)
            safe_name = safe_names[index - 1]
            if repeated[safe_name.casefold()] > 1:
                safe_name = f"{safe_name}__{index}"
            output_name = f"{source.stem}__{safe_name}.cif"
            destination = output_dir / output_name
            status = "preview"
            detail = ""
            if execute:
                try:
                    output_dir.mkdir(parents=True, exist_ok=True)
                    if destination.exists():
                        if destination.read_text(encoding="utf-8-sig", errors="replace").strip() == body.strip():
                            status = "existing"
                        else:
                            status, detail = "conflict", "destination exists with different content; not overwritten"
                    else:
                        destination.write_text(body.rstrip() + "\n", encoding="utf-8")
                        status = "saved"
                except OSError as exc:
                    status, detail = "failed", str(exc)
            rows.append({"source_cif": str(source), "output_cif": str(destination),
                         "data_block": block_name, "ccdc_number": number,
                         "refcode": refcode, "status": status, "detail": detail})
    if report_path:
        report_path = Path(report_path)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        fields = ["source_cif", "output_cif", "data_block", "ccdc_number", "refcode", "status", "detail"]
        with report_path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
    if source_report_path:
        source_report_path = Path(source_report_path)
        source_report_path.parent.mkdir(parents=True, exist_ok=True)
        fields = ["source_cif", "block_count", "block_names", "status", "detail"]
        with source_report_path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(source_rows)
    return rows


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_dir", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--source-report", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    result = split_directory(args.source_dir, args.output_dir, args.report,
                             args.source_report, args.execute)
    from collections import Counter
    print(dict(Counter(row["status"] for row in result)))



