"""
MyraPGL Package-Safe Specification Loader
Resolves spec/*.json via importlib.resources (packaged installs) with a seamless
repository-root fallback for source checkouts.
"""

from importlib import resources
import json
import os
from pathlib import Path
import sys
import sysconfig
from typing import Any, Dict, List


_CACHE: Dict[str, Any] = {}


def _repo_spec_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "spec"


def _packaged_data_spec_dirs() -> List[Path]:
    dirs: List[Path] = [Path(sys.prefix) / "share" / "myrapgl" / "spec"]
    data_root = sysconfig.get_path("data")
    if data_root:
        data_dir = Path(data_root) / "share" / "myrapgl" / "spec"
        if data_dir not in dirs:
            dirs.append(data_dir)
    return dirs


def spec_path(filename: str) -> Path:
    """Resolve the filesystem path to a spec JSON file if available."""
    # 1. Check packaged data inside myrapgl/spec/<filename> if bundled
    try:
        pkg_root = resources.files("myrapgl")
        candidate = pkg_root.joinpath("spec", filename)
        if candidate.is_file():
            return Path(str(candidate))
    except Exception:
        pass

    # 2. Fallback to <repo_root>/spec/<filename>
    repo_candidate = _repo_spec_dir() / filename
    if repo_candidate.is_file():
        return repo_candidate

    # 3. Fallback to non-editable packaged data-files (share/myrapgl/spec)
    for pkg_spec_dir in _packaged_data_spec_dirs():
        pkg_data_candidate = pkg_spec_dir / filename
        if pkg_data_candidate.is_file():
            return pkg_data_candidate

    # 4. Also check current working directory spec/<filename>
    cwd_candidate = Path(os.getcwd()) / "spec" / filename
    if cwd_candidate.is_file():
        return cwd_candidate

    raise FileNotFoundError(f"MyraPGL spec file not found: spec/{filename}")


def load_spec(filename: str, *, use_cache: bool = True) -> Any:
    """Load and parse a JSON file from spec/<filename>."""
    if use_cache and filename in _CACHE:
        return _CACHE[filename]

    # Try importlib.resources first for zip-safe packaged distributions
    data = None
    try:
        pkg_root = resources.files("myrapgl")
        candidate = pkg_root.joinpath("spec", filename)
        if candidate.is_file():
            text = candidate.read_text(encoding="utf-8")
            data = json.loads(text)
    except Exception:
        data = None

    if data is None:
        # Try explicit packaged data-files fallback dirs before/via spec_path
        path = None
        repo_candidate = _repo_spec_dir() / filename
        if repo_candidate.is_file():
            path = repo_candidate
        else:
            for pkg_spec_dir in _packaged_data_spec_dirs():
                pkg_data_candidate = pkg_spec_dir / filename
                if pkg_data_candidate.is_file():
                    path = pkg_data_candidate
                    break
        if path is None:
            path = spec_path(filename)
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)

    if use_cache:
        _CACHE[filename] = data
    return data


def clear_spec_cache() -> None:
    _CACHE.clear()
