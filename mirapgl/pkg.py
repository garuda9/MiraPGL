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
    _PKG_VER = str(_VERSIONS.get("mirapgl-lang", "1.0.0"))
except Exception:
    _PKG_VER = "1.0.0"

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
    packages = lock.get("packages", {})
    if not isinstance(packages, dict):
        raise MiraIOError(
            f"Invalid package lockfile '{lock_path}': 'packages' must be a JSON object",
            code="PYR-ERR-0018",
            category="IO",
            file_path=lock_path,
        )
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
