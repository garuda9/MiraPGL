"""
MyraPGL Python FFI Bridge (v1.0.0)
Allows MyraPGL programs to borrow existing Python/PyPI packages (e.g., math, statistics, numpy)
when explicitly invoked, with strict sandbox enforcement and structured error wrapping.
"""

import importlib
import os
from typing import Any

from .runtime import MyraIOError, MyraImportError, MyraPGLError, MyraTypeError


def ffi_call(module_name: str, func_name: str, *args: Any, sandbox_mode: bool = False) -> Any:
    """Call a function inside an installed Python module safely via explicit opt-in."""
    if sandbox_mode or os.environ.get("MYRAPGL_NO_FILE_IO") == "1":
        raise MyraIOError(
            f"ffi_call('{module_name}', '{func_name}') is blocked in sandbox mode",
            hint="Disable sandbox_mode or use built-in MyraPGL stdlib / 'use <pkg>' modules.",
        )
    if not isinstance(module_name, str) or not isinstance(func_name, str):
        raise MyraTypeError("ffi_call() requires string module_name and func_name")
    try:
        mod = importlib.import_module(module_name)
    except Exception as exc:
        raise MyraImportError(f"FFI failed to import module '{module_name}': {exc}") from exc

    try:
        target = getattr(mod, func_name)
    except AttributeError as exc:
        raise MyraImportError(f"FFI module '{module_name}' has no attribute '{func_name}'") from exc

    if not callable(target):
        raise MyraTypeError(f"FFI target '{module_name}.{func_name}' is not callable")

    try:
        return target(*args)
    except MyraPGLError:
        raise
    except Exception as exc:
        raise MyraPGLError(f"FFI call '{module_name}.{func_name}' failed: {exc}") from exc
