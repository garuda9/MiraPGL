"""
MiraPGL Permanent Append-Only 256-Bit ID Authority (v1.0.0)
- ID format: PYR-ID-<64 hex chars> (256-bit SHA-256, 2^256 ≈ 1.15e77 possible IDs)
- Capacity vs UUIDv4 (2^122): ~2.1e40x larger (far beyond 1,000x requirement)
- Quantum margin (Grover's algorithm): 128-bit effective collision/preimage resistance
- Append-only ledger (spec/id_ledger.jsonl): IDs are NEVER deleted, recycled, or overwritten.
"""

from datetime import datetime, timezone
import hashlib
import json
import os
from typing import Dict

LEDGER_REL = os.path.join("spec", "id_ledger.jsonl")
MIGRATIONS_REL = os.path.join("spec", "id_migrations.jsonl")


def _ledger_path(root_dir: str) -> str:
    return os.path.join(root_dir, LEDGER_REL)


def _migrations_path(root_dir: str) -> str:
    return os.path.join(root_dir, MIGRATIONS_REL)


def load_migrations(root_dir: str) -> Dict[str, str]:
    """Return mapping: old_id -> new_id from append-only spec/id_migrations.jsonl."""
    path = _migrations_path(root_dir)
    mapping: Dict[str, str] = {}
    if not os.path.exists(path):
        return mapping
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            mapping[rec["old_id"]] = rec["new_id"]
    return mapping


def supersede_id(root_dir: str, old_id: str, new_category: str, new_name: str, reason: str) -> str:
    """
    Keep old_id permanently in id_ledger.jsonl, mint a new permanent 256-bit ID,
    and append old_id -> new_id to spec/id_migrations.jsonl.
    """
    new_id = mint_permanent_id(root_dir, new_category, new_name)
    if new_id == old_id:
        raise ValueError("Cannot supersede an ID with itself")
    rec = {
        "old_id": old_id,
        "new_id": new_id,
        "reason": reason,
        "migrated_at": datetime.now(timezone.utc).isoformat(),
    }
    path = _migrations_path(root_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    return new_id


def resolve_id(root_dir: str, target_id: str) -> str:
    """Follow the supersession chain old -> new -> latest with cycle protection."""
    migrations = load_migrations(root_dir)
    seen = {target_id}
    cur = target_id
    while cur in migrations:
        nxt = migrations[cur]
        if nxt in seen:
            raise ValueError(f"Circular ID migration detected involving {nxt}")
        seen.add(nxt)
        cur = nxt
    return cur


def load_ledger(root_dir: str) -> Dict[str, Dict[str, str]]:
    """Return mapping: canonical_key -> {'id': 'PYR-ID-...', 'category': ..., 'minted_at': ...}"""
    path = _ledger_path(root_dir)
    entries: Dict[str, Dict[str, str]] = {}
    if not os.path.exists(path):
        return entries
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            entries[rec["key"]] = rec
    return entries


def mint_permanent_id(root_dir: str, category: str, name: str) -> str:
    """
    Return the existing permanent ID for (category, name), or mint and append
    a new immutable 256-bit ID to spec/id_ledger.jsonl.
    """
    canonical_key = f"{category}::{name}"
    ledger = load_ledger(root_dir)
    if canonical_key in ledger:
        return ledger[canonical_key]["id"]

    used_ids = {rec["id"] for rec in ledger.values()}
    nonce = 0
    while True:
        material = f"MIRAPGL-PERM-V1|{canonical_key}|{nonce}".encode("utf-8")
        digest = hashlib.sha256(material).hexdigest()
        perm_id = f"PYR-ID-{digest}"
        if perm_id not in used_ids:
            break
        nonce += 1

    rec = {
        "id": perm_id,
        "key": canonical_key,
        "category": category,
        "name": name,
        "bits": 256,
        "minted_at": datetime.now(timezone.utc).isoformat(),
    }
    path = _ledger_path(root_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    return perm_id


def sync_from_registry(root_dir: str) -> int:
    """Ensure every item in spec/registry.json has a permanent 256-bit ID in the append-only ledger."""
    reg_path = os.path.join(root_dir, "spec", "registry.json")
    reg = json.load(open(reg_path, "r", encoding="utf-8"))
    minted = 0
    for cat, mapping in reg.items():
        if not isinstance(mapping, dict):
            continue
        for short_id, label in mapping.items():
            key = f"{cat}::{short_id}::{label}"
            before = len(load_ledger(root_dir))
            mint_permanent_id(root_dir, cat, f"{short_id}::{label}")
            after = len(load_ledger(root_dir))
            if after > before:
                minted += 1
    return minted


if __name__ == "__main__":
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    new_count = sync_from_registry(root)
    total = len(load_ledger(root))
    print(f"[ID-LEDGER] Permanent 256-bit IDs in spec/id_ledger.jsonl: {total} (newly minted: {new_count})")
