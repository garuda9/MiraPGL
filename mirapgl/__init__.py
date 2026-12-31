from .backends import RustCodegen
from .debugger import BreakpointHit, DebugReport, DebugSession, TraceEvent, trace_source
from .diagnostics import Diagnostic, format_diagnostics
from .environment import EnvironmentManager, SandboxReport, SandboxRunner, TransportBundle
from .fmt import fix_file, fix_source, format_file, format_source
from .interpreter import Interpreter
from .lexer import Lexer, LexerError
from .lsp import LSPServer, serve_stdio
from .parser import Parser, ParseError
from .pkg import add_package, catalog_packages, get_package_info, init_project, list_packages
from .runtime import (
    BoundsError,
    BudgetError,
    ContractError,
    ExecutionContext,
    MathError,
    MissionFault,
    MyraErrorValue,
    MiraIOError,
    MyraImportError,
    MiraPGLError,
    MyraTypeError,
    Quantity,
    RadiationError,
    TMRValue,
    UncertainValue,
    UnitError,
)
from .safety import Linter, SafetyIssue, SafetyReport, StaticSafetyChecker, lint_source
from .test_runner import TestCaseResult, TestSuiteReport, discover_test_files, run_test_file, run_tests
from .versions import MODE_VERSIONS, format_versions
from .vm import MiraPGLVM, VMUnsupported

__version__ = MODE_VERSIONS["mirapgl-lang"]
__all__ = [
    "RustCodegen",
    "EnvironmentManager",
    "SandboxReport",
    "SandboxRunner",
    "TransportBundle",
    "Interpreter",
    "Lexer",
    "Parser",
    "MiraPGLError",
    "UnitError",
    "ContractError",
    "BudgetError",
    "RadiationError",
    "MathError",
    "BoundsError",
    "MyraTypeError",
    "MiraIOError",
    "MyraImportError",
    "MissionFault",
    "MyraErrorValue",
    "ExecutionContext",
    "Diagnostic",
    "format_diagnostics",
    "LexerError",
    "ParseError",
    "Quantity",
    "TMRValue",
    "UncertainValue",
    "StaticSafetyChecker",
    "SafetyReport",
    "SafetyIssue",
    "Linter",
    "lint_source",
    "fix_source",
    "fix_file",
    "format_source",
    "format_file",
    "MiraPGLVM",
    "VMUnsupported",
    "init_project",
    "add_package",
    "list_packages",
    "catalog_packages",
    "get_package_info",
    "run_tests",
    "run_test_file",
    "discover_test_files",
    "TestSuiteReport",
    "TestCaseResult",
    "DebugSession",
    "DebugReport",
    "TraceEvent",
    "BreakpointHit",
    "trace_source",
    "LSPServer",
    "serve_stdio",
    "MODE_VERSIONS",
    "format_versions",
    "__version__",
]
