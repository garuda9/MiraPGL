"""
MiraPGL Static Memory-Safety, Dimensional Unit Checker & Linter (v1.0.0)
Runs BEFORE execution to catch:
  1. Static dimensional unit mismatches (5D: L, T, M, K, I — e.g., 120 km + 45 s, V * A -> W)
  2. Ownership / use-after-move violations (linear memory safety, branch-aware, no GC needed)
  3. Constant reassignment, redeclaration, & constant container mutation errors
  4. Undefined variable references & unknown builtins
  5. Function call arity & parameter/return unit/type compatibility (inter-procedural)
  6. Static division/modulo by zero, out-of-bounds list indices, non-iterable loops, negative budgets
  7. Optional flight-mode nested-loop ban (allow_nested_loops=False -> PYR-ERR-0006)
  8. Parallel processing ban by default (--allow-parallel-processing to enable)
  9. System RAM pre-flight check (--skip-ram-check to disable)
 10. Linter warnings (unused_var, float_equality, unreachable_code, spend_outside_budget)
"""

from dataclasses import dataclass, field
import json
import os
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

from . import ast_nodes as ast
from .diagnostics import Diagnostic, ERROR_CODE_MAP, extract_source_line
from .lexer import Lexer, LexerError
from .parser import ParseError, Parser
from .runtime import (
    DIM_NONE,
    Dim,
    MiraPGLError,
    UNIT_DEFS,
    canonical_unit,
    dim_add,
    dim_scale,
    dim_sub,
    format_dim,
)
from .stdlib import BUILTIN_NAMES as STDLIB_BUILTIN_NAMES, BUILTIN_SIGNATURES


def get_available_ram_mb() -> Optional[float]:
    """Read real free/available system RAM in MB (zero external dependencies)."""
    try:
        if os.path.exists("/proc/meminfo"):
            with open("/proc/meminfo", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemAvailable:"):
                        return round(int(line.split()[1]) / 1024.0, 1)
        if sys.platform == "win32":
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return round(stat.ullAvailPhys / (1024.0 * 1024.0), 1)
    except Exception:
        return None
    return None


def estimate_required_ram_mb(source: str, bindings: int, tmr_count: int) -> float:
    base_mb = 24.0
    src_mb = (len(source.encode("utf-8")) * 16) / (1024.0 * 1024.0)
    data_mb = (bindings * 0.05) + (tmr_count * 0.15)
    return round(base_mb + src_mb + data_mb, 2)


ERROR_CODES = dict(ERROR_CODE_MAP)

_ENERGY_DIM: Dim = UNIT_DEFS["J"][1]   # (2, -2, 1, 0, 0)
_TIME_DIM: Dim = UNIT_DEFS["s"][1]     # (0, 1, 0, 0, 0)

_PRIMITIVE_TYPES = {
    "int",
    "float",
    "num",
    "number",
    "str",
    "string",
    "bool",
    "list",
    "dict",
    "none",
    "any",
    "tmr",
    "uncertain",
}

_BUILTIN_PACKAGE_EXPORTS: Dict[str, Set[str]] = {
    "astro": {
        "G0", "MARS_G", "AU", "MU_EARTH", "MU_MARS", "MU_SUN",
        "hohmann_delta_v", "orbital_velocity", "escape_velocity", "vis_viva",
    },
    "dtn-bpv7": {"PRIORITIES", "create_bundle", "validate_bundle", "bundle_hash"},
    "tensor": {"dot", "norm", "add", "sub", "scale", "matmul", "zeros", "argmax", "softmax", "relu", "sigmoid"},
    "web": {"response", "json_response", "ok", "bad_request", "not_found"},
    "crypto": {"sha256", "hmac_sha256", "sign_envelope", "verify_envelope"},
}

_SANDBOX_HAZARDS = {
    "read_file",
    "write_file",
    "append_file",
    "file_exists",
    "write_bytes",
    "ffi_call",
}


def _parse_unit_atom(atom: str) -> Optional[Dim]:
    atom = atom.strip()
    if not atom:
        return None
    cu = canonical_unit(atom)
    if cu in UNIT_DEFS:
        return UNIT_DEFS[cu][1]
    # Support trailing integer power e.g. s2, m3
    i = len(atom)
    while i > 0 and atom[i - 1].isdigit():
        i -= 1
    if 0 < i < len(atom):
        base = canonical_unit(atom[:i])
        if base in UNIT_DEFS:
            exp = int(atom[i:])
            return dim_scale(UNIT_DEFS[base][1], exp)
    return None


def _parse_type_hint(hint: Optional[str]) -> Tuple[Optional[Dim], Optional[str]]:
    """Parse a `: Type` / `-> Type` annotation into (Dim_if_unit, primitive_or_struct_type)."""
    if not hint:
        return None, None
    h = hint.strip()
    low = h.lower()
    if low in _PRIMITIVE_TYPES:
        norm = {"number": "num", "string": "str"}.get(low, low)
        return None, norm

    # Direct unit or compound unit expression with '*' and '/'
    cu = canonical_unit(h)
    if cu in UNIT_DEFS:
        return UNIT_DEFS[cu][1], "quantity"

    if "/" in h or "*" in h:
        # Evaluate left-to-right terms split by '/' and '*'
        tokens: List[Tuple[str, str]] = []
        cur = []
        op = "*"
        for ch in h:
            if ch in ("*", "/"):
                part = "".join(cur).strip()
                if not part:
                    return None, h
                tokens.append((op, part))
                op = ch
                cur = []
            else:
                cur.append(ch)
        last_part = "".join(cur).strip()
        if not last_part:
            return None, h
        tokens.append((op, last_part))

        acc = DIM_NONE
        for tok_op, atom in tokens:
            adim = _parse_unit_atom(atom)
            if adim is None:
                return None, h
            acc = dim_add(acc, adim) if tok_op == "*" else dim_sub(acc, adim)
        return acc, "quantity"

    adim = _parse_unit_atom(h)
    if adim is not None:
        return adim, "quantity"
    return None, h


# Builtins added in 1.2.1. Existing programs already use these words as ordinary
# variable names (`let count = 0`), so shadowing them is not worth a warning.
_SHADOW_EXEMPT = frozenset({
    "get", "merge", "map_copy", "del_key", "index_of", "insert", "remove_at",
    "first", "last", "flatten", "chunk", "count", "find", "count_sub", "repeat",
    "pad_left", "pad_right", "char_at", "split_lines", "ok", "err",
})


def _builtin_arity_bounds(name: str) -> Optional[Tuple[int, Optional[int]]]:
    sig = BUILTIN_SIGNATURES.get(name)
    if not sig or sig.get("kind") == "const":
        return None
    params = sig.get("params", [])
    min_args = 0
    max_args: Optional[int] = 0
    for p in params:
        if p.startswith("*"):
            max_args = None
        elif p.endswith("?"):
            if max_args is not None:
                max_args += 1
        else:
            min_args += 1
            if max_args is not None:
                max_args += 1
    return min_args, max_args


def _is_zero_literal(node: ast.Node) -> bool:
    if isinstance(node, ast.NumberLit):
        return node.value == 0
    if isinstance(node, ast.UnaryOp) and node.op == "-" and isinstance(node.operand, ast.NumberLit):
        return node.operand.value == 0
    return False


def _is_negative_literal(node: ast.Node) -> bool:
    if isinstance(node, ast.NumberLit):
        return node.value < 0
    if isinstance(node, ast.UnaryOp) and node.op == "-" and isinstance(node.operand, ast.NumberLit):
        return node.operand.value > 0
    return False


def _root_ident_name(node: ast.Node) -> Optional[str]:
    cur = node
    while isinstance(cur, (ast.IndexExpr, ast.MemberExpr)):
        cur = cur.target
    return cur.name if isinstance(cur, ast.Ident) else None


@dataclass
class SafetyIssue:
    severity: str  # ERROR | WARN
    category: str  # UNIT | OWNERSHIP | CONST | SCOPE | ARITY | NESTED_LOOP | PARALLEL_LOOP | RAM | ...
    line: int
    message: str
    col: int = 1
    end_col: int = 0
    hint: str = ""
    source_line: str = ""
    file_path: str = "<input>"
    code_override: Optional[str] = None

    @property
    def code(self) -> str:
        if self.code_override:
            return self.code_override
        return ERROR_CODES.get(self.category, "PYR-ERR-0000")

    def to_diagnostic(self) -> Diagnostic:
        return Diagnostic(
            code=self.code,
            severity=self.severity,
            category=self.category,
            line=self.line,
            col=self.col,
            end_col=self.end_col,
            message=self.message,
            hint=self.hint,
            source_line=self.source_line,
            file_path=self.file_path,
        )

    def to_dict(self) -> Dict[str, Any]:
        return self.to_diagnostic().to_dict()

    def format(self) -> str:
        return self.to_diagnostic().format()

    def __str__(self) -> str:
        return f"[{self.code}|{self.severity}:{self.category}] Line {self.line}: {self.message}"


@dataclass
class SafetyReport:
    passed: bool
    issues: List[SafetyIssue] = field(default_factory=list)
    bindings_analyzed: int = 0
    zero_gc_compatible: bool = True
    loops_mode: str = "sequential"
    ram_available_mb: Optional[float] = None
    ram_required_mb: float = 24.0
    ram_ok: bool = True
    symbols: Dict[str, str] = field(default_factory=dict)  # user identifier -> unique PYR-SYM-xxxx ID

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "issues": [i.to_dict() for i in self.issues],
            "bindings_analyzed": self.bindings_analyzed,
            "zero_gc_compatible": self.zero_gc_compatible,
            "loops_mode": self.loops_mode,
            "ram_available_mb": self.ram_available_mb,
            "ram_required_mb": self.ram_required_mb,
            "ram_ok": self.ram_ok,
            "symbols": dict(self.symbols),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)


@dataclass
class _FnSignature:
    name: str
    params: List[str]
    param_dims: Dict[str, Optional[Dim]]
    param_types: Dict[str, Optional[str]]
    inferred_param_dims: Dict[str, Dim]
    return_dim: Optional[Dim]
    return_type: Optional[str]


class StaticSafetyChecker:
    def __init__(
        self,
        allow_parallel_loops: bool = False,
        check_ram: bool = True,
        allow_nested_loops: bool = True,
        sandbox_mode: bool = False,
        file_path: str = "<input>",
    ):
        self.allow_parallel_loops = allow_parallel_loops
        self.check_ram = check_ram
        self.allow_nested_loops = allow_nested_loops
        self.sandbox_mode = sandbox_mode
        self.file_path = file_path
        self._source = ""
        self.loop_depth = 0
        self.fn_depth = 0
        self.tmr_count = 0
        self.issues: List[SafetyIssue] = []
        self.dims: Dict[str, Optional[Dim]] = {}
        self.types: Dict[str, Optional[str]] = {}
        self.list_lengths: Dict[str, int] = {}
        self.zero_vars: Set[str] = set()
        self.consts: Set[str] = set()
        self.const_containers: Set[str] = set()
        self.moved: Dict[str, int] = {}
        self.fn_arities: Dict[str, int] = {}
        self.fn_sigs: Dict[str, _FnSignature] = {}
        self.structs: Dict[str, ast.StructDef] = {}
        self.symbols: Dict[str, str] = {}
        self._next_sym_id = 1
        self._current_fn_param_set: Set[str] = set()
        self._current_fn_param_constraints: Dict[str, Dim] = {}
        self._current_fn_return_dims: List[Optional[Dim]] = []
        self._current_fn_return_types: List[Optional[str]] = []
        self._current_fn_return_hint_dim: Optional[Dim] = None
        self._current_fn_return_hint_type: Optional[str] = None
        self._in_try_catch_depth: int = 0

        # Single source of truth derived directly from mirapgl/stdlib.py
        self.known: Set[str] = set(STDLIB_BUILTIN_NAMES) | {
            "print", "show", "len", "range", "str", "int", "float",
            "abs", "round", "append", "move", "tmr", "inject_fault", "read",
            "uncertain", "link_delay", "advance_clock", "clock", "spend",
            "pending_bundles", "dropped_bundles",
        }
        self._builtins: Set[str] = set(self.known)
        self._user_defined: Set[str] = set()

    def check_source(self, source: str) -> SafetyReport:
        self._source = source
        self.issues = []
        try:
            tokens = Lexer(source).tokenize()
            program = Parser(tokens, source=source).parse()
        except (LexerError, ParseError, MiraPGLError) as err:
            self.issues.append(
                SafetyIssue(
                    severity="ERROR",
                    category=err.category or "SYNTAX",
                    line=err.line or 1,
                    message=err.message or str(err),
                    col=err.col or 1,
                    end_col=err.end_col or 0,
                    hint=err.hint or "",
                    source_line=err.source_line or extract_source_line(source, err.line or 1),
                    file_path=self.file_path,
                    code_override=err.code,
                )
            )
            return SafetyReport(
                passed=False,
                issues=list(self.issues),
                bindings_analyzed=0,
                zero_gc_compatible=False,
                loops_mode="parallel_processing" if self.allow_parallel_loops else "sequential_processing",
                ram_available_mb=get_available_ram_mb(),
                ram_required_mb=24.0,
                ram_ok=True,
                symbols=dict(self.symbols),
            )

        self._check_block(program.body)

        req_mb = estimate_required_ram_mb(source, len(self.dims), self.tmr_count)
        avail_mb = get_available_ram_mb()
        ram_ok = True
        if self.check_ram and avail_mb is not None and avail_mb < req_mb:
            ram_ok = False
            self._error("RAM", 0, f"Insufficient RAM: available {avail_mb} MB < required {req_mb} MB")

        errors = [i for i in self.issues if i.severity == "ERROR"]
        return SafetyReport(
            passed=len(errors) == 0,
            issues=list(self.issues),
            bindings_analyzed=len(self.dims),
            zero_gc_compatible=len(errors) == 0,
            loops_mode="parallel_processing" if self.allow_parallel_loops else "sequential_processing",
            ram_available_mb=avail_mb,
            ram_required_mb=req_mb,
            ram_ok=ram_ok,
            symbols=dict(self.symbols),
        )

    def lint_source(self, source: str) -> SafetyReport:
        return Linter(file_path=self.file_path).lint_source(source)

    def _register_symbol(self, name: str):
        if name not in self.symbols:
            self.symbols[name] = f"PYR-SYM-{self._next_sym_id:04d}"
            self._next_sym_id += 1

    def _error(self, category: str, line: int, msg: str, col: int = 1, end_col: int = 0, hint: str = ""):
        self.issues.append(
            SafetyIssue(
                severity="ERROR",
                category=category,
                line=line,
                message=msg,
                col=col,
                end_col=end_col,
                hint=hint,
                source_line=extract_source_line(self._source, line),
                file_path=self.file_path,
            )
        )

    def _warn(self, category: str, line: int, msg: str, col: int = 1, end_col: int = 0, hint: str = ""):
        self.issues.append(
            SafetyIssue(
                severity="WARN",
                category=category,
                line=line,
                message=msg,
                col=col,
                end_col=end_col,
                hint=hint,
                source_line=extract_source_line(self._source, line),
                file_path=self.file_path,
            )
        )

    def _merge_moved(self, states: List[Dict[str, int]]) -> Dict[str, int]:
        merged: Dict[str, int] = {}
        for state in states:
            for var, line in state.items():
                merged.setdefault(var, line)
        return merged

    def _merge_dims(self, states: List[Dict[str, Optional[Dim]]]) -> Dict[str, Optional[Dim]]:
        if not states:
            return dict(self.dims)
        all_keys = set().union(*(s.keys() for s in states))
        merged: Dict[str, Optional[Dim]] = {}
        for k in all_keys:
            vals = [s.get(k) for s in states if k in s]
            if len(vals) == len(states) and all(v == vals[0] for v in vals):
                merged[k] = vals[0]
            else:
                merged[k] = None
        return merged

    def _merge_zeros(self, states: List[Set[str]]) -> Set[str]:
        if not states:
            return set()
        # Variable is guaranteed zero only if zero on ALL paths
        common = set(states[0])
        for s in states[1:]:
            common &= s
        return common

    def _merge_types(self, states: List[Dict[str, Optional[str]]]) -> Dict[str, Optional[str]]:
        if not states:
            return dict(self.types)
        all_keys = set().union(*(s.keys() for s in states))
        merged: Dict[str, Optional[str]] = {}
        for k in all_keys:
            vals = [s.get(k) for s in states if k in s]
            if len(vals) == len(states) and all(v == vals[0] for v in vals):
                merged[k] = vals[0]
            else:
                merged[k] = None
        return merged

    def _merge_list_lengths(self, states: List[Dict[str, int]]) -> Dict[str, int]:
        if not states:
            return dict(self.list_lengths)
        common_keys = set(states[0].keys())
        for s in states[1:]:
            common_keys &= set(s.keys())
        merged: Dict[str, int] = {}
        for k in common_keys:
            v0 = states[0][k]
            if all(s[k] == v0 for s in states[1:]):
                merged[k] = v0
        return merged

    def _dims_compatible(self, expected_dim: Optional[Dim], expected_type: Optional[str], got_dim: Optional[Dim], got_type: Optional[str]) -> bool:
        if expected_dim is not None:
            if got_dim is not None:
                return expected_dim == got_dim
            if got_type in ("int", "float", "num", "str", "bool", "list", "dict", "none"):
                return False
            return True
        if expected_type and expected_type != "any":
            if got_type is None:
                return True
            if expected_type == "num":
                return got_type in ("int", "float", "num")
            if expected_type == "float":
                return got_type in ("float", "int", "num")
            return expected_type == got_type
        return True

    def _check_block(self, stmts: List[ast.Node]):
        for s in stmts:
            self._check_stmt(s)

    def _check_stmt(self, node: ast.Node):
        if isinstance(node, ast.LetStmt):
            dim, typ = self._check_expr_typed(node.value)
            if node.name in self.consts:
                self._error("CONST", node.line, f"Cannot redeclare constant '{node.name}'", col=node.col)
            if node.type_hint:
                h_dim, h_type = _parse_type_hint(node.type_hint)
                if not self._dims_compatible(h_dim, h_type, dim, typ):
                    if h_dim is not None:
                        self._error(
                            "UNIT",
                            node.line,
                            f"Type annotation mismatch for '{node.name}': expected [{format_dim(h_dim) or 'scalar'}], got [{format_dim(dim) if dim is not None else (typ or 'unknown')}]",
                            col=node.col,
                        )
                    else:
                        self._error(
                            "TYPE",
                            node.line,
                            f"Type annotation mismatch for '{node.name}': expected '{h_type}', got '{typ}'",
                            col=node.col,
                        )
                if h_dim is not None:
                    dim = h_dim
                    typ = "quantity"
                elif h_type is not None:
                    typ = h_type
            self._register_symbol(node.name)
            self.dims[node.name] = dim
            self.types[node.name] = typ
            if _is_zero_literal(node.value):
                self.zero_vars.add(node.name)
            else:
                self.zero_vars.discard(node.name)
            if isinstance(node.value, ast.ListLit):
                self.list_lengths[node.name] = len(node.value.elements)
            else:
                self.list_lengths.pop(node.name, None)
            self.known.add(node.name)
            self._user_defined.add(node.name)
            self.moved.pop(node.name, None)
            if node.is_const:
                self.consts.add(node.name)
                if isinstance(node.value, (ast.ListLit, ast.DictLit)) or typ in ("list", "dict") or (typ and typ.startswith("struct:")):
                    self.const_containers.add(node.name)
            return

        if isinstance(node, ast.AssignStmt):
            if isinstance(node.target, ast.Ident):
                name = node.target.name
                if name in self.consts:
                    self._error("CONST", node.line, f"Cannot update constant '{name}'", col=node.col)
                elif name in self._builtins and name not in self._user_defined:
                    self._error(
                        "CONST",
                        node.line,
                        f"Cannot reassign builtin constant '{name}' (declare with 'let {name} = ...' to shadow)",
                        col=node.col,
                        hint=f"Use `let {name} = ...` to shadow the builtin.",
                    )
                elif name not in self.known:
                    self._error(
                        "SCOPE",
                        node.line,
                        f"Cannot update undeclared variable '{name}' (declare with 'let {name} = ...')",
                        col=node.col,
                        hint=f"Add `let {name} = ...` before assigning to it.",
                    )
                dim, typ = self._check_expr_typed(node.value)
                self.dims[name] = dim
                self.types[name] = typ
                if _is_zero_literal(node.value):
                    self.zero_vars.add(name)
                else:
                    self.zero_vars.discard(name)
                if isinstance(node.value, ast.ListLit):
                    self.list_lengths[name] = len(node.value.elements)
                else:
                    self.list_lengths.pop(name, None)
                self.moved.pop(name, None)
            elif isinstance(node.target, (ast.IndexExpr, ast.MemberExpr)):
                root_name = _root_ident_name(node.target)
                if root_name and (root_name in self.consts or root_name in self.const_containers):
                    self._error(
                        "CONST",
                        node.line,
                        f"Cannot mutate constant '{root_name}'",
                        col=node.col,
                    )
                self._check_expr(node.target)
                self._check_expr(node.value)
            else:
                self._check_expr(node.target)
                self._check_expr(node.value)
            return

        if isinstance(node, ast.CompoundAssignStmt):
            op = node.op[:-1]
            if isinstance(node.target, ast.Ident):
                name = node.target.name
                if name in self.consts:
                    self._error("CONST", node.line, f"Cannot update constant '{name}'", col=node.col)
                elif name in self._builtins and name not in self._user_defined:
                    self._error(
                        "CONST",
                        node.line,
                        f"Cannot reassign builtin constant '{name}' (declare with 'let {name} = ...' to shadow)",
                        col=node.col,
                        hint=f"Use `let {name} = ...` to shadow the builtin.",
                    )
                elif name not in self.known:
                    self._error("SCOPE", node.line, f"Cannot update undeclared variable '{name}'", col=node.col)
                elif name in self.moved:
                    self._error("OWNERSHIP", node.line, f"Use after move: '{name}' was moved on line {self.moved[name]}", col=node.col)
                ld = self.dims.get(name)
                lt = self.types.get(name)
                if (
                    self._in_try_catch_depth == 0
                    and op == "/"
                    and (_is_zero_literal(node.value) or (isinstance(node.value, ast.Ident) and node.value.name in self.zero_vars))
                ):
                    self._error("UNIT", node.line, "Static division by zero ('/= 0') is blocked", col=node.col)
                rd, rt = self._check_expr_typed(node.value)
                new_d, new_t = self._combine_binary_types(op, ld, lt, rd, rt, node.line, node.col)
                self.dims[name] = new_d
                self.types[name] = new_t
                self.list_lengths.pop(name, None)
                if not _is_zero_literal(node.value):
                    self.zero_vars.discard(name)
            else:
                if isinstance(node.target, (ast.IndexExpr, ast.MemberExpr)):
                    root_name = _root_ident_name(node.target)
                    if root_name and (root_name in self.consts or root_name in self.const_containers):
                        self._error("CONST", node.line, f"Cannot mutate constant '{root_name}'", col=node.col)
                self._check_expr(node.target)
                if self._in_try_catch_depth == 0 and op == "/" and _is_zero_literal(node.value):
                    self._error("UNIT", node.line, "Static division by zero ('/= 0') is blocked", col=node.col)
                self._check_expr(node.value)
            return

        if isinstance(node, ast.ExprStmt):
            self._check_expr(node.expr)
            return

        if isinstance(node, ast.ReturnStmt):
            if self.fn_depth == 0:
                self._error("SYNTAX", node.line, "'return' used outside function", col=node.col)
            if node.value is not None:
                rdim, rtype = self._check_expr_typed(node.value)
            else:
                rdim, rtype = None, "none"
            if self.fn_depth > 0:
                self._current_fn_return_dims.append(rdim)
                self._current_fn_return_types.append(rtype)
                if self._current_fn_return_hint_dim is not None or self._current_fn_return_hint_type is not None:
                    if not self._dims_compatible(self._current_fn_return_hint_dim, self._current_fn_return_hint_type, rdim, rtype):
                        if self._current_fn_return_hint_dim is not None:
                            self._error(
                                "UNIT",
                                node.line,
                                f"Return unit mismatch: expected [{format_dim(self._current_fn_return_hint_dim) or 'scalar'}], got [{format_dim(rdim) if rdim is not None else (rtype or 'unknown')}]",
                                col=node.col,
                            )
                        else:
                            self._error(
                                "TYPE",
                                node.line,
                                f"Return type mismatch: expected '{self._current_fn_return_hint_type}', got '{rtype}'",
                                col=node.col,
                            )
            return

        if isinstance(node, ast.BreakStmt):
            if self.loop_depth == 0:
                self._error("SYNTAX", node.line, "'break' used outside loop", col=node.col)
            return

        if isinstance(node, ast.ContinueStmt):
            if self.loop_depth == 0:
                self._error("SYNTAX", node.line, "'continue' used outside loop", col=node.col)
            return

        if isinstance(node, ast.FailStmt):
            if node.message is not None:
                self._check_expr(node.message)
            return

        if isinstance(node, ast.IfStmt):
            base_moved = dict(self.moved)
            base_dims = dict(self.dims)
            base_types = dict(self.types)
            base_lengths = dict(self.list_lengths)
            base_zeros = set(self.zero_vars)
            cond_moved = dict(base_moved)
            branch_moved: List[Dict[str, int]] = []
            branch_dims: List[Dict[str, Optional[Dim]]] = []
            branch_types: List[Dict[str, Optional[str]]] = []
            branch_lengths: List[Dict[str, int]] = []
            branch_zeros: List[Set[str]] = []
            for cond, body in node.branches:
                self.moved = dict(cond_moved)
                self.dims = dict(base_dims)
                self.types = dict(base_types)
                self.list_lengths = dict(base_lengths)
                self.zero_vars = set(base_zeros)
                self._check_expr(cond)
                cond_moved = dict(self.moved)
                self.moved = dict(cond_moved)
                self._check_block(body)
                branch_moved.append(dict(self.moved))
                branch_dims.append(dict(self.dims))
                branch_types.append(dict(self.types))
                branch_lengths.append(dict(self.list_lengths))
                branch_zeros.append(set(self.zero_vars))
            if node.else_body:
                self.moved = dict(cond_moved)
                self.dims = dict(base_dims)
                self.types = dict(base_types)
                self.list_lengths = dict(base_lengths)
                self.zero_vars = set(base_zeros)
                self._check_block(node.else_body)
                branch_moved.append(dict(self.moved))
                branch_dims.append(dict(self.dims))
                branch_types.append(dict(self.types))
                branch_lengths.append(dict(self.list_lengths))
                branch_zeros.append(set(self.zero_vars))
            else:
                branch_moved.append(dict(cond_moved))
                branch_dims.append(dict(base_dims))
                branch_types.append(dict(base_types))
                branch_lengths.append(dict(base_lengths))
                branch_zeros.append(set(base_zeros))
            self.moved = self._merge_moved(branch_moved)
            self.dims = self._merge_dims(branch_dims)
            self.types = self._merge_types(branch_types)
            self.list_lengths = self._merge_list_lengths(branch_lengths)
            self.zero_vars = self._merge_zeros(branch_zeros)
            return

        if isinstance(node, ast.MatchStmt):
            self._check_expr(node.subject)
            base_moved = dict(self.moved)
            base_dims = dict(self.dims)
            base_types = dict(self.types)
            base_lengths = dict(self.list_lengths)
            base_zeros = set(self.zero_vars)
            branch_moved: List[Dict[str, int]] = []
            branch_dims: List[Dict[str, Optional[Dim]]] = []
            branch_types: List[Dict[str, Optional[str]]] = []
            branch_lengths: List[Dict[str, int]] = []
            branch_zeros: List[Set[str]] = []
            has_wildcard = False
            for pattern, body in node.cases:
                self.moved = dict(base_moved)
                self.dims = dict(base_dims)
                self.types = dict(base_types)
                self.list_lengths = dict(base_lengths)
                self.zero_vars = set(base_zeros)
                if pattern is None:
                    has_wildcard = True
                else:
                    self._check_expr(pattern)
                self._check_block(body)
                branch_moved.append(dict(self.moved))
                branch_dims.append(dict(self.dims))
                branch_types.append(dict(self.types))
                branch_lengths.append(dict(self.list_lengths))
                branch_zeros.append(set(self.zero_vars))
            if not has_wildcard:
                branch_moved.append(dict(base_moved))
                branch_dims.append(dict(base_dims))
                branch_types.append(dict(base_types))
                branch_lengths.append(dict(base_lengths))
                branch_zeros.append(set(base_zeros))
            self.moved = self._merge_moved(branch_moved)
            self.dims = self._merge_dims(branch_dims)
            self.types = self._merge_types(branch_types)
            self.list_lengths = self._merge_list_lengths(branch_lengths)
            self.zero_vars = self._merge_zeros(branch_zeros)
            return

        if isinstance(node, ast.TryStmt):
            base_moved = dict(self.moved)
            if node.catch_body is not None:
                self._in_try_catch_depth += 1
                try:
                    self._check_block(node.try_body)
                finally:
                    self._in_try_catch_depth -= 1
            else:
                self._check_block(node.try_body)
            try_moved = dict(self.moved)
            if node.catch_body is not None:
                self.moved = dict(base_moved)
                saved_known = set(self.known)
                saved_user_defined = set(self._user_defined)
                if node.catch_var:
                    self.known.add(node.catch_var)
                    self._user_defined.add(node.catch_var)
                    self.types[node.catch_var] = "error"
                    self.dims[node.catch_var] = None
                    self.moved.pop(node.catch_var, None)
                self._check_block(node.catch_body)
                self.moved = self._merge_moved([try_moved, self.moved])
                self._user_defined = saved_user_defined
                if node.catch_var and node.catch_var not in saved_known:
                    self.known.add(node.catch_var)
            if node.finally_body is not None:
                self._check_block(node.finally_body)
            return

        if isinstance(node, ast.WhileStmt):
            if not self.allow_nested_loops and self.loop_depth >= 1:
                self._error(
                    "NESTED_LOOP",
                    node.line,
                    "Loop inside loop is forbidden when --no-nested-loops / flight-mode is active",
                    col=node.col,
                )
            self._check_expr(node.condition)
            # Inside loops, variables assigned inside might change away from 0
            self.zero_vars.clear()
            pre_lengths = dict(self.list_lengths)
            self.loop_depth += 1
            self._check_block(node.body)
            self.loop_depth -= 1
            self.list_lengths = {k: v for k, v in pre_lengths.items() if self.list_lengths.get(k) == v}
            return

        if isinstance(node, ast.ForStmt):
            if not self.allow_nested_loops and self.loop_depth >= 1:
                self._error(
                    "NESTED_LOOP",
                    node.line,
                    "Loop inside loop is forbidden when --no-nested-loops / flight-mode is active",
                    col=node.col,
                )
            _idim, itype = self._check_expr_typed(node.iterable)
            if itype in ("int", "float", "num", "bool", "none", "uncertain", "quantity"):
                self._error(
                    "TYPE",
                    node.line,
                    f"Cannot iterate over non-iterable type '{itype}'",
                    col=node.col,
                    hint="Use a list, dict, string, or range(...) in 'for ... in ...'.",
                )
            self.zero_vars.clear()
            self.known.add(node.var_name)
            self._user_defined.add(node.var_name)
            self.moved.pop(node.var_name, None)
            self.dims[node.var_name] = None
            self.types[node.var_name] = "str" if itype == "str" else None
            pre_lengths = dict(self.list_lengths)
            self.loop_depth += 1
            self._check_block(node.body)
            self.loop_depth -= 1
            self.list_lengths = {k: v for k, v in pre_lengths.items() if self.list_lengths.get(k) == v}
            return

        if isinstance(node, ast.FnDef):
            self._register_symbol(node.name)
            self.known.add(node.name)
            self._user_defined.add(node.name)
            self.fn_arities[node.name] = len(node.params)

            # Parse parameter and return type annotations
            p_dims: Dict[str, Optional[Dim]] = {}
            p_types: Dict[str, Optional[str]] = {}
            for pname, phint in node.param_types.items():
                hd, ht = _parse_type_hint(phint)
                p_dims[pname] = hd
                p_types[pname] = ht

            ret_h_dim, ret_h_type = _parse_type_hint(node.return_type)

            # Save ALL mutable static state across FnDef (prevents outer scope pollution)
            saved_known = set(self.known)
            saved_user_defined = set(self._user_defined)
            saved_moved = dict(self.moved)
            saved_dims = dict(self.dims)
            saved_types = dict(self.types)
            saved_lengths = dict(self.list_lengths)
            saved_zeros = set(self.zero_vars)
            saved_consts = set(self.consts)
            saved_const_containers = set(self.const_containers)
            saved_loop_depth = self.loop_depth
            saved_param_set = self._current_fn_param_set
            saved_param_constraints = self._current_fn_param_constraints
            saved_ret_dims = self._current_fn_return_dims
            saved_ret_types = self._current_fn_return_types
            saved_ret_h_dim = self._current_fn_return_hint_dim
            saved_ret_h_type = self._current_fn_return_hint_type
            saved_try_catch_depth = self._in_try_catch_depth

            # Register placeholder signature for recursive calls
            self.fn_sigs[node.name] = _FnSignature(
                name=node.name,
                params=list(node.params),
                param_dims=p_dims,
                param_types=p_types,
                inferred_param_dims={},
                return_dim=ret_h_dim,
                return_type=ret_h_type,
            )

            self.loop_depth = 0
            self.fn_depth += 1
            self._in_try_catch_depth = 0
            self._current_fn_param_set = set(node.params)
            self._current_fn_param_constraints = {}
            self._current_fn_return_dims = []
            self._current_fn_return_types = []
            self._current_fn_return_hint_dim = ret_h_dim
            self._current_fn_return_hint_type = ret_h_type

            for p in node.params:
                self.known.add(p)
                self._user_defined.add(p)
                self.moved.pop(p, None)
                self.dims[p] = p_dims.get(p)
                self.types[p] = p_types.get(p)
                self.zero_vars.discard(p)
                self.consts.discard(p)

            self._check_block(node.body)

            # Finalize inferred return dim/type & param constraints
            inferred_ret_dim = ret_h_dim
            if inferred_ret_dim is None and self._current_fn_return_dims:
                non_none = [d for d in self._current_fn_return_dims if d is not None]
                if len(non_none) == len(self._current_fn_return_dims) and all(d == non_none[0] for d in non_none):
                    inferred_ret_dim = non_none[0]

            inferred_ret_type = ret_h_type
            if inferred_ret_type is None and self._current_fn_return_types:
                non_none_t = [t for t in self._current_fn_return_types if t is not None]
                if len(non_none_t) == len(self._current_fn_return_types) and all(t == non_none_t[0] for t in non_none_t):
                    inferred_ret_type = non_none_t[0]

            self.fn_sigs[node.name] = _FnSignature(
                name=node.name,
                params=list(node.params),
                param_dims=p_dims,
                param_types=p_types,
                inferred_param_dims=dict(self._current_fn_param_constraints),
                return_dim=inferred_ret_dim,
                return_type=inferred_ret_type,
            )

            # Restore outer scope cleanly
            self.fn_depth -= 1
            self.loop_depth = saved_loop_depth
            self.known = saved_known
            self._user_defined = saved_user_defined
            self.moved = saved_moved
            self.dims = saved_dims
            self.types = saved_types
            self.list_lengths = saved_lengths
            self.zero_vars = saved_zeros
            self.consts = saved_consts
            self.const_containers = saved_const_containers
            self._current_fn_param_set = saved_param_set
            self._current_fn_param_constraints = saved_param_constraints
            self._current_fn_return_dims = saved_ret_dims
            self._current_fn_return_types = saved_ret_types
            self._current_fn_return_hint_dim = saved_ret_h_dim
            self._current_fn_return_hint_type = saved_ret_h_type
            self._in_try_catch_depth = saved_try_catch_depth
            self.types[node.name] = "fn"
            return

        if isinstance(node, ast.StructDef):
            self._register_symbol(node.name)
            self.known.add(node.name)
            self._user_defined.add(node.name)
            self.structs[node.name] = node
            self.types[node.name] = f"struct_def:{node.name}"
            for fld in node.fields:
                if fld.default is not None:
                    fdim, ftype = self._check_expr_typed(fld.default)
                    if fld.type_hint:
                        hd, ht = _parse_type_hint(fld.type_hint)
                        if not self._dims_compatible(hd, ht, fdim, ftype):
                            self._error(
                                "TYPE",
                                fld.line or node.line,
                                f"Struct '{node.name}.{fld.name}' default value does not match annotation '{fld.type_hint}'",
                                col=fld.col,
                            )
            return

        if isinstance(node, ast.ImportStmt):
            if node.is_use or node.package is not None:
                pkg = node.package or ""
                if pkg not in _BUILTIN_PACKAGE_EXPORTS:
                    self._error(
                        "IMPORT",
                        node.line,
                        f"Unknown built-in package '{pkg}'",
                        col=node.col,
                        hint=f"Available packages: {', '.join(sorted(_BUILTIN_PACKAGE_EXPORTS))}",
                    )
                bind_name = node.alias or pkg.replace("-", "_")
                self.known.add(bind_name)
                self._user_defined.add(bind_name)
                self.types[bind_name] = f"pkg:{pkg}"
                self.dims[bind_name] = None
            else:
                rel_path = node.path or ""
                if self.sandbox_mode:
                    self._error("IMPORT", node.line, f"Filesystem import '{rel_path}' is blocked in sandbox mode", col=node.col)
                elif ".." in rel_path.replace("\\", "/").split("/"):
                    self._error("IMPORT", node.line, f"Path traversal ('..') is disallowed in import '{rel_path}'", col=node.col)
                bind_name = node.alias or os.path.splitext(os.path.basename(rel_path))[0]
                if bind_name:
                    self.known.add(bind_name)
                    self._user_defined.add(bind_name)
                    self.types[bind_name] = "module"
            return

        if isinstance(node, ast.TestStmt):
            saved_known = set(self.known)
            saved_user_defined = set(self._user_defined)
            saved_moved = dict(self.moved)
            saved_dims = dict(self.dims)
            saved_types = dict(self.types)
            saved_lengths = dict(self.list_lengths)
            saved_zeros = set(self.zero_vars)
            saved_consts = set(self.consts)
            self._check_block(node.body)
            self.known = saved_known
            self._user_defined = saved_user_defined
            self.moved = saved_moved
            self.dims = saved_dims
            self.types = saved_types
            self.list_lengths = saved_lengths
            self.zero_vars = saved_zeros
            self.consts = saved_consts
            return

        if isinstance(node, ast.RequireStmt) or isinstance(node, ast.EnsureStmt):
            if self._in_try_catch_depth == 0 and isinstance(node.condition, ast.BoolLit) and node.condition.value is False:
                kind = "require" if isinstance(node, ast.RequireStmt) else "ensure"
                self._error("CONST", node.line, f"Static contract '{kind} false' will always fail", col=node.col)
            self._check_expr(node.condition)
            if node.message is not None:
                self._check_expr(node.message)
            return

        if isinstance(node, ast.BudgetStmt):
            if node.energy is not None:
                if _is_negative_literal(node.energy):
                    self._error("BUDGET", node.line, "budget energy must be non-negative", col=node.col)
                edim = self._check_expr(node.energy)
                if edim is not None and edim != _ENERGY_DIM:
                    self._error("UNIT", node.line, f"budget energy must be energy unit (J/Wh), got [{format_dim(edim)}]", col=node.col)
            if node.steps is not None:
                if _is_negative_literal(node.steps):
                    self._error("BUDGET", node.line, "budget steps must be non-negative", col=node.col)
                self._check_expr(node.steps)
            self._check_block(node.body)
            return

        if isinstance(node, ast.MissionStmt):
            self._check_block(node.body)
            return

        if isinstance(node, ast.SendStmt):
            self._check_expr(node.payload)
            self._check_expr(node.channel)
            if node.priority is not None:
                self._check_expr(node.priority)
            if node.ttl is not None:
                tdim = self._check_expr(node.ttl)
                if tdim is not None and tdim != _TIME_DIM:
                    self._error("UNIT", node.line, f"send ttl must be a time unit, got [{format_dim(tdim)}]", col=node.col)
            return

    def _combine_binary_types(
        self,
        op: str,
        ld: Optional[Dim],
        lt: Optional[str],
        rd: Optional[Dim],
        rt: Optional[str],
        line: int,
        col: int,
    ) -> Tuple[Optional[Dim], Optional[str]]:
        # Record implicit param constraints when a param interacts via +/- with a known unit
        if ld is not None and rd is not None and (ld != DIM_NONE or rd != DIM_NONE):
            if op in ("+", "-"):
                if ld != rd:
                    self._error(
                        "UNIT",
                        line,
                        f"Static dimensional mismatch for '{op}': cannot combine [{format_dim(ld) or 'scalar'}] with [{format_dim(rd) or 'scalar'}]",
                        col=col,
                        hint="Convert one operand using .to(...) or ensure both share the same physical dimension.",
                    )
                    return None, "quantity"
                return ld, "quantity"
            if op == "*":
                return dim_add(ld, rd), "quantity"
            if op == "/":
                return dim_sub(ld, rd), "quantity"
            if op == "//":
                if ld != DIM_NONE and rd != DIM_NONE:
                    if ld != rd:
                        self._error(
                            "UNIT",
                            line,
                            f"Static dimensional mismatch for '//': cannot floor-divide [{format_dim(ld)}] by [{format_dim(rd)}]",
                            col=col,
                        )
                        return None, "int"
                    return DIM_NONE, "int"
                if ld != DIM_NONE and rd == DIM_NONE:
                    return ld, "quantity"
                self._error("UNIT", line, "Cannot floor-divide bare number by Quantity", col=col)
                return None, "int"
            if op in ("<", ">", "<=", ">="):
                if ld != rd:
                    self._error(
                        "UNIT",
                        line,
                        f"Static dimensional mismatch for '{op}': cannot compare [{format_dim(ld) or 'scalar'}] with [{format_dim(rd) or 'scalar'}]",
                        col=col,
                    )
                return None, "bool"
            if op in ("==", "!="):
                if ld != rd:
                    self._error(
                        "UNIT",
                        line,
                        f"Static dimensional mismatch for '{op}': cannot compare [{format_dim(ld) or 'scalar'}] with [{format_dim(rd) or 'scalar'}]",
                        col=col,
                    )
                return None, "bool"

        if op in ("==", "!=", "<", ">", "<=", ">=", "in", "not in"):
            return None, "bool"
        if op in ("+", "-", "*", "/", "//", "%", "**"):
            if lt == "str" and rt == "str" and op == "+":
                return None, "str"
            if lt == "list" and rt == "list" and op == "+":
                return None, "list"
            if op == "/":
                return DIM_NONE if (ld == DIM_NONE and rd == DIM_NONE) else None, "float"
            if lt == "float" or rt == "float":
                return DIM_NONE if (ld == DIM_NONE and rd == DIM_NONE) else None, "float"
            if lt == "int" and rt == "int":
                return DIM_NONE, "int"
            if ld == DIM_NONE and rd == DIM_NONE:
                return DIM_NONE, "num"
        return None, None

    def _check_expr(self, node: ast.Node) -> Optional[Dim]:
        dim, _ = self._check_expr_typed(node)
        return dim

    def _check_expr_typed(self, node: ast.Node) -> Tuple[Optional[Dim], Optional[str]]:
        if isinstance(node, ast.NumberLit):
            if node.unit:
                cu = canonical_unit(node.unit)
                if cu in UNIT_DEFS:
                    return UNIT_DEFS[cu][1], "quantity"
                return None, "quantity"
            return DIM_NONE, "float" if isinstance(node.value, float) else "int"

        if isinstance(node, ast.StringLit):
            return None, "str"

        if isinstance(node, ast.FStringExpr):
            for is_expr, item, _fmt in node.parts:
                if is_expr:
                    self._check_expr(item)
            return None, "str"

        if isinstance(node, ast.BoolLit):
            return None, "bool"

        if isinstance(node, ast.NoneLit):
            return None, "none"

        if isinstance(node, ast.Ident):
            if node.name in self.moved:
                self._error(
                    "OWNERSHIP",
                    node.line,
                    f"Use after move: '{node.name}' was moved on line {self.moved[node.name]}",
                    col=node.col,
                    hint="Avoid reading a variable after passing it to move(...).",
                )
            elif node.name not in self.known:
                self._error(
                    "SCOPE",
                    node.line,
                    f"Undefined identifier '{node.name}'",
                    col=node.col,
                    hint=f"Declare '{node.name}' with 'let {node.name} = ...' or check spelling.",
                )
            return self.dims.get(node.name), self.types.get(node.name)

        if isinstance(node, ast.LambdaExpr):
            saved_known = set(self.known)
            saved_user_defined = set(self._user_defined)
            saved_moved = dict(self.moved)
            saved_dims = dict(self.dims)
            saved_types = dict(self.types)
            for p in node.params:
                self.known.add(p)
                self._user_defined.add(p)
                self.moved.pop(p, None)
                self.dims[p] = None
                self.types[p] = None
            self._check_expr(node.body)
            self.known = saved_known
            self._user_defined = saved_user_defined
            self.moved = saved_moved
            self.dims = saved_dims
            self.types = saved_types
            return None, "fn"

        if isinstance(node, ast.UnaryOp):
            d, t = self._check_expr_typed(node.operand)
            if node.op == "not":
                return None, "bool"
            return d, t

        if isinstance(node, ast.BinaryOp):
            if self._in_try_catch_depth == 0 and node.op in ("/", "//", "%"):
                if _is_zero_literal(node.right) or (isinstance(node.right, ast.Ident) and node.right.name in self.zero_vars):
                    self._error(
                        "UNIT",
                        node.line,
                        f"Static division/modulo by zero ('{node.op} 0') is blocked",
                        col=node.col,
                        hint="Ensure the divisor is non-zero or guard it with `require divisor != 0`.",
                    )
            ld, lt = self._check_expr_typed(node.left)
            rd, rt = self._check_expr_typed(node.right)

            # Record implicit parameter unit constraint inside FnDef when combined via +/- with a non-param unit
            if self.fn_depth > 0 and node.op in ("+", "-"):
                if (
                    isinstance(node.left, ast.Ident)
                    and node.left.name in self._current_fn_param_set
                    and ld is None
                    and rd is not None
                    and rd != DIM_NONE
                ):
                    self._current_fn_param_constraints[node.left.name] = rd
                elif (
                    isinstance(node.right, ast.Ident)
                    and node.right.name in self._current_fn_param_set
                    and rd is None
                    and ld is not None
                    and ld != DIM_NONE
                ):
                    self._current_fn_param_constraints[node.right.name] = ld

            if node.op == "**" and ld is not None and ld != DIM_NONE:
                if isinstance(node.right, ast.NumberLit):
                    if isinstance(node.right.value, bool) or not isinstance(node.right.value, int):
                        self._error("UNIT", node.line, "Quantity exponent must be an integer", col=node.col)
                        return None, "quantity"
                    return dim_scale(ld, node.right.value), "quantity"
                if isinstance(node.right, ast.UnaryOp) and node.right.op == "-" and isinstance(node.right.operand, ast.NumberLit) and isinstance(node.right.operand.value, int):
                    return dim_scale(ld, -node.right.operand.value), "quantity"
                if rd is not None and rd != DIM_NONE:
                    self._error("UNIT", node.line, "Exponent cannot be a physical quantity", col=node.col)
                    return None, "quantity"

            if node.op in ("and", "or"):
                return None, "bool" if (lt == "bool" and rt == "bool") else None

            return self._combine_binary_types(node.op, ld, lt, rd, rt, node.line, node.col)

        if isinstance(node, ast.UncertainExpr):
            ld, _ = self._check_expr_typed(node.value)
            rd, _ = self._check_expr_typed(node.tolerance)
            if ld is not None and rd is not None and ld != rd:
                self._error(
                    "UNIT",
                    node.line,
                    f"Uncertainty unit mismatch: [{format_dim(ld) or 'scalar'}] +- [{format_dim(rd) or 'scalar'}]",
                    col=node.col,
                )
            return ld, "uncertain"

        if isinstance(node, ast.Call):
            arg_results: List[Tuple[Optional[Dim], Optional[str]]] = []
            if isinstance(node.callee, ast.Ident):
                cname = node.callee.name
                if cname == "tmr":
                    self.tmr_count += 1
                if not self.allow_parallel_loops and cname in (
                    "par_for", "par_iter", "parallel", "parallel_for", "spawn", "thread", "async_run"
                ):
                    self._error(
                        "PARALLEL_LOOP",
                        node.line,
                        f"Parallel processing call '{cname}' is disabled (default is sequential processing; pass --allow-parallel-processing to enable)",
                        col=node.col,
                    )
                if self.sandbox_mode and cname in _SANDBOX_HAZARDS:
                    self._error(
                        "IO",
                        node.line,
                        f"'{cname}()' is blocked in sandbox mode",
                        col=node.col,
                    )
                if cname == "move":
                    if len(node.args) == 1 and isinstance(node.args[0], ast.Ident):
                        target = node.args[0].name
                        dim, typ = self._check_expr_typed(node.args[0])
                        self.moved[target] = node.line
                        return dim, typ
                if cname == "quantity" and len(node.args) == 2 and isinstance(node.args[1], ast.StringLit):
                    self._check_expr(node.args[0])
                    self._check_expr(node.args[1])
                    qdim, _ = _parse_type_hint(node.args[1].value)
                    return qdim, "quantity"

                # Check callee existence first
                self._check_expr(node.callee)
                for a in node.args:
                    arg_results.append(self._check_expr_typed(a))
                kw_results: List[Tuple[str, Optional[Dim], Optional[str]]] = []
                for k, v in node.kwargs:
                    kd, kt = self._check_expr_typed(v)
                    kw_results.append((k, kd, kt))

                if cname in ("append", "pop", "extend") and node.args:
                    root_name = _root_ident_name(node.args[0])
                    if root_name and (root_name in self.consts or root_name in self.const_containers):
                        self._error(
                            "CONST",
                            node.line,
                            f"Cannot mutate constant '{root_name}' via '{cname}()'",
                            col=node.col,
                        )
                    if isinstance(node.args[0], ast.Ident):
                        self.list_lengths.pop(node.args[0].name, None)

                # User-defined struct constructor check
                if cname in self.structs:
                    sdef = self.structs[cname]
                    total_args = len(node.args) + len(node.kwargs)
                    if total_args > len(sdef.fields):
                        self._error(
                            "ARITY",
                            node.line,
                            f"Struct '{cname}' takes at most {len(sdef.fields)} argument(s), got {total_args}",
                            col=node.col,
                        )
                    field_names = {f.name for f in sdef.fields}
                    for k, _ in node.kwargs:
                        if k not in field_names:
                            self._error("TYPE", node.line, f"Struct '{cname}' has no field '{k}'", col=node.col)
                    return None, f"struct:{cname}"

                # User-defined function arity & unit/type compatibility check
                if cname in self.fn_sigs:
                    sig = self.fn_sigs[cname]
                    expected = len(sig.params)
                    got = len(node.args) + len(node.kwargs)
                    if got != expected or len(node.args) > expected:
                        self._error(
                            "ARITY",
                            node.line,
                            f"Function '{cname}' expects {expected} argument(s), got {got}",
                            col=node.col,
                        )
                    else:
                        bound_args: Dict[str, Tuple[Optional[Dim], Optional[str]]] = {}
                        for idx, (adim, atype) in enumerate(arg_results):
                            pname = sig.params[idx]
                            bound_args[pname] = (adim, atype)
                        for k, adim, atype in kw_results:
                            if k not in sig.params:
                                self._error(
                                    "TYPE",
                                    node.line,
                                    f"Function '{cname}' got unexpected keyword argument '{k}'",
                                    col=node.col,
                                )
                            elif k in bound_args:
                                self._error(
                                    "TYPE",
                                    node.line,
                                    f"Function '{cname}' got multiple values for argument '{k}'",
                                    col=node.col,
                                )
                            else:
                                bound_args[k] = (adim, atype)
                        for pname in sig.params:
                            if pname in bound_args:
                                adim, atype = bound_args[pname]
                                exp_dim = sig.param_dims.get(pname) or sig.inferred_param_dims.get(pname)
                                exp_type = sig.param_types.get(pname)
                                if exp_dim is not None or exp_type is not None:
                                    if not self._dims_compatible(exp_dim, exp_type, adim, atype):
                                        if exp_dim is not None:
                                            self._error(
                                                "UNIT",
                                                node.line,
                                                f"Argument '{pname}' of '{cname}' expects [{format_dim(exp_dim) or 'scalar'}], got [{format_dim(adim) if adim is not None else (atype or 'unknown')}]",
                                                col=node.col,
                                            )
                                        else:
                                            self._error(
                                                "TYPE",
                                                node.line,
                                                f"Argument '{pname}' of '{cname}' expects '{exp_type}', got '{atype}'",
                                                col=node.col,
                                            )
                    return sig.return_dim, sig.return_type

                if cname in self.fn_arities:
                    expected = self.fn_arities[cname]
                    got = len(node.args) + len(node.kwargs)
                    if got != expected:
                        self._error(
                            "ARITY",
                            node.line,
                            f"Function '{cname}' expects {expected} argument(s), got {got}",
                            col=node.col,
                        )
                    return None, None

                # A user binding such as `let count = (x) => x` hides the builtin,
                # so builtin arity and return types do not apply to it.
                if cname in self._user_defined:
                    return None, None

                # Stdlib arity check (only when no kwargs used)
                if not node.kwargs and cname in BUILTIN_SIGNATURES:
                    bounds = _builtin_arity_bounds(cname)
                    if bounds is not None:
                        min_a, max_a = bounds
                        got = len(node.args)
                        if got < min_a or (max_a is not None and got > max_a):
                            self._error(
                                "ARITY",
                                node.line,
                                f"Builtin '{cname}' expects {min_a}" + (f"..{max_a}" if max_a is not None else "+") + f" argument(s), got {got}",
                                col=node.col,
                            )
                if cname == "abs" and len(arg_results) == 1:
                    return arg_results[0]
                if cname == "round" and len(arg_results) >= 1:
                    return arg_results[0][0], "int" if (len(node.args) >= 2 and isinstance(node.args[1], ast.NumberLit) and node.args[1].value == 0 and arg_results[0][0] == DIM_NONE) else arg_results[0][1]
                if cname == "tmr":
                    return None, "tmr"
                if cname == "uncertain":
                    return arg_results[0][0] if arg_results else None, "uncertain"
                if cname == "clock":
                    return _TIME_DIM, "quantity"
                if cname in ("str", "json_encode", "csv_encode", "sha256_hash", "hmac_sha256", "utc_now", "upper", "lower", "trim", "replace", "join", "substr", "chr", "fmt", "repeat", "pad_left", "pad_right", "char_at"):
                    return None, "str"
                if cname in ("len", "int", "ord", "math_floor", "math_ceil", "pending_bundles", "dropped_bundles", "bit_and", "bit_or", "bit_xor", "bit_shl", "bit_shr", "index_of", "find", "count_sub", "count"):
                    return DIM_NONE, "int"
                if cname in ("float", "math_sin", "math_cos", "math_tan", "math_asin", "math_acos", "math_atan2", "math_sqrt", "math_pow", "math_exp", "math_log", "vec_norm", "rand"):
                    return DIM_NONE, "float"
                if cname in ("range", "split", "csv_parse", "sorted", "reversed", "enumerate", "zip", "map", "filter", "keys", "values", "items", "unique", "flatten", "chunk", "split_lines", "insert", "remove_at"):
                    return None, "list"
                if cname in ("has_key", "contains", "starts_with", "ends_with", "any", "all"):
                    return None, "bool"
                return None, None

            # Method call e.g. q.to("kmh")
            if isinstance(node.callee, ast.MemberExpr) and node.callee.member == "to" and len(node.args) == 1:
                self._check_expr(node.callee.target)
                self._check_expr(node.args[0])
                if isinstance(node.args[0], ast.StringLit):
                    tdim, _ = _parse_type_hint(node.args[0].value)
                    return tdim, "quantity"
                return None, "quantity"

            self._check_expr(node.callee)
            for a in node.args:
                self._check_expr(a)
            for _, v in node.kwargs:
                self._check_expr(v)
            return None, None

        if isinstance(node, ast.IndexExpr):
            _td, tt = self._check_expr_typed(node.target)
            _id, it = self._check_expr_typed(node.index)
            if tt in ("int", "float", "num", "bool", "none", "quantity", "uncertain"):
                self._error("TYPE", node.line, f"Type '{tt}' is not subscriptable", col=node.col)
            if (
                isinstance(node.target, ast.Ident)
                and node.target.name in self.list_lengths
                and isinstance(node.index, ast.NumberLit)
                and isinstance(node.index.value, int)
            ):
                ln = self.list_lengths[node.target.name]
                idx = node.index.value
                # Support negative indexing (-ln <= idx < ln)
                if idx < -ln or idx >= ln:
                    self._error(
                        "BOUNDS",
                        node.line,
                        f"Static list index out of bounds: '{node.target.name}[{idx}]' (length {ln})",
                        col=node.col,
                    )
            return None, None

        if isinstance(node, ast.SliceExpr):
            _td, tt = self._check_expr_typed(node.target)
            if tt in ("int", "float", "num", "bool", "none", "dict", "quantity"):
                self._error("TYPE", node.line, f"Cannot slice object of type '{tt}'", col=node.col)
            if node.start is not None:
                self._check_expr(node.start)
            if node.stop is not None:
                self._check_expr(node.stop)
            if node.step is not None:
                if self._in_try_catch_depth == 0 and _is_zero_literal(node.step):
                    self._error("MATH", node.line, "Slice step cannot be zero", col=node.col)
                self._check_expr(node.step)
            return None, tt if tt in ("list", "str") else None

        if isinstance(node, ast.MemberExpr):
            tdim, tt = self._check_expr_typed(node.target)
            if tt and tt.startswith("pkg:"):
                pkg = tt[4:]
                exports = _BUILTIN_PACKAGE_EXPORTS.get(pkg, set())
                if node.member not in exports:
                    self._error(
                        "IMPORT",
                        node.line,
                        f"Package '{pkg}' has no export '{node.member}'",
                        col=node.col,
                    )
            if tt and tt.startswith("struct:"):
                sname = tt[7:]
                sdef = self.structs.get(sname)
                if sdef is not None:
                    matching = [f for f in sdef.fields if f.name == node.member]
                    if not matching:
                        self._error("TYPE", node.line, f"Struct '{sname}' has no field '{node.member}'", col=node.col)
                    elif matching[0].type_hint:
                        return _parse_type_hint(matching[0].type_hint)
            if tt == "quantity":
                if node.member == "si" or node.member == "value":
                    return DIM_NONE, "float"
                if node.member == "unit":
                    return None, "str"
            if tt == "uncertain" and node.member in ("min", "max", "value", "tol"):
                return tdim, "quantity" if tdim is not None and tdim != DIM_NONE else "float"
            return None, None

        if isinstance(node, ast.ReceiveExpr):
            self._check_expr(node.channel)
            return None, None

        if isinstance(node, ast.ListLit):
            for e in node.elements:
                self._check_expr(e)
            return None, "list"

        if isinstance(node, ast.DictLit):
            for k, v in node.pairs:
                self._check_expr(k)
                self._check_expr(v)
            return None, "dict"

        return None, None


class Linter:
    """Static linter producing non-fatal warnings/hints (unused_var, float_equality, unreachable_code, spend_outside_budget)."""

    def __init__(self, file_path: str = "<input>"):
        self.file_path = file_path
        self._source = ""
        self.issues: List[SafetyIssue] = []

    def _warn(self, line: int, msg: str, hint: str = "", col: int = 1):
        self.issues.append(
            SafetyIssue(
                severity="WARN",
                category="LINT",
                line=line,
                message=msg,
                col=col,
                hint=hint,
                source_line=extract_source_line(self._source, line),
                file_path=self.file_path,
            )
        )

    def lint_source(self, source: str) -> SafetyReport:
        self._source = source
        self.issues = []
        try:
            tokens = Lexer(source).tokenize()
            program = Parser(tokens, source=source).parse()
        except (LexerError, ParseError, MiraPGLError) as err:
            self.issues.append(
                SafetyIssue(
                    severity="ERROR",
                    category=err.category or "SYNTAX",
                    line=err.line or 1,
                    message=err.message or str(err),
                    col=err.col or 1,
                    end_col=err.end_col or 0,
                    hint=err.hint or "",
                    source_line=err.source_line or extract_source_line(source, err.line or 1),
                    file_path=self.file_path,
                    code_override=err.code,
                )
            )
            return SafetyReport(passed=False, issues=list(self.issues))

        # Collect declared and read identifiers, float types, unreachable code, spend outside budget
        declared: List[Tuple[str, int, int, bool]] = []  # (name, line, col, is_const)
        read_vars: Set[str] = set()
        float_vars: Set[str] = set()
        budget_depth = 0
        fn_depth = 0
        fn_spends: Dict[str, List[int]] = {}
        fns_called_in_budget: Set[str] = set()
        current_fn: Optional[str] = None

        def _is_float_expr(expr: ast.Node) -> bool:
            if isinstance(expr, ast.NumberLit):
                return isinstance(expr.value, float)
            if isinstance(expr, ast.Ident):
                return expr.name in float_vars
            if isinstance(expr, ast.UnaryOp):
                return _is_float_expr(expr.operand)
            if isinstance(expr, ast.BinaryOp) and expr.op in ("+", "-", "*", "/"):
                return expr.op == "/" or _is_float_expr(expr.left) or _is_float_expr(expr.right)
            return False

        def walk_expr(expr: ast.Node):
            if isinstance(expr, ast.Ident):
                read_vars.add(expr.name)
            elif isinstance(expr, ast.FStringExpr):
                for is_e, item, _ in expr.parts:
                    if is_e:
                        walk_expr(item)
            elif isinstance(expr, ast.UnaryOp):
                walk_expr(expr.operand)
            elif isinstance(expr, ast.BinaryOp):
                if expr.op in ("==", "!=") and (_is_float_expr(expr.left) or _is_float_expr(expr.right)):
                    self._warn(
                        expr.line,
                        f"float_equality: direct '{expr.op}' comparison with floating-point value may suffer precision drift",
                        hint="Use `abs(a - b) < 1e-6` for floating-point comparisons.",
                        col=expr.col,
                    )
                walk_expr(expr.left)
                walk_expr(expr.right)
            elif isinstance(expr, ast.UncertainExpr):
                walk_expr(expr.value)
                walk_expr(expr.tolerance)
            elif isinstance(expr, ast.Call):
                if isinstance(expr.callee, ast.Ident):
                    cname = expr.callee.name
                    if cname == "spend" and budget_depth == 0:
                        if fn_depth == 0:
                            self._warn(
                                expr.line,
                                "spend_outside_budget: 'spend()' called outside any 'budget ...:' scope (no effect)",
                                hint="Wrap energy-consuming calls inside `budget energy=..., steps=...:`.",
                                col=expr.col,
                            )
                        elif current_fn is not None:
                            fn_spends.setdefault(current_fn, []).append(expr.line)
                    if budget_depth > 0:
                        fns_called_in_budget.add(cname)
                walk_expr(expr.callee)
                for a in expr.args:
                    walk_expr(a)
                for _, v in expr.kwargs:
                    walk_expr(v)
            elif isinstance(expr, ast.IndexExpr):
                walk_expr(expr.target)
                walk_expr(expr.index)
            elif isinstance(expr, ast.SliceExpr):
                walk_expr(expr.target)
                if expr.start is not None:
                    walk_expr(expr.start)
                if expr.stop is not None:
                    walk_expr(expr.stop)
                if expr.step is not None:
                    walk_expr(expr.step)
            elif isinstance(expr, ast.MemberExpr):
                walk_expr(expr.target)
            elif isinstance(expr, ast.ReceiveExpr):
                walk_expr(expr.channel)
            elif isinstance(expr, ast.ListLit):
                for e in expr.elements:
                    walk_expr(e)
            elif isinstance(expr, ast.DictLit):
                for k, v in expr.pairs:
                    walk_expr(k)
                    walk_expr(v)
            elif isinstance(expr, ast.LambdaExpr):
                walk_expr(expr.body)

        def walk_block(stmts: List[ast.Node]):
            nonlocal budget_depth, fn_depth, current_fn
            terminated = False
            for s in stmts:
                if terminated:
                    self._warn(
                        s.line,
                        "unreachable_code: statement will never execute after return/fail/break/continue",
                        hint="Remove unreachable statements or move them before the terminating statement.",
                        col=s.col,
                    )
                    terminated = False  # warn once per dead tail
                    break
                if isinstance(s, ast.LetStmt):
                    walk_expr(s.value)
                    if s.name in STDLIB_BUILTIN_NAMES and s.name not in _SHADOW_EXEMPT:
                        self._warn(
                            s.line,
                            f"shadowed_builtin: variable '{s.name}' shadows a built-in function",
                            hint=f"Rename '{s.name}' to avoid masking the built-in.",
                            col=s.col,
                        )
                    if _is_float_expr(s.value):
                        float_vars.add(s.name)
                    declared.append((s.name, s.line, s.col, s.is_const))
                elif isinstance(s, ast.AssignStmt):
                    if isinstance(s.target, ast.Ident):
                        if _is_float_expr(s.value):
                            float_vars.add(s.target.name)
                    else:
                        walk_expr(s.target)
                    walk_expr(s.value)
                elif isinstance(s, ast.CompoundAssignStmt):
                    walk_expr(s.target)
                    walk_expr(s.value)
                elif isinstance(s, ast.ExprStmt):
                    walk_expr(s.expr)
                elif isinstance(s, ast.ReturnStmt):
                    if s.value is not None:
                        walk_expr(s.value)
                    terminated = True
                elif isinstance(s, (ast.BreakStmt, ast.ContinueStmt)):
                    terminated = True
                elif isinstance(s, ast.FailStmt):
                    walk_expr(s.message)
                    terminated = True
                elif isinstance(s, (ast.RequireStmt, ast.EnsureStmt)):
                    walk_expr(s.condition)
                    if s.message is not None:
                        walk_expr(s.message)
                elif isinstance(s, ast.IfStmt):
                    for cond, body in s.branches:
                        walk_expr(cond)
                        walk_block(body)
                    if s.else_body:
                        walk_block(s.else_body)
                elif isinstance(s, ast.WhileStmt):
                    walk_expr(s.condition)
                    walk_block(s.body)
                elif isinstance(s, ast.ForStmt):
                    walk_expr(s.iterable)
                    walk_block(s.body)
                elif isinstance(s, ast.MatchStmt):
                    walk_expr(s.subject)
                    for pat, body in s.cases:
                        if pat is not None:
                            walk_expr(pat)
                        walk_block(body)
                elif isinstance(s, ast.TryStmt):
                    walk_block(s.try_body)
                    if s.catch_body:
                        walk_block(s.catch_body)
                    if s.finally_body:
                        walk_block(s.finally_body)
                elif isinstance(s, ast.FnDef):
                    prev_fn = current_fn
                    current_fn = s.name
                    fn_depth += 1
                    walk_block(s.body)
                    fn_depth -= 1
                    current_fn = prev_fn
                elif isinstance(s, ast.BudgetStmt):
                    if s.energy is not None:
                        walk_expr(s.energy)
                    if s.steps is not None:
                        walk_expr(s.steps)
                    budget_depth += 1
                    walk_block(s.body)
                    budget_depth -= 1
                elif isinstance(s, ast.MissionStmt):
                    walk_block(s.body)
                elif isinstance(s, ast.SendStmt):
                    walk_expr(s.payload)
                    walk_expr(s.channel)
                    if s.priority is not None:
                        walk_expr(s.priority)
                    if s.ttl is not None:
                        walk_expr(s.ttl)
                elif isinstance(s, ast.TestStmt):
                    walk_block(s.body)

        walk_block(program.body)

        for name, line, col, is_const in declared:
            if not name.startswith("_") and not is_const and name not in read_vars:
                self._warn(
                    line,
                    f"unused_var: variable '{name}' is declared but never used",
                    hint=f"Remove '{name}' or prefix it with '_{name}' if intentional.",
                    col=col,
                )

        for fname, lines in fn_spends.items():
            if fname not in fns_called_in_budget:
                for ln in lines:
                    self._warn(
                        ln,
                        f"spend_outside_budget: 'spend()' in '{fname}' is not called inside any 'budget ...:' block",
                        hint="Call this function inside `budget energy=..., steps=...:` to enforce energy limits.",
                    )

        return SafetyReport(
            passed=not any(i.severity == "ERROR" for i in self.issues),
            issues=list(self.issues),
            bindings_analyzed=len(declared),
        )


def lint_source(source: str, file_path: str = "<input>") -> SafetyReport:
    return Linter(file_path=file_path).lint_source(source)
