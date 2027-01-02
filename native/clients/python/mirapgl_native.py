"""Thin ctypes client for the MiraPGL native C-ABI library (Stage 1).

All business logic stays in .mj; this module is pure transport plumbing.
Usage:
    from mirapgl_native import MirapglNative
    native = MirapglNative()            # locates the shared library
    result = native.eval_source('print(1 + 1)')
    # -> {"passed": True, "elapsed_ms": 0.01, "output": ["2"]}

Build the library first (repo root):
    cargo build --release --manifest-path native/mirapgl-rs/Cargo.toml
Artifact: native/mirapgl-rs/target/release/{mirapgl_native.dll,.so,.dylib}
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
from typing import Any, Dict, Optional

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))


def _candidate_paths() -> list:
    release = os.path.join(_REPO_ROOT, "native", "mirapgl-rs", "target", "release")
    names = {
        "win32": "mirapgl_native.dll",
        "darwin": "libmirapgl_native.dylib",
    }
    return [
        os.environ.get("MIRAPGL_NATIVE_LIB", ""),
        os.path.join(release, names.get(sys.platform, "libmirapgl_native.so")),
        "mirapgl_native.dll",
        "libmirapgl_native.so",
        "libmirapgl_native.dylib",
    ]


class MirapglNativeUnavailable(RuntimeError):
    """Raised when the native shared library has not been built."""


class MirapglNative:
    """ctypes binding for the mirapgl_native C-ABI surface."""

    def __init__(self, library_path: Optional[str] = None):
        path = library_path
        if not path:
            for candidate in _candidate_paths():
                if candidate and os.path.exists(os.path.abspath(candidate) if os.sep in candidate else candidate):
                    path = candidate
                    break
        if not path:
            raise MirapglNativeUnavailable(
                "native library not found; build it with: cargo build --release "
                "--manifest-path native/mirapgl-rs/Cargo.toml"
            )
        self._lib = ctypes.CDLL(path)
        self._lib.mirapgl_cabi_version.restype = ctypes.c_char_p
        self._lib.mirapgl_version.restype = ctypes.c_char_p
        # void*, not c_char_p: ctypes copies c_char_p results into bytes and
        # drops the original pointer, which must be handed back to free_string.
        self._lib.mirapgl_eval_source.restype = ctypes.c_void_p
        self._lib.mirapgl_eval_source.argtypes = [ctypes.c_char_p]
        self._lib.mirapgl_free_string.restype = None
        self._lib.mirapgl_free_string.argtypes = [ctypes.c_void_p]

    @property
    def cabi_version(self) -> str:
        return self._lib.mirapgl_cabi_version().decode("utf-8")

    @property
    def version(self) -> str:
        return self._lib.mirapgl_version().decode("utf-8")

    def eval_source(self, source: str) -> Dict[str, Any]:
        """Evaluate a .mj program in-process; returns the parsed JSON status."""
        encoded = source.encode("utf-8")
        if b"\0" in encoded:
            raise ValueError("source must not contain NUL characters")
        ptr = self._lib.mirapgl_eval_source(encoded)
        if not ptr:
            raise RuntimeError("eval failed: input was not valid UTF-8")
        try:
            payload = ctypes.string_at(ptr)
        finally:
            self._lib.mirapgl_free_string(ptr)
        return json.loads(payload.decode("utf-8"))


if __name__ == "__main__":
    native = MirapglNative()
    print(json.dumps({"cabi_version": native.cabi_version, "version": native.version}, indent=2))
    print(json.dumps(native.eval_source("print(40 + 2)"), indent=2))
