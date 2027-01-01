"""In-process, static-policy runtime shared by MiraPGL production blueprints.

Design guarantees:
  * policy.mj is loaded once from disk and SHA-256 verified against policy.sha256
  * static safety checking runs before any request is served
  * request values are passed to a static MiraPGL function as arguments
  * zero dynamic MiraPGL source generation and zero temp .mj files per request
  * interpreter and bytecode VM run in-process behind per-engine locks
"""

from __future__ import annotations

import hashlib
import os
import sys
import threading
import time
from typing import Any, Dict, Tuple

_SHARED_DIR = os.path.dirname(os.path.abspath(__file__))
BLUEPRINTS_DIR = os.path.dirname(_SHARED_DIR)
REPO_ROOT = os.path.dirname(BLUEPRINTS_DIR)
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from mirapgl.interpreter import Interpreter
from mirapgl.lexer import Lexer
from mirapgl.parser import Parser
from mirapgl.runtime import (
    BudgetError,
    BoundsError,
    ContractError,
    MathError,
    MiraPGLError,
    MyraTypeError,
    UnitError,
)
from mirapgl.safety import StaticSafetyChecker
from mirapgl.versions import MODE_VERSIONS
from mirapgl.vm import MiraPGLVM


class PolicyIntegrityError(Exception):
    """Raised when policy.mj does not match its pinned SHA-256 digest."""


class PolicyLoadError(Exception):
    """Raised when policy.mj fails static safety verification or lacks its entry function."""


def verify_policy_integrity(policy_path: str, hash_path: str) -> str:
    """Return the verified lowercase SHA-256 digest of policy.mj."""
    try:
        with open(policy_path, "rb") as f:
            actual = hashlib.sha256(f.read()).hexdigest().lower()
    except OSError as exc:
        raise PolicyIntegrityError(f"Cannot read policy file: {exc}") from exc
    try:
        with open(hash_path, "r", encoding="utf-8") as f:
            expected = f.read().strip().split()[0].lower()
    except (OSError, IndexError) as exc:
        raise PolicyIntegrityError(f"Cannot read policy hash file: {exc}") from exc
    if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        raise PolicyIntegrityError("Policy hash file does not contain a valid SHA-256 digest")
    if actual != expected:
        raise PolicyIntegrityError(f"Policy integrity mismatch: expected {expected}, got {actual}")
    return actual


def format_safety_report(report: Any) -> str:
    status = "PASS" if report.passed else "FAIL"
    return (
        f"[SAFETY] {status} | bindings={report.bindings_analyzed} | loops={report.loops_mode} "
        f"| ram_avail={report.ram_available_mb}MB | ram_req={report.ram_required_mb}MB "
        f"| zero_gc_compatible={report.zero_gc_compatible}"
    )


def classify_policy_error(exc: BaseException) -> Dict[str, Any]:
    """Translate a MiraPGL runtime error into a structured API error payload."""
    mapping = (
        (ContractError, "CONTRACT_VIOLATION", 422),
        (BudgetError, "BUDGET_EXCEEDED", 422),
        (UnitError, "UNIT_MISMATCH", 422),
        (BoundsError, "BOUNDS_ERROR", 422),
        (MathError, "MATH_ERROR", 422),
        (MyraTypeError, "TYPE_ERROR", 422),
        (MiraPGLError, "POLICY_ERROR", 422),
    )
    for cls, code, status in mapping:
        if isinstance(exc, cls):
            return {
                "status": status,
                "error_code": code,
                "engine_code": getattr(exc, "code", None),
                "category": getattr(exc, "category", cls.__name__),
                "line": getattr(exc, "line", None),
                "message": getattr(exc, "message", str(exc)),
            }
    return {
        "status": 500,
        "error_code": "INTERNAL_ERROR",
        "engine_code": None,
        "category": "INTERNAL",
        "line": None,
        "message": "Internal policy service error",
    }


class PolicyRuntime:
    """Resident, integrity-checked MiraPGL policy evaluator."""

    def __init__(self, policy_path: str, hash_path: str, entry: str = "evaluate"):
        self.policy_path = os.path.abspath(policy_path)
        self.hash_path = os.path.abspath(hash_path)
        self.entry = entry
        self.sha256 = verify_policy_integrity(self.policy_path, self.hash_path)

        with open(self.policy_path, "r", encoding="utf-8") as f:
            self.source = f.read()

        report = StaticSafetyChecker(file_path=self.policy_path).check_source(self.source)
        self.safety_text = format_safety_report(report)
        if not report.passed:
            issues = "; ".join(issue.format() for issue in report.issues if issue.severity == "ERROR")
            raise PolicyLoadError(f"Static safety check failed: {issues}")

        self._interp_lock = threading.Lock()
        self._vm_lock = threading.Lock()

        # Reference interpreter: parse once, define the policy entry once, then call it.
        self._interp = Interpreter(output_fn=lambda _s: None)
        program = Parser(Lexer(self.source).tokenize(), source=self.source).parse()
        self._interp.exec_block(program.body, self._interp.global_env)
        self._interp_fn = self._interp.global_env.get(entry)
        if self._interp_fn is None:
            raise PolicyLoadError(f"Policy does not define entry function '{entry}'")

        # Bytecode VM: compile and load the module once, then call its exported function.
        self._vm = MiraPGLVM(output_fn=lambda _s: None)
        exports = self._vm._run_module_source(self.source, self.policy_path)
        self._vm_fn = exports.get(entry)
        if self._vm_fn is None:
            raise PolicyLoadError(f"Policy does not export entry function '{entry}'")

        self.mirapgl_version = MODE_VERSIONS.get("mirapgl-lang", "unknown")

    def verify_integrity_now(self) -> str:
        """Re-hash policy.mj on disk and compare with the pinned digest."""
        actual = verify_policy_integrity(self.policy_path, self.hash_path)
        if actual != self.sha256:
            raise PolicyIntegrityError("Policy digest changed after service startup")
        return actual

    def evaluate(self, request: Dict[str, Any], engine: str = "vm") -> Tuple[Any, float]:
        """Evaluate the static policy entry function with request as its single argument."""
        engine_name = {"run": "interpreter", "interpreter": "interpreter", "vm": "vm"}.get(engine)
        if engine_name is None:
            raise ValueError(f"Unsupported engine: {engine!r}")

        t0 = time.perf_counter()
        if engine_name == "vm":
            with self._vm_lock:
                result = self._vm._exec_fn_sync(self._vm_fn, [request], {}, 0)
        else:
            with self._interp_lock:
                result = self._interp._call(self._interp_fn, [request], {}, 0)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return result, elapsed_ms
