#!/usr/bin/env python3
"""
MiraPGL Naming & Accidental-Rename Repair Utility
Audits and repairs mixed MiraPGL / MiraPGL naming and accidental file renames
without mutating append-only spec/id_ledger.jsonl or breaking CI.

Usage:
  python3 scripts/fix_mirapgl_naming.py --audit
  python3 scripts/fix_mirapgl_naming.py --apply --dry-run
  python3 scripts/fix_mirapgl_naming.py --apply
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

SKIP_DIRS = {".git", "target", "node_modules", "__pycache__", ".mirapgl_env", "dist", "build"}
IMMUTABLE_FILES = {
    Path("spec/id_ledger.jsonl"),
    Path("docs/instructions.md"),  # Append-only per mira-one-stop ledger rules (I1/I2)
}
TEXT_EXTS = {
    ".md", ".yml", ".yaml", ".json", ".toml", ".txt", ".py", ".js", ".rs", ".sh", ".cmd", ".mj"
}


def run_cmd(cmd: list[str]) -> tuple[int, str]:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def audit_repo(root: Path) -> dict[str, list[str]]:
    report: dict[str, list[str]] = {
        "git_remotes": [],
        "mixed_filenames": [],
        "stray_mirapgl_ext": [],
        "brand_drift_docs_ci": [],
        "recent_git_renames": [],
    }

    rc, out = run_cmd(["git", "-C", str(root), "remote", "-v"])
    if rc == 0 and out:
        report["git_remotes"] = out.splitlines()

    rc, out = run_cmd(["git", "-C", str(root), "log", "-n", "15", "--summary", "--diff-filter=R", "--oneline"])
    if rc == 0 and out:
        report["recent_git_renames"] = out.splitlines()

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fname in filenames:
            fpath = Path(dirpath) / fname
            rel = fpath.relative_to(root)
            low = fname.lower()

            if "mirapgl" in low or "mirapgl" in low:
                report["mixed_filenames"].append(str(rel))

            if fname.endswith(".mirapgl"):
                report["stray_mirapgl_ext"].append(str(rel))

            if rel in IMMUTABLE_FILES or fpath.suffix.lower() not in TEXT_EXTS:
                continue

            try:
                text = fpath.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue

            rel_str = str(rel).replace("\\", "/")
            if rel_str.startswith((".github/", "docs/", "README")) or rel_str == "CHANGELOG.md":
                if "MiraPGL" in text or "github.com/garuda9/MiraPGL" in text:
                    report["brand_drift_docs_ci"].append(rel_str)

    return report


def fix_brand_in_docs_and_ci(root: Path, dry_run: bool = True) -> list[str]:
    """Safely standardize brand & repo URLs in docs, README, and CI workflows to MiraPGL
    while leaving Python module paths (mirapgl/), Rust crate paths, and immutable ledgers intact."""
    changed: list[str] = []
    targets: list[Path] = []

    for rel_name in ["README.md", "CHANGELOG.md"]:
        p = root / rel_name
        if p.exists():
            targets.append(p)

    for folder in [".github/workflows", "docs"]:
        d = root / folder
        if d.exists():
            for p in d.rglob("*"):
                if p.is_file() and p.relative_to(root) not in IMMUTABLE_FILES and p.suffix.lower() in TEXT_EXTS:
                    targets.append(p)

    replacements = [
        ("https://github.com/garuda9/MiraPGL", "https://github.com/garuda9/MiraPGL"),
        ("github.com/garuda9/MiraPGL", "github.com/garuda9/MiraPGL"),
        ("MiraPGL CI", "MiraPGL CI"),
        ("MiraPGL", "MiraPGL"),
    ]

    for path in targets:
        try:
            original = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        updated = original
        for old, new in replacements:
            updated = updated.replace(old, new)

        if updated != original:
            rel = str(path.relative_to(root))
            changed.append(rel)
            if not dry_run:
                path.write_text(updated, encoding="utf-8")

    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit and fix MiraPGL/MiraPGL naming drift.")
    parser.add_argument("--root", default=".", help="Repository root directory")
    parser.add_argument("--audit", action="store_true", help="Print full audit report")
    parser.add_argument("--apply", action="store_true", help="Apply safe brand fixes to docs/README/CI")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without writing files")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    report = audit_repo(root)

    if args.audit or not args.apply:
        print("=== MiraPGL Naming & Rename Audit ===")
        for section, items in report.items():
            print(f"\n[{section}] ({len(items)})")
            for item in items:
                print(f"  - {item}")

    if args.apply:
        changed = fix_brand_in_docs_and_ci(root, dry_run=args.dry_run)
        mode = "DRY-RUN" if args.dry_run else "APPLIED"
        print(f"\n=== Brand Standardization ({mode}) ===")
        if not changed:
            print("  No docs/CI brand drift files needed updates.")
        else:
            for item in changed:
                print(f"  - {item}")
        print("\nNote: spec/id_ledger.jsonl, docs/instructions.md, and Python module paths (mirapgl/) were intentionally preserved.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
