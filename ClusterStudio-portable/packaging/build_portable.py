"""Create a clean source-only portable package using the user's CSD Python at runtime.

The CSD Python interpreter and its license/database are never redistributed.
"""
from __future__ import annotations

import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_DIRS = {"__pycache__", ".ipynb_checkpoints", ".playwright-cli", "node_modules"}
EXCLUDE_FILES = {"local_config.json", "model_settings.json", ".env"}


def ignore(directory: str, entries: list[str]) -> set[str]:
    path = Path(directory)
    return {name for name in entries if name in EXCLUDE_DIRS
            or name in EXCLUDE_FILES or name.endswith((".pyc", ".log"))
            or (path.name == "app" and name.startswith("test_") and name.endswith(".py"))
            or (path.name in {"scripts", "ledger_review"} and name.startswith("test_") and name.endswith(".py"))}


def build(destination: Path) -> Path:
    destination = destination.resolve()
    if destination == ROOT:
        raise ValueError("Refusing to write over the project root")
    if destination.exists():
        raise FileExistsError(f"Destination exists; will not overwrite: {destination}")
    destination.mkdir(parents=True)
    try:
        for name in ("app", "scripts", "skills", "packaging"):
            shutil.copytree(ROOT / name, destination / name, ignore=ignore)
        for name in ("Start Cluster Studio.cmd", "activate_csd.bat", "activate_csd.ps1", "requirements.txt"):
            shutil.copy2(ROOT / name, destination / name)
        (destination / "docs").mkdir()
        for name in ("manual_web.md", "ledger_review_advice.md"):
            shutil.copy2(ROOT / "docs" / name, destination / "docs" / name)
        shutil.copy2(ROOT / "packaging" / "README_release.md", destination / "README.md")
        for name in ("data/list", "data/runs", "data/log", "documents/main text/md",
                     "documents/si/md", "documents/review/md", "cifs", "inputs",
                     "rare_earth_cluster_skill/document_card", "rare_earth_cluster_skill/cif_card",
                     "rare_earth_cluster_skill/review_card", "rare_earth_cluster_skill/reference"):
            (destination / name).mkdir(parents=True, exist_ok=True)
        return destination
    except Exception:
        shutil.rmtree(destination)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New, nonexistent staging directory")
    args = parser.parse_args()
    print(f"Created clean program staging directory: {build(args.destination)}")
    print("The user supplies CSD Python (including requests), database, browser and optional tools.")


if __name__ == "__main__":
    main()
