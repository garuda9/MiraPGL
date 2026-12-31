"""
MiraPGL Built-in Test Runner (`mirapgl test [path] [--json]`) (v1.0.0)
Discovers .mj files, runs `test "name": ...` blocks (and 0-arg `fn test_*()`
functions) in isolated Interpreter/ExecutionContext instances, catches ContractError
and MiraPGLError cleanly without tracebacks, and outputs validated or JSON summaries.
"""

from dataclasses import asdict, dataclass, field
import json
import os
import time
from typing import Any, Dict, List, Optional

from . import ast_nodes as ast
from .interpreter import Interpreter
from .lexer import Lexer, LexerError
from .parser import ParseError, Parser
from .runtime import MiraPGLError, active_custom_units


_SKIP_DIRS = {
    ".git",
    ".mirapgl_env",
    "node_modules",
    "__pycache__",
    "build",
    "dist",
    ".venv",
    "venv",
}


@dataclass
class TestCaseResult:
    file: str
    name: str
    passed: bool
    duration_ms: float
    output: List[str] = field(default_factory=list)
    error: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TestSuiteReport:
    passed: bool
    total: int
    passed_count: int
    failed_count: int
    files: List[str] = field(default_factory=list)
    results: List[TestCaseResult] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "total": self.total,
            "passed_count": self.passed_count,
            "failed_count": self.failed_count,
            "files": list(self.files),
            "results": [r.to_dict() for r in self.results],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)


def _contains_test_block(path: str) -> bool:
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
        return ("test \"" in text) or ("test '" in text) or ("fn test_" in text)
    except (UnicodeDecodeError, OSError):
        return False


def discover_test_files(path: Optional[str] = None) -> List[str]:
    if path is not None:
        abs_p = os.path.abspath(path)
        if not os.path.exists(abs_p):
            raise FileNotFoundError(f"Test path not found: {path}")
        if os.path.isfile(abs_p):
            return [abs_p]
        found: List[str] = []
        for root, dirs, files in os.walk(abs_p, onerror=lambda _e: None):
            dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS)
            for fname in sorted(files):
                if fname.endswith(".mj"):
                    found.append(os.path.join(root, fname))
        return found

    cwd = os.getcwd()
    found = []
    for root, dirs, files in os.walk(cwd, onerror=lambda _e: None):
        rel = os.path.relpath(root, cwd)
        parts = set(rel.split(os.sep)) if rel != "." else set()
        dirs[:] = sorted(
            d for d in dirs
            if d not in _SKIP_DIRS and not (rel == "." and d in ("examples", "selfhost"))
        )
        in_tests_dir = "tests" in parts
        for fname in sorted(files):
            if not fname.endswith(".mj"):
                continue
            fpath = os.path.join(root, fname)
            if (
                in_tests_dir
                or fname.startswith("test_")
                or fname.endswith("_test.mj")
                or _contains_test_block(fpath)
            ):
                found.append(fpath)
    return found


def run_test_file(path: str, *, explicit: bool = True) -> List[TestCaseResult]:
    abs_path = os.path.abspath(path)
    base_dir = os.path.dirname(abs_path) or "."
    results: List[TestCaseResult] = []

    try:
        with open(abs_path, "r", encoding="utf-8") as f:
            source = f.read()
    except (OSError, UnicodeDecodeError) as exc:
        return [
            TestCaseResult(
                file=path,
                name=os.path.basename(path),
                passed=False,
                duration_ms=0.0,
                error={
                    "code": "PYR-ERR-0018",
                    "severity": "ERROR",
                    "category": "IO",
                    "line": 0,
                    "col": 1,
                    "message": f"Failed to read test file '{path}': {exc}",
                    "file_path": path,
                },
            )
        ]

    try:
        tokens = Lexer(source).tokenize()
        program = Parser(tokens, source=source).parse()
    except (LexerError, ParseError, MiraPGLError) as err:
        diag = err.to_diagnostic()
        diag.file_path = path
        return [
            TestCaseResult(
                file=path,
                name=os.path.basename(path),
                passed=False,
                duration_ms=0.0,
                error=diag.to_dict(),
            )
        ]

    test_stmts = [s for s in program.body if isinstance(s, ast.TestStmt)]
    test_fns = [
        s for s in program.body
        if isinstance(s, ast.FnDef) and s.name.startswith("test_") and len(s.params) == 0
    ]
    setup_stmts = [s for s in program.body if not isinstance(s, ast.TestStmt)]

    def _run_case(case_name: str, exec_fn) -> TestCaseResult:
        out: List[str] = []
        interp = Interpreter(output_fn=out.append, base_dir=base_dir)
        interp.context.set_source(source, file_path=path)
        t0 = time.perf_counter()
        try:
            with active_custom_units(interp.context.custom_units):
                exec_fn(interp)
            elapsed = round((time.perf_counter() - t0) * 1000.0, 3)
            return TestCaseResult(
                file=path,
                name=case_name,
                passed=True,
                duration_ms=elapsed,
                output=out,
            )
        except (MiraPGLError, LexerError, ParseError) as err:
            elapsed = round((time.perf_counter() - t0) * 1000.0, 3)
            interp.context.enrich_error(err)
            diag = err.to_diagnostic()
            diag.file_path = path
            return TestCaseResult(
                file=path,
                name=case_name,
                passed=False,
                duration_ms=elapsed,
                output=out,
                error=diag.to_dict(),
            )

    if test_stmts:
        for tnode in test_stmts:
            def _exec_test_block(interp: Interpreter, body=tnode.body) -> None:
                interp.exec_block(setup_stmts, interp.global_env)
                interp.exec_block(body, interp.global_env)

            results.append(_run_case(tnode.name, _exec_test_block))

    if test_fns:
        for fn_node in test_fns:
            def _exec_test_fn(interp: Interpreter, fname=fn_node.name) -> None:
                interp.exec_block(setup_stmts, interp.global_env)
                fn_obj = interp.global_env.get(fname)
                interp._call(fn_obj, [], {}, fn_node.line)

            results.append(_run_case(fn_node.name, _exec_test_fn))

    if not test_stmts and not test_fns:
        norm = abs_path.replace("\\", "/").split("/")
        is_test_named = (
            explicit
            or "tests" in norm
            or os.path.basename(abs_path).startswith("test_")
            or os.path.basename(abs_path).endswith("_test.mj")
        )
        if is_test_named:
            def _exec_whole_file(interp: Interpreter) -> None:
                interp.exec_block(program.body, interp.global_env)

            results.append(_run_case(os.path.basename(path), _exec_whole_file))

    return results


def run_tests(path: Optional[str] = None) -> TestSuiteReport:
    try:
        files = discover_test_files(path)
    except (FileNotFoundError, OSError, UnicodeDecodeError) as exc:
        err_case = TestCaseResult(
            file=path or ".",
            name="<discovery>",
            passed=False,
            duration_ms=0.0,
            error={
                "code": "PYR-ERR-0018",
                "severity": "ERROR",
                "category": "IO",
                "line": 0,
                "col": 1,
                "message": str(exc),
                "file_path": path or ".",
            },
        )
        return TestSuiteReport(
            passed=False,
            total=1,
            passed_count=0,
            failed_count=1,
            files=[],
            results=[err_case],
        )

    all_results: List[TestCaseResult] = []
    explicit = path is not None and os.path.isfile(path)
    for fpath in files:
        all_results.extend(run_test_file(fpath, explicit=explicit))

    passed_count = sum(1 for r in all_results if r.passed)
    failed_count = len(all_results) - passed_count
    return TestSuiteReport(
        passed=(failed_count == 0),
        total=len(all_results),
        passed_count=passed_count,
        failed_count=failed_count,
        files=files,
        results=all_results,
    )
