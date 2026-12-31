"""
MyraPGL Per-Mode Semantic Versioning Registry (Single Source of Truth: spec/versions.json)
"""

from .spec_loader import load_spec

# Single source of truth: spec/versions.json
MODE_VERSIONS = load_spec("versions.json")


def format_versions() -> str:
    lines = ["MyraPGL Component Versions (per-mode, from spec/versions.json):"]
    for mode, ver in MODE_VERSIONS.items():
        lines.append(f"  {mode:<15} v{ver}")
    return "\n".join(lines)
