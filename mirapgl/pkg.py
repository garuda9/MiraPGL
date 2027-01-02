"""
MiraPGL Package Manager (v1.0.0)
Manages mirapgl.toml project manifests and SHA-256 locked mirapgl.lock.json dependencies
with the curated built-in commercial modules usable via `use <pkg>`:
  astro, dtn-bpv7, tensor, web, crypto
"""

import hashlib
import json
import os
from typing import Any, Dict, List

from .runtime import MiraIOError
from .spec_loader import load_spec

try:
    _VERSIONS = load_spec("versions.json")
    _PKG_VER = str(_VERSIONS.get("mirapgl-lang", "1.2.1"))
except Exception:
    _PKG_VER = "1.2.1"

BUILTIN_REGISTRY: Dict[str, Dict[str, Any]] = {
    "astro": {
        "version": _PKG_VER,
        "desc": "Orbital mechanics, Hohmann transfer, vis-viva, and delta-V helpers",
        "exports": ["G0", "MARS_G", "AU", "MU_EARTH", "MU_MARS", "MU_SUN", "hohmann_delta_v", "orbital_velocity", "escape_velocity", "vis_viva"],
    },
    "dtn-bpv7": {
        "version": _PKG_VER,
        "desc": "Delay-Tolerant Networking Bundle Protocol v7 helpers",
        "exports": ["PRIORITIES", "create_bundle", "validate_bundle", "bundle_hash"],
    },
    "tensor": {
        "version": _PKG_VER,
        "desc": "Lightweight edge AI / sensor-fusion vector & matrix ops",
        "exports": ["dot", "norm", "add", "sub", "scale", "matmul", "zeros", "argmax", "softmax", "relu", "sigmoid"],
    },
    "web": {
        "version": _PKG_VER,
        "desc": "Convention-over-configuration HTTP & route primitives",
        "exports": ["response", "json_response", "ok", "bad_request", "not_found"],
    },
    "crypto": {
        "version": _PKG_VER,
        "desc": "SHA-256 / HMAC signing and tamper-evident telemetry envelopes",
        "exports": ["sha256", "hmac_sha256", "sign_envelope", "verify_envelope"],
    },
}


def catalog_packages() -> List[Dict[str, Any]]:
    return [{"name": k, **v} for k, v in sorted(BUILTIN_REGISTRY.items())]


def get_package_info(pkg_name: str) -> Dict[str, Any]:
    if pkg_name not in BUILTIN_REGISTRY:
        available = ", ".join(sorted(BUILTIN_REGISTRY))
        raise ValueError(f"Unknown package '{pkg_name}'. Available: {available}")
    return {"name": pkg_name, **BUILTIN_REGISTRY[pkg_name]}


def init_project(project_dir: str, name: str = "mirapgl_app") -> str:
    manifest = os.path.join(project_dir, "mirapgl.toml")
    lock_path = os.path.join(project_dir, "mirapgl.lock.json")
    try:
        os.makedirs(project_dir, exist_ok=True)
        if not os.path.exists(manifest):
            with open(manifest, "w", encoding="utf-8") as f:
                f.write(
                    f'[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2026"\n\n[dependencies]\n'
                )
        if not os.path.exists(lock_path):
            with open(lock_path, "w", encoding="utf-8") as f:
                json.dump({"lockfile_version": 1, "packages": {}}, f, indent=2)
    except OSError as exc:
        raise MiraIOError(
            f"Failed to initialize package files in '{project_dir}': {exc}",
            code="PYR-ERR-0018",
            category="IO",
            file_path=project_dir,
        ) from exc
    return manifest


def add_package(project_dir: str, pkg_name: str) -> Dict[str, str]:
    if pkg_name not in BUILTIN_REGISTRY:
        available = ", ".join(sorted(BUILTIN_REGISTRY))
        raise ValueError(f"Unknown package '{pkg_name}'. Available: {available}")
    init_project(project_dir)
    info = BUILTIN_REGISTRY[pkg_name]
    integrity = hashlib.sha256(f"{pkg_name}@{info['version']}".encode("utf-8")).hexdigest()

    lock_path = os.path.join(project_dir, "mirapgl.lock.json")
    try:
        with open(lock_path, "r", encoding="utf-8") as f:
            lock = json.load(f)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
        raise MiraIOError(
            f"Failed to read package lockfile '{lock_path}': {exc}",
            code="PYR-ERR-0018",
            category="IO",
            file_path=lock_path,
        ) from exc

    if not isinstance(lock, dict):
        raise MiraIOError(
            f"Invalid package lockfile '{lock_path}': expected a JSON object",
            code="PYR-ERR-0018",
            category="IO",
            file_path=lock_path,
        )
    packages = lock.setdefault("packages", {})
    if not isinstance(packages, dict):
        raise MiraIOError(
            f"Invalid package lockfile '{lock_path}': 'packages' must be a JSON object",
            code="PYR-ERR-0018",
            category="IO",
            file_path=lock_path,
        )

    packages[pkg_name] = {
        "version": info["version"],
        "sha256": integrity,
        "description": info["desc"],
    }
    try:
        with open(lock_path, "w", encoding="utf-8") as f:
            json.dump(lock, f, indent=2)
    except OSError as exc:
        raise MiraIOError(
            f"Failed to write package lockfile '{lock_path}': {exc}",
            code="PYR-ERR-0018",
            category="IO",
            file_path=lock_path,
        ) from exc

    manifest = os.path.join(project_dir, "mirapgl.toml")
    try:
        with open(manifest, "r", encoding="utf-8") as f:
            text = f.read()
        entry = f'{pkg_name} = "{info["version"]}"'
        if entry not in text:
            with open(manifest, "a", encoding="utf-8") as f:
                f.write(entry + "\n")
    except (OSError, UnicodeDecodeError) as exc:
        raise MiraIOError(
            f"Failed to update package manifest '{manifest}': {exc}",
            code="PYR-ERR-0018",
            category="IO",
            file_path=manifest,
        ) from exc
    return packages[pkg_name]


def list_packages(project_dir: str) -> List[Dict[str, str]]:
    lock_path = os.path.join(project_dir, "mirapgl.lock.json")
    if not os.path.exists(lock_path):
        return []
    lock = _read_lock(lock_path)
    packages = _lock_packages(lock, lock_path)
    result: List[Dict[str, str]] = []
    for k, v in sorted(packages.items()):
        if not isinstance(v, dict):
            raise MiraIOError(
                f"Invalid package entry '{k}' in '{lock_path}': expected a JSON object",
                code="PYR-ERR-0018",
                category="IO",
                file_path=lock_path,
            )
        result.append({"name": k, **v})
    return result


def _read_lock(lock_path: str) -> Dict[str, Any]:
    try:
        with open(lock_path, "r", encoding="utf-8") as f:
            lock = json.load(f)
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
        raise MiraIOError(
            f"Failed to read package lockfile '{lock_path}': {exc}",
            code="PYR-ERR-0018",
            category="IO",
            file_path=lock_path,
        ) from exc
    if not isinstance(lock, dict):
        raise MiraIOError(
            f"Invalid package lockfile '{lock_path}': expected a JSON object",
            code="PYR-ERR-0018",
            category="IO",
            file_path=lock_path,
        )
    return lock


def _lock_packages(lock: Dict[str, Any], lock_path: str) -> Dict[str, Any]:
    packages = lock.get("packages", {})
    if not isinstance(packages, dict):
        raise MiraIOError(
            f"Invalid package lockfile '{lock_path}': 'packages' must be a JSON object",
            code="PYR-ERR-0018",
            category="IO",
            file_path=lock_path,
        )
    return packages


def _read_manifest_version(source_dir: str) -> str:
    """Read the library's own version from its mirapgl.toml (default 0.1.0)."""
    manifest = os.path.join(source_dir, "mirapgl.toml")
    if not os.path.exists(manifest):
        return "0.1.0"
    try:
        with open(manifest, "r", encoding="utf-8") as f:
            for line in f:
                stripped = line.strip()
                if stripped.startswith("version") and "=" in stripped:
                    value = stripped.split("=", 1)[1].strip().strip('"').strip("'")
                    if value:
                        return value
    except (OSError, UnicodeDecodeError):
        pass
    return "0.1.0"


def add_local_package(project_dir: str, name: str, source_dir: str) -> Dict[str, Any]:
    """Pin a reusable local .mj library into the SHA-256 lockfile (Stage 2d).

    Every ``*.mj`` file under ``source_dir`` is hashed individually and the
    library gets a composite integrity digest, so any later edit is detected
    by :func:`verify_lockfile`. The library directory itself stays where it is
    (lockfile pins content, not copies).
    """
    if not name or "/" in name or "\\" in name or name.startswith("."):
        raise ValueError(f"Invalid local package name: {name!r}")
    resolved = os.path.abspath(source_dir)
    if not os.path.isdir(resolved):
        raise MiraIOError(
            f"Local package source directory '{source_dir}' does not exist",
            code="PYR-ERR-0018",
            category="IO",
            file_path=source_dir,
        )
    files: Dict[str, str] = {}
    for root, _dirs, filenames in os.walk(resolved):
        for filename in sorted(filenames):
            if not filename.endswith(".mj"):
                continue
            full = os.path.join(root, filename)
            rel = os.path.relpath(full, resolved).replace(os.sep, "/")
            try:
                with open(full, "rb") as f:
                    files[rel] = hashlib.sha256(f.read()).hexdigest()
            except OSError as exc:
                raise MiraIOError(
                    f"Failed to hash '{full}': {exc}",
                    code="PYR-ERR-0018",
                    category="IO",
                    file_path=full,
                ) from exc
    if not files:
        raise ValueError(f"Local package '{name}' contains no .mj files")
    version = _read_manifest_version(resolved)
    composite = hashlib.sha256(
        "\n".join(f"{rel}:{digest}" for rel, digest in sorted(files.items())).encode("utf-8")
    ).hexdigest()

    init_project(project_dir)
    lock_path = os.path.join(project_dir, "mirapgl.lock.json")
    lock = _read_lock(lock_path)
    packages = _lock_packages(lock, lock_path)
    packages[name] = {
        "version": version,
        "sha256": composite,
        "source": os.path.relpath(resolved, os.path.abspath(project_dir)).replace(os.sep, "/"),
        "files": files,
        "kind": "local",
    }
    try:
        with open(lock_path, "w", encoding="utf-8") as f:
            json.dump(lock, f, indent=2)
    except OSError as exc:
        raise MiraIOError(
            f"Failed to write package lockfile '{lock_path}': {exc}",
            code="PYR-ERR-0018",
            category="IO",
            file_path=lock_path,
        ) from exc
    return packages[name]


def verify_lockfile(project_dir: str) -> Dict[str, Any]:
    """Verify every pinned package in mirapgl.lock.json (Stage 2d).

    Built-in entries are re-hashed from their name@version identity; local
    entries are re-hashed from their pinned .mj files on disk. Returns a
    report dict with per-package status; raises MiraIOError only for
    structural lockfile problems.
    """
    lock_path = os.path.join(project_dir, "mirapgl.lock.json")
    lock = _read_lock(lock_path)
    packages = _lock_packages(lock, lock_path)
    report: Dict[str, Any] = {"lockfile": lock_path, "packages": {}, "all_ok": True}
    for pkg_name, entry in sorted(packages.items()):
        if not isinstance(entry, dict):
            raise MiraIOError(
                f"Invalid package entry '{pkg_name}' in '{lock_path}': expected a JSON object",
                code="PYR-ERR-0018",
                category="IO",
                file_path=lock_path,
            )
        expected = str(entry.get("sha256", ""))
        if entry.get("kind") == "local":
            source_rel = str(entry.get("source", ""))
            files = entry.get("files", {})
            if not isinstance(files, dict) or not files:
                report["packages"][pkg_name] = {"ok": False, "reason": "no pinned files"}
                report["all_ok"] = False
                continue
            source_root = os.path.join(os.path.abspath(project_dir), source_rel)
            mismatched: List[str] = []
            missing: List[str] = []
            composite_parts = []
            for rel, digest in sorted(files.items()):
                full = os.path.join(source_root, rel.replace("/", os.sep))
                if not os.path.exists(full):
                    missing.append(rel)
                    continue
                try:
                    with open(full, "rb") as f:
                        actual = hashlib.sha256(f.read()).hexdigest()
                except OSError as exc:
                    raise MiraIOError(
                        f"Failed to hash '{full}': {exc}",
                        code="PYR-ERR-0018",
                        category="IO",
                        file_path=full,
                    ) from exc
                composite_parts.append(f"{rel}:{actual}")
                if actual != digest:
                    mismatched.append(rel)
            composite = hashlib.sha256("\n".join(composite_parts).encode("utf-8")).hexdigest()
            ok = not missing and not mismatched and composite == expected
            report["packages"][pkg_name] = {
                "ok": ok,
                "missing_files": missing,
                "modified_files": mismatched,
            }
            if not ok:
                report["all_ok"] = False
        else:
            version = str(entry.get("version", ""))
            identity = hashlib.sha256(f"{pkg_name}@{version}".encode("utf-8")).hexdigest()
            ok = identity == expected
            report["packages"][pkg_name] = {"ok": ok}
            if not ok:
                report["all_ok"] = False
    return report
