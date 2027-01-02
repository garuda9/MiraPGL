"""
MiraPGL Bytecode Compiler & Stack VM (v1.0.0)
100% AST parity with Interpreter using shared ExecutionContext and stdlib.
Features:
  - Frame-local iter_stack for OP_FOR_ITER (zero stack corruption on return/break/continue/try)
  - Runtime const immutability enforcement (redeclaration, reassignment, const container mutation)
  - Native compilation & execution of ALL AST statements & expressions
  - Structured MiraPGLError hierarchy with line/source enrichment (zero raw Python tracebacks)
"""

from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from . import ast_nodes as ast
from .lexer import Lexer
from .parser import Parser
from .runtime import (
    BoundsError,
    BudgetContext,
    BudgetError, SandboxError,
    ContractError,
    DIM_NONE,
    DTNNetwork,
    ExecutionContext,
    MathError,
    MissionFault,
    MyraErrorValue,
    MyraImportError,
    MiraPGLError,
    MyraStructDef,
    MyraStructInstance,
    MyraTypeError,
    Quantity,
    RadiationError,
    TMRValue,
    UncertainValue,
    UnitError,
    ResultValue,
    active_custom_units,
    dim_add,
    dim_sub,
    format_dim,
    require_same_dim,
)
from .stdlib import BUILTIN_NAMES as STDLIB_BUILTIN_NAMES, add_padding, format_mira_value, format_percent, get_builtin_package, install_stdlib


# Compact integer opcodes
OP_LOAD_CONST = 1
OP_LOAD_VAR = 2
OP_STORE_VAR = 3
OP_ADD = 4
OP_SUB = 5
OP_MUL = 6
OP_DIV = 7
OP_MOD = 8
OP_LT = 9
OP_GT = 10
OP_LTE = 11
OP_GTE = 12
OP_EQ = 13
OP_NEQ = 14
OP_JUMP = 15
OP_JUMP_IF_FALSE = 16
OP_POP = 17
OP_PRINT = 18
OP_HALT = 19
OP_NEG = 20

OP_AND = 21
OP_OR = 22
OP_NOT = 23
OP_IN = 24
OP_BUILD_LIST = 25
OP_BUILD_DICT = 26
OP_LOAD_INDEX = 27
OP_STORE_INDEX = 28
OP_GET_ITER = 29
OP_FOR_ITER = 30
OP_MAKE_FN = 31
OP_CALL = 32
OP_RETURN = 33
OP_LOAD_GLOBAL = 34
OP_LOAD_UPVALUE = 35
OP_STORE_UPVALUE = 36
OP_DUP = 37
OP_JUMP_IF_TRUE = 38
OP_LOAD_ATTR = 39

# v1.0.0 opcodes for full parity
OP_DEFINE_VAR = 40
OP_STORE_GLOBAL = 41
OP_POW = 42
OP_FLOORDIV = 43
OP_NOT_IN = 44
OP_LOAD_SLICE = 45
OP_STORE_ATTR = 46
OP_CALL_KW = 47
OP_BUILD_UNCERTAIN = 48
OP_BUILD_FSTRING = 49
OP_POP_ITER = 50
OP_RECEIVE = 51
OP_SEND = 52
OP_REQUIRE = 53
OP_ENSURE = 54
OP_FAIL = 55
OP_ENTER_BUDGET = 56
OP_EXIT_BUDGET = 57
OP_ENTER_MISSION = 58
OP_EXIT_MISSION = 59
OP_PUSH_TRY = 60
OP_POP_TRY = 61
OP_END_FINALLY = 62
OP_MAKE_STRUCT = 63
OP_IMPORT = 64
OP_STEP = 65
OP_VALUES_EQ = 66
OP_TRACE = 67
OP_MAKE_QTY = 68

_UNSET = object()

BUILTIN_NAMES = set(STDLIB_BUILTIN_NAMES) | {
    "print",
    "show",
    "len",
    "range",
    "str",
    "int",
    "float",
    "abs",
    "round",
    "append",
    "move",
    "tmr",
    "inject_fault",
    "read",
    "uncertain",
    "link_delay",
    "advance_clock",
    "clock",
    "spend",
    "pending_bundles",
    "dropped_bundles",
}


class VMUnsupported(Exception):
    pass


@dataclass
class CompiledChunk:
    code: List[Tuple[int, Any]]
    consts: List[Any]
    var_names: List[str]
    name: str = "<main>"
    params: List[str] = field(default_factory=list)
    upvalue_defs: List[Tuple[bool, int]] = field(default_factory=list)
    lines: List[int] = field(default_factory=list)
    is_lambda: bool = False
    decorators: List[str] = field(default_factory=list)


class VMFunction:
    """Runtime closure object carrying compiled bytecode and captured upvalue references."""

    __slots__ = ("chunk", "upvalues", "mod_scope")

    def __init__(
        self,
        chunk: CompiledChunk,
        upvalues: List[Tuple[List[Any], Set[int], int]],
        mod_scope: Any = None,
    ):
        self.chunk = chunk
        self.upvalues = upvalues
        self.mod_scope = mod_scope

    def __repr__(self) -> str:
        return f"<fn {self.chunk.name}({', '.join(self.chunk.params)})>"


@dataclass
class _LoopCtx:
    is_for: bool
    continue_target: Optional[int]  # None for `while` (patched after condition) or int for `for`
    break_patches: List[int] = field(default_factory=list)
    continue_patches: List[int] = field(default_factory=list)
    try_depth: int = 0
    budget_depth: int = 0


@dataclass
class _TryCtx:
    finally_body: Optional[List[ast.Node]]
    iter_depth: int
    budget_depth: int


class BytecodeCompiler:
    def __init__(
        self,
        parent: Optional["BytecodeCompiler"] = None,
        name: str = "<main>",
        params: Optional[List[str]] = None,
        is_lambda: bool = False,
        decorators: Optional[List[str]] = None,
        emit_trace: bool = False,
    ):
        self.parent = parent
        self.name = name
        self.params = list(params) if params else []
        self.is_lambda = is_lambda
        self.decorators = list(decorators) if decorators else []
        self.emit_trace = emit_trace

        self.code: List[Tuple[int, Any]] = []
        self.lines: List[int] = []
        self.consts: List[Any] = []
        self.var_map: Dict[str, int] = {}
        self.var_names: List[str] = []
        self.upvalue_map: Dict[str, int] = {}
        self.upvalue_defs: List[Tuple[bool, int]] = []
        self.loop_stack: List[_LoopCtx] = []
        self.try_stack: List[_TryCtx] = []
        self.budget_depth: int = 0
        self._temp_counter: int = 0

        for p in self.params:
            self._var_idx(p)

    def _new_temp(self, prefix: str = "__vm_tmp") -> int:
        self._temp_counter += 1
        return self._var_idx(f"{prefix}_{self._temp_counter}")

    def _add_const(self, val: Any) -> int:
        self.consts.append(val)
        return len(self.consts) - 1

    def _var_idx(self, name: str) -> int:
        if name not in self.var_map:
            self.var_map[name] = len(self.var_names)
            self.var_names.append(name)
        return self.var_map[name]

    def _resolve_upvalue(self, name: str) -> Optional[int]:
        if self.parent is None:
            return None
        if name in self.upvalue_map:
            return self.upvalue_map[name]
        if name in self.parent.var_map:
            idx = len(self.upvalue_defs)
            self.upvalue_defs.append((True, self.parent.var_map[name]))
            self.upvalue_map[name] = idx
            return idx
        parent_uv = self.parent._resolve_upvalue(name)
        if parent_uv is not None:
            idx = len(self.upvalue_defs)
            self.upvalue_defs.append((False, parent_uv))
            self.upvalue_map[name] = idx
            return idx
        return None

    def _emit(self, op: int, arg: Any = None, line: int = 0) -> int:
        self.code.append((op, arg))
        self.lines.append(line)
        return len(self.code) - 1

    def _emit_load_name(self, name: str, line: int):
        if name in self.var_map:
            self._emit(OP_LOAD_VAR, self.var_map[name], line)
            return
        uv = self._resolve_upvalue(name)
        if uv is not None:
            self._emit(OP_LOAD_UPVALUE, uv, line)
            return
        # Global / builtin / forward top-level identifier
        self._emit(OP_LOAD_GLOBAL, name, line)

    def _emit_store_name(self, name: str, line: int):
        if name in self.var_map:
            self._emit(OP_STORE_VAR, self.var_map[name], line)
            return
        uv = self._resolve_upvalue(name)
        if uv is not None:
            self._emit(OP_STORE_UPVALUE, uv, line)
            return
        if self.parent is None:
            if name in BUILTIN_NAMES:
                self._emit(OP_STORE_GLOBAL, name, line)
                return
            self._emit(OP_STORE_VAR, self._var_idx(name), line)
            return
        self._emit(OP_STORE_GLOBAL, name, line)

    def compile_program(self, program: ast.Program) -> CompiledChunk:
        # Pre-register top-level functions and structs so mutual recursion & forward calls work
        for stmt in program.body:
            if isinstance(stmt, (ast.FnDef, ast.StructDef)):
                self._var_idx(stmt.name)
        if program.body:
            for stmt in program.body[:-1]:
                self._compile_stmt(stmt, keep_value=False)
            self._compile_stmt(program.body[-1], keep_value=True)
        self._emit(OP_HALT, None, 0)
        return CompiledChunk(
            self.code,
            self.consts,
            self.var_names,
            self.name,
            self.params,
            self.upvalue_defs,
            self.lines,
        )

    def _emit_cleanup_for_jump(
        self,
        target_try_depth: int,
        target_budget_depth: int,
        extra_iter_pops: int,
        line: int,
    ):
        # Emit inline finally blocks, try pops, budget exits, and iter pops from innermost out.
        # Slice try_stack around compiling each finally_body so return/break/continue inside
        # finally does not infinitely recurse back into the same try handler.
        saved_try_stack = list(self.try_stack)
        saved_budget_depth = self.budget_depth
        try:
            cur_try = len(saved_try_stack)
            cur_budget = saved_budget_depth
            while cur_try > target_try_depth:
                cur_try -= 1
                tctx = saved_try_stack[cur_try]
                while cur_budget > tctx.budget_depth:
                    self._emit(OP_EXIT_BUDGET, None, line)
                    cur_budget -= 1
                self._emit(OP_POP_TRY, None, line)
                if tctx.finally_body:
                    self.try_stack = saved_try_stack[:cur_try]
                    self.budget_depth = cur_budget
                    for fs in tctx.finally_body:
                        self._compile_stmt(fs)
            while cur_budget > target_budget_depth:
                self._emit(OP_EXIT_BUDGET, None, line)
                cur_budget -= 1
            for _ in range(max(0, extra_iter_pops)):
                self._emit(OP_POP_ITER, None, line)
        finally:
            self.try_stack = saved_try_stack
            self.budget_depth = saved_budget_depth

    def _compile_fn(self, node: ast.FnDef) -> CompiledChunk:
        fn_slot = self._var_idx(node.name)
        fn_compiler = BytecodeCompiler(
            parent=self,
            name=node.name,
            params=node.params,
            is_lambda=False,
            decorators=node.decorators,
            emit_trace=self.emit_trace,
        )
        # Pre-register nested functions/structs inside function body
        for s in node.body:
            if isinstance(s, (ast.FnDef, ast.StructDef)):
                fn_compiler._var_idx(s.name)
        for stmt in node.body:
            fn_compiler._compile_stmt(stmt)
        fn_compiler._emit(OP_LOAD_CONST, fn_compiler._add_const(None), node.line)
        fn_compiler._emit(OP_RETURN, None, node.line)
        chunk = CompiledChunk(
            fn_compiler.code,
            fn_compiler.consts,
            fn_compiler.var_names,
            fn_compiler.name,
            fn_compiler.params,
            fn_compiler.upvalue_defs,
            fn_compiler.lines,
            is_lambda=False,
            decorators=list(node.decorators),
        )
        const_idx = self._add_const(chunk)
        self._emit(OP_MAKE_FN, const_idx, node.line)
        self._emit(OP_DEFINE_VAR, (fn_slot, False), node.line)
        return chunk

    def _compile_lambda(self, node: ast.LambdaExpr) -> None:
        fn_compiler = BytecodeCompiler(
            parent=self,
            name="<lambda>",
            params=node.params,
            is_lambda=True,
            emit_trace=self.emit_trace,
        )
        fn_compiler._compile_expr(node.body)
        fn_compiler._emit(OP_RETURN, None, node.line)
        chunk = CompiledChunk(
            fn_compiler.code,
            fn_compiler.consts,
            fn_compiler.var_names,
            "<lambda>",
            fn_compiler.params,
            fn_compiler.upvalue_defs,
            fn_compiler.lines,
            is_lambda=True,
        )
        const_idx = self._add_const(chunk)
        self._emit(OP_MAKE_FN, const_idx, node.line)

    def _compile_block(self, stmts: List[ast.Node], keep_value: bool = False, line: int = 0) -> None:
        if not stmts:
            if keep_value:
                self._emit(OP_LOAD_CONST, self._add_const(None), line)
            return
        for s in stmts[:-1]:
            self._compile_stmt(s, keep_value=False)
        self._compile_stmt(stmts[-1], keep_value=keep_value)

    def _compile_stmt(self, node: ast.Node, keep_value: bool = False):
        line = getattr(node, "line", 0)
        self._emit(OP_STEP, None, line)
        if self.emit_trace:
            self._emit(OP_TRACE, line, line)

        if isinstance(node, ast.LetStmt):
            self._compile_expr(node.value)
            if keep_value:
                self._emit(OP_DUP, None, line)
            slot = self._var_idx(node.name)
            self._emit(OP_DEFINE_VAR, (slot, node.is_const), line)
            return

        if isinstance(node, ast.AssignStmt):
            if isinstance(node.target, ast.Ident):
                self._compile_expr(node.value)
                if keep_value:
                    self._emit(OP_DUP, None, line)
                self._emit_store_name(node.target.name, line)
                return
            if isinstance(node.target, ast.IndexExpr):
                if isinstance(node.target.target, ast.Ident):
                    # Pass target name hint for const container check
                    tname = node.target.target.name
                else:
                    tname = None
                self._compile_expr(node.target.target)
                self._compile_expr(node.target.index)
                self._compile_expr(node.value)
                if keep_value:
                    val_tmp = self._new_temp()
                    self._emit(OP_DEFINE_VAR, (val_tmp, False), line)
                    self._emit(OP_LOAD_VAR, val_tmp, line)
                    self._emit(OP_STORE_INDEX, tname, line)
                    self._emit(OP_LOAD_VAR, val_tmp, line)
                else:
                    self._emit(OP_STORE_INDEX, tname, line)
                return
            if isinstance(node.target, ast.MemberExpr):
                self._compile_expr(node.target.target)
                self._compile_expr(node.value)
                if keep_value:
                    val_tmp = self._new_temp()
                    self._emit(OP_DEFINE_VAR, (val_tmp, False), line)
                    self._emit(OP_LOAD_VAR, val_tmp, line)
                    self._emit(OP_STORE_ATTR, node.target.member, line)
                    self._emit(OP_LOAD_VAR, val_tmp, line)
                else:
                    self._emit(OP_STORE_ATTR, node.target.member, line)
                return
            raise MiraPGLError(f"Line {line}: Invalid assignment target", line=line)

        if isinstance(node, ast.CompoundAssignStmt):
            op_map = {"+=": OP_ADD, "-=": OP_SUB, "*=": OP_MUL, "/=": OP_DIV}
            bin_op = op_map[node.op]
            if isinstance(node.target, ast.Ident):
                self._emit_load_name(node.target.name, line)
                self._compile_expr(node.value)
                self._emit(bin_op, None, line)
                if keep_value:
                    self._emit(OP_DUP, None, line)
                self._emit_store_name(node.target.name, line)
                return
            if isinstance(node.target, ast.IndexExpr):
                tname = node.target.target.name if isinstance(node.target.target, ast.Ident) else None
                tgt_tmp = self._new_temp()
                idx_tmp = self._new_temp()
                self._compile_expr(node.target.target)
                self._emit(OP_DEFINE_VAR, (tgt_tmp, False), line)
                self._compile_expr(node.target.index)
                self._emit(OP_DEFINE_VAR, (idx_tmp, False), line)
                self._emit(OP_LOAD_VAR, tgt_tmp, line)
                self._emit(OP_LOAD_VAR, idx_tmp, line)
                self._emit(OP_LOAD_VAR, tgt_tmp, line)
                self._emit(OP_LOAD_VAR, idx_tmp, line)
                self._emit(OP_LOAD_INDEX, None, line)
                self._compile_expr(node.value)
                self._emit(bin_op, None, line)
                if keep_value:
                    val_tmp = self._new_temp()
                    self._emit(OP_DEFINE_VAR, (val_tmp, False), line)
                    self._emit(OP_LOAD_VAR, val_tmp, line)
                    self._emit(OP_STORE_INDEX, tname, line)
                    self._emit(OP_LOAD_VAR, val_tmp, line)
                else:
                    self._emit(OP_STORE_INDEX, tname, line)
                return
            if isinstance(node.target, ast.MemberExpr):
                tgt_tmp = self._new_temp()
                self._compile_expr(node.target.target)
                self._emit(OP_DUP, None, line)
                self._emit(OP_DEFINE_VAR, (tgt_tmp, False), line)
                self._emit(OP_LOAD_ATTR, node.target.member, line)
                self._compile_expr(node.value)
                self._emit(bin_op, None, line)
                val_tmp = self._new_temp()
                self._emit(OP_DEFINE_VAR, (val_tmp, False), line)
                self._emit(OP_LOAD_VAR, tgt_tmp, line)
                self._emit(OP_LOAD_VAR, val_tmp, line)
                self._emit(OP_STORE_ATTR, node.target.member, line)
                if keep_value:
                    self._emit(OP_LOAD_VAR, val_tmp, line)
                return
            raise MiraPGLError(f"Line {line}: Invalid compound assignment target", line=line)

        if isinstance(node, ast.ExprStmt):
            if (
                isinstance(node.expr, ast.Call)
                and not node.expr.kwargs
                and isinstance(node.expr.callee, ast.Ident)
                and node.expr.callee.name in ("print", "show")
                and node.expr.callee.name not in self.var_map
                and self._resolve_upvalue(node.expr.callee.name) is None
            ):
                for arg in node.expr.args:
                    self._compile_expr(arg)
                self._emit(OP_PRINT, len(node.expr.args), line)
                if keep_value:
                    self._emit(OP_LOAD_CONST, self._add_const(None), line)
                return
            self._compile_expr(node.expr)
            if not keep_value:
                self._emit(OP_POP, None, line)
            return

        if isinstance(node, ast.ReturnStmt):
            if self.parent is None:
                raise MiraPGLError("'return' used outside function", code="PYR-ERR-0010", category="SYNTAX", line=line)
            if node.value is not None:
                self._compile_expr(node.value)
            else:
                self._emit(OP_LOAD_CONST, self._add_const(None), line)
            if self.try_stack or self.budget_depth > 0:
                ret_tmp = self._new_temp("__ret")
                self._emit(OP_DEFINE_VAR, (ret_tmp, False), line)
                self._emit_cleanup_for_jump(0, 0, 0, line)
                self._emit(OP_LOAD_VAR, ret_tmp, line)
            self._emit(OP_RETURN, None, line)
            return

        if isinstance(node, ast.BreakStmt):
            if not self.loop_stack:
                raise MiraPGLError("'break' used outside loop", code="PYR-ERR-0010", category="SYNTAX", line=line)
            lctx = self.loop_stack[-1]
            self._emit_cleanup_for_jump(
                lctx.try_depth,
                lctx.budget_depth,
                1 if lctx.is_for else 0,
                line,
            )
            patch = self._emit(OP_JUMP, -1, line)
            lctx.break_patches.append(patch)
            return

        if isinstance(node, ast.ContinueStmt):
            if not self.loop_stack:
                raise MiraPGLError("'continue' used outside loop", code="PYR-ERR-0010", category="SYNTAX", line=line)
            lctx = self.loop_stack[-1]
            self._emit_cleanup_for_jump(lctx.try_depth, lctx.budget_depth, 0, line)
            if lctx.continue_target is not None:
                self._emit(OP_JUMP, lctx.continue_target, line)
            else:
                patch = self._emit(OP_JUMP, -1, line)
                lctx.continue_patches.append(patch)
            return

        if isinstance(node, ast.FailStmt):
            self._compile_expr(node.message)
            self._emit(OP_FAIL, line, line)
            if keep_value:
                self._emit(OP_LOAD_CONST, self._add_const(None), line)
            return

        if isinstance(node, ast.RequireStmt):
            self._compile_expr(node.condition)
            if node.message is not None:
                self._compile_expr(node.message)
            else:
                self._emit(OP_LOAD_CONST, self._add_const("Precondition failed"), line)
            self._emit(OP_REQUIRE, line, line)
            if keep_value:
                self._emit(OP_LOAD_CONST, self._add_const(None), line)
            return

        if isinstance(node, ast.EnsureStmt):
            self._compile_expr(node.condition)
            if node.message is not None:
                self._compile_expr(node.message)
            else:
                self._emit(OP_LOAD_CONST, self._add_const("Postcondition failed"), line)
            self._emit(OP_ENSURE, line, line)
            if keep_value:
                self._emit(OP_LOAD_CONST, self._add_const(None), line)
            return

        if isinstance(node, ast.FnDef):
            self._compile_fn(node)
            if keep_value:
                self._emit(OP_LOAD_VAR, self._var_idx(node.name), line)
            return

        if isinstance(node, ast.StructDef):
            field_specs = []
            for f in node.fields:
                has_def = f.default is not None
                if has_def:
                    self._compile_expr(f.default)
                field_specs.append((f.name, f.type_hint, has_def))
            slot = self._var_idx(node.name)
            self._emit(OP_MAKE_STRUCT, (node.name, field_specs), line)
            self._emit(OP_DEFINE_VAR, (slot, False), line)
            if keep_value:
                self._emit(OP_LOAD_VAR, slot, line)
            return

        if isinstance(node, ast.ImportStmt):
            bind_name = node.alias or (
                node.package.replace("-", "_") if (node.is_use or node.package is not None) else Path(node.path or "").stem
            )
            bind_slot = self._var_idx(bind_name)
            self._emit(
                OP_IMPORT,
                (bool(node.is_use or node.package is not None), node.package, node.path, node.alias, bind_slot),
                line,
            )
            if keep_value:
                self._emit(OP_LOAD_VAR, bind_slot, line)
            return

        if isinstance(node, ast.TestStmt):
            # test "..." blocks are skipped during normal execution
            if keep_value:
                self._emit(OP_LOAD_CONST, self._add_const(None), line)
            return

        if isinstance(node, ast.WhileStmt):
            loop_start = len(self.code)
            lctx = _LoopCtx(
                is_for=False,
                continue_target=loop_start,
                try_depth=len(self.try_stack),
                budget_depth=self.budget_depth,
            )
            self.loop_stack.append(lctx)
            self._compile_expr(node.condition)
            exit_patch = self._emit(OP_JUMP_IF_FALSE, -1, line)
            for s in node.body:
                self._compile_stmt(s)
            self._emit(OP_STEP, None, line)
            self._emit(OP_JUMP, loop_start, line)
            end_pos = len(self.code)
            self.code[exit_patch] = (OP_JUMP_IF_FALSE, end_pos)
            for p in lctx.break_patches:
                self.code[p] = (OP_JUMP, end_pos)
            self.loop_stack.pop()
            if keep_value:
                self._emit(OP_LOAD_CONST, self._add_const(None), line)
            return

        if isinstance(node, ast.ForStmt):
            self._compile_expr(node.iterable)
            self._emit(OP_GET_ITER, None, line)
            loop_start = len(self.code)
            lctx = _LoopCtx(
                is_for=True,
                continue_target=loop_start,
                try_depth=len(self.try_stack),
                budget_depth=self.budget_depth,
            )
            self.loop_stack.append(lctx)
            exit_patch = self._emit(OP_FOR_ITER, -1, line)
            self._emit(OP_STEP, None, line)
            self._emit(OP_DEFINE_VAR, (self._var_idx(node.var_name), False), line)
            for s in node.body:
                self._compile_stmt(s)
            self._emit(OP_JUMP, loop_start, line)
            end_pos = len(self.code)
            self.code[exit_patch] = (OP_FOR_ITER, end_pos)
            for p in lctx.break_patches:
                self.code[p] = (OP_JUMP, end_pos)
            self.loop_stack.pop()
            if keep_value:
                self._emit(OP_LOAD_CONST, self._add_const(None), line)
            return

        if isinstance(node, ast.IfStmt):
            end_patches = []
            for cond, body in node.branches:
                self._compile_expr(cond)
                jf = self._emit(OP_JUMP_IF_FALSE, -1, line)
                self._compile_block(body, keep_value=keep_value, line=line)
                end_patches.append(self._emit(OP_JUMP, -1, line))
                self.code[jf] = (OP_JUMP_IF_FALSE, len(self.code))
            if node.else_body:
                self._compile_block(node.else_body, keep_value=keep_value, line=line)
            elif keep_value:
                self._emit(OP_LOAD_CONST, self._add_const(None), line)
            end_pos = len(self.code)
            for p in end_patches:
                self.code[p] = (OP_JUMP, end_pos)
            return

        if isinstance(node, ast.MatchStmt):
            subj_tmp = self._new_temp("__match")
            self._compile_expr(node.subject)
            self._emit(OP_DEFINE_VAR, (subj_tmp, False), line)
            end_patches = []
            has_wildcard = False
            for pattern, body in node.cases:
                if pattern is None:
                    has_wildcard = True
                    self._compile_block(body, keep_value=keep_value, line=line)
                    end_patches.append(self._emit(OP_JUMP, -1, line))
                else:
                    self._emit(OP_LOAD_VAR, subj_tmp, line)
                    self._compile_expr(pattern)
                    self._emit(OP_VALUES_EQ, None, line)
                    jf = self._emit(OP_JUMP_IF_FALSE, -1, line)
                    self._compile_block(body, keep_value=keep_value, line=line)
                    end_patches.append(self._emit(OP_JUMP, -1, line))
                    self.code[jf] = (OP_JUMP_IF_FALSE, len(self.code))
            if keep_value and not has_wildcard:
                self._emit(OP_LOAD_CONST, self._add_const(None), line)
            end_pos = len(self.code)
            for p in end_patches:
                self.code[p] = (OP_JUMP, end_pos)
            return

        if isinstance(node, ast.TryStmt):
            catch_var_slot = self._var_idx(node.catch_var) if node.catch_var else None
            push_try_idx = self._emit(OP_PUSH_TRY, (-1, -1, catch_var_slot), line)
            tctx = _TryCtx(
                finally_body=node.finally_body,
                iter_depth=sum(1 for l in self.loop_stack if l.is_for),
                budget_depth=self.budget_depth,
            )
            self.try_stack.append(tctx)
            self._compile_block(node.try_body, keep_value=keep_value, line=line)
            self.try_stack.pop()
            self._emit(OP_POP_TRY, None, line)
            after_try_jump = self._emit(OP_JUMP, -1, line)

            catch_ip = -1
            if node.catch_body is not None:
                catch_ip = len(self.code)
                # While inside catch, if finally exists, protect catch with finally-only handler
                if node.finally_body is not None:
                    catch_try_idx = self._emit(OP_PUSH_TRY, (-1, -1, None), line)
                    self.try_stack.append(_TryCtx(finally_body=node.finally_body, iter_depth=tctx.iter_depth, budget_depth=tctx.budget_depth))
                self._compile_block(node.catch_body, keep_value=keep_value, line=line)
                if node.finally_body is not None:
                    self.try_stack.pop()
                    self._emit(OP_POP_TRY, None, line)

            finally_ip = -1
            finally_start = len(self.code)
            self.code[after_try_jump] = (OP_JUMP, finally_start)
            if node.finally_body is not None:
                finally_ip = finally_start
                if node.catch_body is not None:
                    self.code[catch_try_idx] = (OP_PUSH_TRY, (-1, finally_ip, None))
                for s in node.finally_body:
                    self._compile_stmt(s)
                self._emit(OP_END_FINALLY, None, line)

            self.code[push_try_idx] = (OP_PUSH_TRY, (catch_ip, finally_ip, catch_var_slot))
            return

        if isinstance(node, ast.BudgetStmt):
            if node.energy is not None:
                self._compile_expr(node.energy)
            else:
                self._emit(OP_LOAD_CONST, self._add_const(None), line)
            if node.steps is not None:
                self._compile_expr(node.steps)
            else:
                self._emit(OP_LOAD_CONST, self._add_const(None), line)
            self._emit(OP_ENTER_BUDGET, line, line)
            self.budget_depth += 1
            self._compile_block(node.body, keep_value=keep_value, line=line)
            self.budget_depth -= 1
            self._emit(OP_EXIT_BUDGET, None, line)
            return

        if isinstance(node, ast.MissionStmt):
            self._emit(OP_ENTER_MISSION, node.name, line)
            push_try_idx = self._emit(OP_PUSH_TRY, (-1, -1, None), line)
            self._compile_block(node.body, keep_value=keep_value, line=line)
            self._emit(OP_POP_TRY, None, line)
            self._emit(OP_EXIT_MISSION, (node.name, True), line)
            end_jump = self._emit(OP_JUMP, -1, line)
            finally_ip = len(self.code)
            self.code[push_try_idx] = (OP_PUSH_TRY, (-1, finally_ip, None))
            self._emit(OP_EXIT_MISSION, (node.name, False), line)
            self._emit(OP_END_FINALLY, None, line)
            self.code[end_jump] = (OP_JUMP, len(self.code))
            return

        if isinstance(node, ast.SendStmt):
            self._compile_expr(node.payload)
            self._compile_expr(node.channel)
            if node.priority is not None:
                self._compile_expr(node.priority)
            else:
                self._emit(OP_LOAD_CONST, self._add_const(5), line)
            if node.ttl is not None:
                self._compile_expr(node.ttl)
            else:
                self._emit(OP_LOAD_CONST, self._add_const(86400.0), line)
            self._emit(OP_SEND, line, line)
            if keep_value:
                self._emit(OP_LOAD_CONST, self._add_const(None), line)
            return

        raise MiraPGLError(f"Unsupported statement node: {type(node).__name__}", line=line)

    def _compile_expr(self, node: ast.Node):
        line = getattr(node, "line", 0)
        if isinstance(node, ast.NumberLit):
            if node.unit:
                self._emit(OP_MAKE_QTY, (node.value, node.unit), line)
            else:
                self._emit(OP_LOAD_CONST, self._add_const(node.value), line)
            return
        if isinstance(node, ast.StringLit):
            self._emit(OP_LOAD_CONST, self._add_const(node.value), line)
            return
        if isinstance(node, ast.FStringExpr):
            meta = []
            for is_expr, item, fmt_spec in node.parts:
                if is_expr:
                    self._compile_expr(item)
                    meta.append((True, fmt_spec))
                else:
                    meta.append((False, item))
            self._emit(OP_BUILD_FSTRING, meta, line)
            return
        if isinstance(node, ast.BoolLit):
            self._emit(OP_LOAD_CONST, self._add_const(node.value), line)
            return
        if isinstance(node, ast.NoneLit):
            self._emit(OP_LOAD_CONST, self._add_const(None), line)
            return
        if isinstance(node, ast.Ident):
            self._emit_load_name(node.name, line)
            return
        if isinstance(node, ast.LambdaExpr):
            self._compile_lambda(node)
            return
        if isinstance(node, ast.ListLit):
            for el in node.elements:
                self._compile_expr(el)
            self._emit(OP_BUILD_LIST, len(node.elements), line)
            return
        if isinstance(node, ast.DictLit):
            for k, v in node.pairs:
                self._compile_expr(k)
                self._compile_expr(v)
            self._emit(OP_BUILD_DICT, len(node.pairs), line)
            return
        if isinstance(node, ast.UncertainExpr):
            self._compile_expr(node.value)
            self._compile_expr(node.tolerance)
            self._emit(OP_BUILD_UNCERTAIN, None, line)
            return
        if isinstance(node, ast.ReceiveExpr):
            self._compile_expr(node.channel)
            self._emit(OP_RECEIVE, None, line)
            return
        if isinstance(node, ast.IndexExpr):
            self._compile_expr(node.target)
            self._compile_expr(node.index)
            self._emit(OP_LOAD_INDEX, None, line)
            return
        if isinstance(node, ast.SliceExpr):
            self._compile_expr(node.target)
            for part in (node.start, node.stop, node.step):
                if part is not None:
                    self._compile_expr(part)
                else:
                    self._emit(OP_LOAD_CONST, self._add_const(None), line)
            self._emit(OP_LOAD_SLICE, None, line)
            return
        if isinstance(node, ast.MemberExpr):
            self._compile_expr(node.target)
            self._emit(OP_LOAD_ATTR, node.member, line)
            return
        if isinstance(node, ast.UnaryOp):
            self._compile_expr(node.operand)
            if node.op == "-":
                self._emit(OP_NEG, None, line)
                return
            if node.op == "not":
                self._emit(OP_NOT, None, line)
                return
            raise MiraPGLError(f"Unsupported unary operator '{node.op}'", line=line)
        if isinstance(node, ast.BinaryOp):
            if node.op == "and":
                self._compile_expr(node.left)
                self._emit(OP_DUP, None, line)
                jf = self._emit(OP_JUMP_IF_FALSE, -1, line)
                self._emit(OP_POP, None, line)
                self._compile_expr(node.right)
                self.code[jf] = (OP_JUMP_IF_FALSE, len(self.code))
                return
            if node.op == "or":
                self._compile_expr(node.left)
                self._emit(OP_DUP, None, line)
                jt = self._emit(OP_JUMP_IF_TRUE, -1, line)
                self._emit(OP_POP, None, line)
                self._compile_expr(node.right)
                self.code[jt] = (OP_JUMP_IF_TRUE, len(self.code))
                return
            self._compile_expr(node.left)
            self._compile_expr(node.right)
            op_map = {
                "+": OP_ADD,
                "-": OP_SUB,
                "*": OP_MUL,
                "/": OP_DIV,
                "//": OP_FLOORDIV,
                "%": OP_MOD,
                "**": OP_POW,
                "<": OP_LT,
                ">": OP_GT,
                "<=": OP_LTE,
                ">=": OP_GTE,
                "==": OP_EQ,
                "!=": OP_NEQ,
                "in": OP_IN,
                "not in": OP_NOT_IN,
            }
            if node.op not in op_map:
                raise MiraPGLError(f"Unsupported operator '{node.op}'", line=line)
            self._emit(op_map[node.op], None, line)
            return
        if isinstance(node, ast.Call):
            self._compile_expr(node.callee)
            for arg in node.args:
                self._compile_expr(arg)
            if node.kwargs:
                kw_names = []
                for k, v in node.kwargs:
                    kw_names.append(k)
                    self._compile_expr(v)
                self._emit(OP_CALL_KW, (len(node.args), tuple(kw_names)), line)
            else:
                self._emit(OP_CALL, len(node.args), line)
            return
        raise MiraPGLError(f"Unsupported expression node: {type(node).__name__}", line=line)


class MiraPGLVM:
    """Fast flat-slot stack virtual machine with 100% Interpreter parity."""

    def __init__(
        self,
        output_fn: Optional[Callable[[str], None]] = None,
        step_limit: Optional[int] = None,
        *,
        context: Optional[ExecutionContext] = None,
        sandbox_mode: bool = False,
        base_dir: str = ".",
        trace_hook: Optional[Callable[..., None]] = None,
    ):
        if context is not None:
            self.context = context
            if output_fn is not None:
                self.context.output_fn = output_fn
            if trace_hook is not None:
                self.context.trace_hook = trace_hook
        else:
            self.context = ExecutionContext(
                output_fn=output_fn,
                sandbox_mode=sandbox_mode,
                base_dir=base_dir,
                trace_hook=trace_hook,
            )
        self.step_limit = step_limit
        self.context.call_fn = self._call_dynamic
        self.globals: Dict[str, Any] = {}
        self.const_globals: Set[str] = set()
        self._fallback_const_ids: Set[int] = set()
        self._install_builtins()

    @property
    def output_fn(self) -> Callable[[str], None]:
        return self.context.output_fn

    @output_fn.setter
    def output_fn(self, fn: Callable[[str], None]) -> None:
        self.context.output_fn = fn

    @property
    def dtn(self) -> DTNNetwork:
        return self.context.dtn

    @property
    def budget_stack(self) -> List[BudgetContext]:
        return self.context.budget_stack

    @property
    def mission_log(self) -> List[str]:
        return self.context.mission_log

    def _define_global(self, name: str, value: Any, is_const: bool = False) -> None:
        if name in self.const_globals:
            raise ContractError(f"Cannot redeclare constant '{name}'", code="PYR-ERR-0003", category="CONST")
        self.globals[name] = value
        if is_const:
            self.const_globals.add(name)

    def _mark_const(self, val: Any) -> None:
        if isinstance(val, (list, dict, MyraStructInstance)):
            if hasattr(self.context, "mark_const"):
                self.context.mark_const(val)
            else:
                self._fallback_const_ids.add(id(val))

    def _check_mutable(self, target: Any, line: int = 0) -> None:
        if isinstance(target, (list, dict, MyraStructInstance)):
            if hasattr(self.context, "check_mutable"):
                self.context.check_mutable(target)
            elif id(target) in self._fallback_const_ids:
                raise ContractError(
                    f"Line {line}: Cannot mutate constant container",
                    code="PYR-ERR-0003",
                    category="CONST",
                    line=line,
                )

    def _safe_format_value(self, val: Any, line: int = 0) -> str:
        try:
            return format_mira_value(val)
        except (ValueError, MemoryError, OverflowError) as exc:
            raise MathError(f"Value formatting error: {exc}", line=line) from exc

    def _install_builtins(self) -> None:
        def _print(*args):
            self.output_fn(" ".join(self._safe_format_value(a) for a in args))
            return None

        def _str(x):
            return self._safe_format_value(x)

        def _len(x):
            try:
                return len(x)
            except TypeError as exc:
                raise MyraTypeError(f"len() unsupported for {type(x).__name__}") from exc

        def _range(*args):
            if not (1 <= len(args) <= 3):
                raise MyraTypeError(f"range() expects 1 to 3 arguments, got {len(args)}")
            int_args = []
            for a in args:
                if isinstance(a, bool) or not isinstance(a, int):
                    raise MyraTypeError(f"range() expects integer arguments, got {type(a).__name__}")
                int_args.append(a)
            if len(int_args) == 3 and int_args[2] == 0:
                raise MathError("range() step argument must not be zero")
            try:
                r = range(*int_args)
                if len(r) > 10_000_000:
                    raise MemoryError("range() exceeds maximum allowed length (10,000,000)")
                return list(r)
            except (MemoryError, OverflowError) as exc:
                raise MathError(f"range() size too large: {exc}") from exc

        def _abs(x):
            if isinstance(x, TMRValue):
                x = x.scrub()
            if isinstance(x, Quantity):
                return Quantity(abs(x.si_value), x.dim, x.display_unit)
            if isinstance(x, bool) or not isinstance(x, (int, float)):
                raise MyraTypeError(f"abs() expects a number or Quantity, got {type(x).__name__}")
            return abs(x)

        def _round(x, digits=2):
            if isinstance(digits, bool) or not isinstance(digits, int):
                try:
                    d = int(digits)
                except Exception as exc:
                    raise MyraTypeError("round() digits must be an integer") from exc
            else:
                d = digits
            if isinstance(x, TMRValue):
                x = x.scrub()
            if isinstance(x, Quantity):
                return x.rounded(d)
            if isinstance(x, bool) or not isinstance(x, (int, float)):
                raise MyraTypeError(f"round() expects a number or Quantity, got {type(x).__name__}")
            val = round(x, d)
            return int(val) if d == 0 else val

        def _int(x):
            if isinstance(x, TMRValue):
                x = x.scrub()
            if isinstance(x, Quantity):
                return int(x.number)
            try:
                return int(x)
            except (ValueError, TypeError) as exc:
                raise MyraTypeError(f"Cannot convert {x!r} to int") from exc

        def _float(x):
            if isinstance(x, TMRValue):
                x = x.scrub()
            if isinstance(x, Quantity):
                return float(x.number)
            try:
                return float(x)
            except (ValueError, TypeError) as exc:
                raise MyraTypeError(f"Cannot convert {x!r} to float") from exc

        def _append(lst, item):
            if not isinstance(lst, list):
                raise MyraTypeError(f"append() expects a list, got {type(lst).__name__}")
            self._check_mutable(lst)
            lst.append(item)
            return lst

        def _tmr(val, label=""):
            return TMRValue(val, label=str(label))

        def _inject_fault(tmr_obj, slot, bad_value):
            if not isinstance(tmr_obj, TMRValue):
                raise MyraTypeError("inject_fault() expects a TMR value")
            if isinstance(slot, bool) or not isinstance(slot, int):
                raise MyraTypeError("inject_fault() slot must be an integer 0, 1, or 2")
            tmr_obj.inject_fault(slot, bad_value)
            return tmr_obj

        def _read(val):
            return val.scrub() if isinstance(val, TMRValue) else val

        def _uncertain(val, tol):
            return UncertainValue(val, tol)

        def _link_delay(channel, delay):
            if isinstance(delay, Quantity):
                if delay.dim != (0, 1, 0, 0, 0):
                    raise UnitError(f"link_delay expects a time unit, got {format_dim(delay.dim)}")
                secs = delay.si_value
            elif isinstance(delay, (int, float)) and not isinstance(delay, bool):
                secs = float(delay)
            else:
                raise MyraTypeError("link_delay expects a time Quantity or number")
            self.dtn.configure_delay(str(channel), secs)
            return None

        def _advance_clock(duration):
            if isinstance(duration, Quantity):
                if duration.dim != (0, 1, 0, 0, 0):
                    raise UnitError(f"advance_clock expects a time unit, got {format_dim(duration.dim)}")
                secs = duration.si_value
            elif isinstance(duration, (int, float)) and not isinstance(duration, bool):
                secs = float(duration)
            else:
                raise MyraTypeError("advance_clock expects a time Quantity or number")
            self.dtn.advance(secs)
            return Quantity(self.dtn.clock_s, (0, 1, 0, 0, 0), "s")

        def _clock():
            return Quantity(self.dtn.clock_s, (0, 1, 0, 0, 0), "s")

        def _spend(energy):
            if not self.budget_stack:
                return None
            if isinstance(energy, Quantity):
                if energy.dim != (2, -2, 1, 0, 0):
                    raise UnitError(f"spend() expects an energy unit (J, kJ, Wh), got {format_dim(energy.dim)}")
                j = energy.si_value
            elif isinstance(energy, (int, float)) and not isinstance(energy, bool):
                j = float(energy)
            else:
                raise MyraTypeError("spend() expects an energy Quantity or number")
            self.budget_stack[-1].consume_step(j)
            return None

        core = {
            "print": _print,
            "show": _print,
            "len": _len,
            "range": _range,
            "str": _str,
            "int": _int,
            "float": _float,
            "abs": _abs,
            "round": _round,
            "append": _append,
            "tmr": _tmr,
            "inject_fault": _inject_fault,
            "read": _read,
            "uncertain": _uncertain,
            "link_delay": _link_delay,
            "advance_clock": _advance_clock,
            "clock": _clock,
            "spend": _spend,
            "pending_bundles": lambda ch: len(self.dtn.channels.get(str(ch), [])),
            "dropped_bundles": lambda: self.dtn.dropped_expired,
        }
        for k, v in core.items():
            self._define_global(k, v, is_const=True)
        install_stdlib(self._define_global, context=self.context, call_fn=self._call_dynamic)

    def _call_dynamic(self, callee: Any, args: List[Any], kwargs: Dict[str, Any]) -> Any:
        if type(callee) is VMFunction:
            return self._exec_fn_sync(callee, args, kwargs, line=0)
        if isinstance(callee, MyraStructDef):
            return callee.instantiate(args, kwargs, line=0)
        if callable(callee):
            try:
                return callee(*args, **kwargs)
            except MiraPGLError:
                raise
            except (TypeError, ValueError) as exc:
                raise MyraTypeError(f"Invalid call arguments: {exc}") from exc
            except ZeroDivisionError as exc:
                raise MathError("Division by zero in call") from exc
            except (IndexError, KeyError) as exc:
                raise BoundsError(f"Bounds error in call: {exc}") from exc
        raise MyraTypeError(f"Object {callee!r} is not callable")

    def _bind_fn_args(self, fn: VMFunction, args: List[Any], kwargs: Dict[str, Any], line: int) -> List[Any]:
        fn_chunk = fn.chunk
        expected = len(fn_chunk.params)
        if fn_chunk.is_lambda:
            if kwargs:
                raise MyraTypeError(f"Line {line}: Lambda does not accept keyword arguments", line=line)
            if len(args) != expected:
                raise MyraTypeError(
                    f"Line {line}: Lambda expects {expected} args, got {len(args)}",
                    code="PYR-ERR-0005",
                    category="ARITY",
                    line=line,
                )
            new_slots = [_UNSET] * len(fn_chunk.var_names)
            for i, a in enumerate(args):
                new_slots[i] = a
            return new_slots

        if not kwargs and len(args) != expected:
            raise MyraTypeError(
                f"Line {line}: '{fn_chunk.name}' expects {expected} args, got {len(args)}",
                code="PYR-ERR-0005",
                category="ARITY",
                line=line,
            )
        if len(args) > expected:
            raise MyraTypeError(
                f"Line {line}: '{fn_chunk.name}' expects {expected} args, got {len(args)}",
                code="PYR-ERR-0005",
                category="ARITY",
                line=line,
            )
        bound: Dict[str, Any] = {}
        for p, a in zip(fn_chunk.params, args):
            bound[p] = a
        for k, v in kwargs.items():
            if k not in fn_chunk.params:
                raise MyraTypeError(f"Line {line}: '{fn_chunk.name}' got unexpected keyword argument '{k}'", line=line)
            if k in bound:
                raise MyraTypeError(f"Line {line}: '{fn_chunk.name}' got multiple values for argument '{k}'", line=line)
            bound[k] = v
        if len(bound) != expected:
            missing = [p for p in fn_chunk.params if p not in bound]
            raise MyraTypeError(
                f"Line {line}: '{fn_chunk.name}' missing required argument(s): {', '.join(missing)}",
                code="PYR-ERR-0005",
                category="ARITY",
                line=line,
            )
        new_slots = [_UNSET] * len(fn_chunk.var_names)
        for i, p in enumerate(fn_chunk.params):
            new_slots[i] = bound[p]
        return new_slots

    def _exec_fn_sync(self, fn: VMFunction, args: List[Any], kwargs: Dict[str, Any], line: int) -> Any:
        new_slots = self._bind_fn_args(fn, args, kwargs, line)
        return self._execute_frame(
            fn.chunk,
            initial_slots=new_slots,
            initial_upvalues=fn.upvalues,
            is_root=False,
            mod_scope=fn.mod_scope,
        )

    def run_source(self, source: str, file_path: str = "<input>") -> Any:
        self.context.set_source(source, file_path=file_path)
        try:
            program = Parser(Lexer(source).tokenize(), source=source).parse()
            emit_trace = self.context.trace_hook is not None
            chunk = BytecodeCompiler(emit_trace=emit_trace).compile_program(program)
        except MiraPGLError as err:
            raise self.context.enrich_error(err)
        except RecursionError as exc:
            raise self.context.enrich_error(MathError(f"Maximum recursion depth exceeded: {exc}")) from exc
        except (MemoryError, OverflowError, ValueError) as exc:
            raise self.context.enrich_error(MathError(f"Compile/runtime limit error: {exc}")) from exc
        with active_custom_units(self.context.custom_units):
            try:
                return self.execute(chunk)
            except MiraPGLError as err:
                raise self.context.enrich_error(err)
            except RecursionError as exc:
                raise self.context.enrich_error(MathError(f"Maximum recursion depth exceeded: {exc}")) from exc
            except (MemoryError, OverflowError, ValueError) as exc:
                raise self.context.enrich_error(MathError(f"Runtime limit error: {exc}")) from exc
            finally:
                self.budget_stack.clear()
                self._fallback_const_ids.clear()

    def _run_module_source(self, source: str, file_path: str) -> Dict[str, Any]:
        self.context.set_source(source, file_path=file_path)
        program = Parser(Lexer(source).tokenize(), source=source).parse()
        chunk = BytecodeCompiler(emit_trace=self.context.trace_hook is not None).compile_program(program)
        mod_slots = [_UNSET] * len(chunk.var_names)
        self._execute_frame(chunk, initial_slots=mod_slots, is_root=True)
        exports: Dict[str, Any] = {}
        for idx, name in enumerate(chunk.var_names):
            if mod_slots[idx] is not _UNSET and not name.startswith("__"):
                exports[name] = mod_slots[idx]
        return exports

    def execute(self, chunk: CompiledChunk) -> Any:
        return self._execute_frame(chunk)

    def _truthy(self, val: Any) -> bool:
        if isinstance(val, TMRValue):
            val = val.scrub()
        return bool(val)

    def _values_equal(self, a: Any, b: Any) -> bool:
        if isinstance(a, TMRValue):
            a = a.scrub()
        if isinstance(b, TMRValue):
            b = b.scrub()
        if isinstance(a, Quantity) and isinstance(b, Quantity):
            return a.dim == b.dim and abs(a.si_value - b.si_value) <= 1e-9 * max(1.0, abs(a.si_value), abs(b.si_value))
        return a == b

    def _eval_binary(self, left: Any, op: str, right: Any, line: int) -> Any:
        if isinstance(left, TMRValue):
            left = left.scrub()
        if isinstance(right, TMRValue):
            right = right.scrub()

        if isinstance(left, UncertainValue) or isinstance(right, UncertainValue):
            if op == "+":
                return left + right
            if op == "-":
                return left - right
            if op == "*":
                if isinstance(left, (str, list)) and isinstance(right, int) and not isinstance(right, bool):
                    if right > 0 and len(left) * right > 10_000_000:
                        raise BudgetError(f"Line {line}: Sequence repetition size exceeds limit (10,000,000)", line=line)
                elif isinstance(right, (str, list)) and isinstance(left, int) and not isinstance(left, bool):
                    if left > 0 and len(right) * left > 10_000_000:
                        raise BudgetError(f"Line {line}: Sequence repetition size exceeds limit (10,000,000)", line=line)
                return left * right
            if op == "/":
                return left / right
            if op == "==":
                return left == right
            if op == "!=":
                return not (left == right)
            raise MyraTypeError(f"Line {line}: Unsupported operator '{op}' for UncertainValue", line=line)

        if isinstance(left, Quantity) or isinstance(right, Quantity):
            if op in ("+", "-"):
                if not (isinstance(left, Quantity) and isinstance(right, Quantity)):
                    raise UnitError(f"Line {line}: Cannot '{op}' a physical unit with a bare number", line=line)
                require_same_dim(left, right, op)
                val = left.si_value + right.si_value if op == "+" else left.si_value - right.si_value
                return Quantity(val, left.dim, left.display_unit)
            if op == "*":
                if isinstance(left, Quantity) and isinstance(right, Quantity):
                    return Quantity(left.si_value * right.si_value, dim_add(left.dim, right.dim))
                if isinstance(left, Quantity) and isinstance(right, (int, float)) and not isinstance(right, bool):
                    return Quantity(left.si_value * right, left.dim, left.display_unit)
                if isinstance(right, Quantity) and isinstance(left, (int, float)) and not isinstance(left, bool):
                    return Quantity(left * right.si_value, right.dim, right.display_unit)
                raise MyraTypeError(f"Line {line}: Cannot multiply Quantity with {type(right).__name__}", line=line)
            if op == "/":
                if isinstance(left, Quantity) and isinstance(right, Quantity):
                    if right.si_value == 0:
                        raise MathError(f"Line {line}: Division by zero quantity", line=line)
                    return Quantity(left.si_value / right.si_value, dim_sub(left.dim, right.dim))
                if isinstance(left, Quantity) and isinstance(right, (int, float)) and not isinstance(right, bool):
                    if right == 0:
                        raise MathError(f"Line {line}: Division by zero", line=line)
                    return Quantity(left.si_value / right, left.dim, left.display_unit)
                if isinstance(right, Quantity) and isinstance(left, (int, float)) and not isinstance(left, bool):
                    if right.si_value == 0:
                        raise MathError(f"Line {line}: Division by zero quantity", line=line)
                    return Quantity(left / right.si_value, dim_sub(DIM_NONE, right.dim))
                raise MyraTypeError(f"Line {line}: Cannot divide Quantity with {type(right).__name__}", line=line)
            if op == "//":
                if isinstance(left, Quantity):
                    return left // right
                raise UnitError(f"Line {line}: Cannot floor-divide bare number by Quantity", line=line)
            if op == "**":
                if isinstance(left, Quantity):
                    return left ** right
                raise UnitError(f"Line {line}: Exponent cannot be a Quantity", line=line)
            if op in ("==", "!=", "<", ">", "<=", ">="):
                if not (isinstance(left, Quantity) and isinstance(right, Quantity)):
                    if op == "==":
                        return False
                    if op == "!=":
                        return True
                    raise UnitError(f"Line {line}: Cannot compare physical unit with bare number", line=line)
                require_same_dim(left, right, op)
                a, b = left.si_value, right.si_value
                if op == "==":
                    return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))
                if op == "!=":
                    return abs(a - b) > 1e-9 * max(1.0, abs(a), abs(b))
                if op == "<":
                    return a < b
                if op == ">":
                    return a > b
                if op == "<=":
                    return a <= b
                if op == ">=":
                    return a >= b
            raise MyraTypeError(f"Line {line}: Unsupported operator '{op}' for quantities", line=line)

        try:
            if op == "+":
                if isinstance(left, bool) or isinstance(right, bool):
                    raise MyraTypeError(f"Line {line}: Cannot '+' with bool", line=line)
                if isinstance(left, (str, list)) and isinstance(right, (str, list)):
                    if len(left) + len(right) > 10_000_000:
                        raise BudgetError(f"Line {line}: Sequence concatenation size exceeds limit (10,000,000)", line=line)
                return left + right
            if op == "-":
                if isinstance(left, bool) or isinstance(right, bool):
                    raise MyraTypeError(f"Line {line}: Cannot '-' with bool", line=line)
                return left - right
            if op == "*":
                if isinstance(left, (str, list)) and isinstance(right, int) and not isinstance(right, bool):
                    if right > 0 and len(left) * right > 10_000_000:
                        raise BudgetError(f"Line {line}: Sequence repetition size exceeds limit (10,000,000)", line=line)
                elif isinstance(right, (str, list)) and isinstance(left, int) and not isinstance(left, bool):
                    if left > 0 and len(right) * left > 10_000_000:
                        raise BudgetError(f"Line {line}: Sequence repetition size exceeds limit (10,000,000)", line=line)
                return left * right
            if op == "/":
                if right == 0:
                    raise MathError(f"Line {line}: Division by zero", line=line)
                return left / right
            if op == "//":
                if right == 0:
                    raise MathError(f"Line {line}: Floor division by zero", line=line)
                return left // right
            if op == "%":
                if isinstance(left, str):
                    return format_percent(left, right)
                if right == 0:
                    raise MathError(f"Line {line}: Modulo by zero", line=line)
                return left % right
            if op == "**":
                if left == 0 and isinstance(right, (int, float)) and right < 0:
                    raise MathError(f"Line {line}: Zero cannot be raised to negative power", line=line)
                if (
                    isinstance(left, int)
                    and not isinstance(left, bool)
                    and isinstance(right, int)
                    and not isinstance(right, bool)
                    and abs(left) >= 2
                    and right > 100_000
                ):
                    raise MathError(f"Line {line}: Exponent {right} too large for integer power", line=line)
                return left ** right
            if op == "==":
                return left == right
            if op == "!=":
                return left != right
            if op == "<":
                return left < right
            if op == ">":
                return left > right
            if op == "<=":
                return left <= right
            if op == ">=":
                return left >= right
        except MiraPGLError:
            raise
        except ZeroDivisionError as exc:
            raise MathError(f"Line {line}: Division by zero", line=line) from exc
        except (OverflowError, ValueError, MemoryError) as exc:
            raise MathError(f"Line {line}: Math error for '{op}': {exc}", line=line) from exc
        except TypeError as exc:
            raise MyraTypeError(
                f"Line {line}: Type mismatch for '{op}': {type(left).__name__} and {type(right).__name__}",
                line=line,
            ) from exc

        raise MiraPGLError(f"Line {line}: Unknown operator '{op}'", line=line)

    def _eval_attr(self, target: Any, member: str, line: int) -> Any:
        if isinstance(target, Quantity):
            if member == "to":
                return lambda unit: target.to(str(unit), custom_units=self.context.custom_units)
            if member == "si":
                return target.si_value
            if member == "value":
                return target.number
            if member == "unit":
                return target.display_unit or format_dim(target.dim)
        if isinstance(target, TMRValue):
            if member in ("read", "scrub"):
                return target.scrub
            if member == "healed":
                return target.healed_count
            if member == "write":
                return target.write
            if member == "replicas":
                return list(target.replicas)
        if isinstance(target, UncertainValue):
            if member == "value":
                return target.value
            if member == "tol":
                return target.tolerance
            if member == "min":
                return target.min
            if member == "max":
                return target.max
            if member == "within":
                return target.within
        if isinstance(target, ResultValue):
            if member == "is_ok":
                return target.is_ok
            if member == "is_err":
                return target.is_err
            if member == "value":
                return target.payload
            if member == "error":
                return target.error
            if member == "unwrap_or":
                return target.unwrap_or
        if isinstance(target, MyraErrorValue):
            if member in ("message", "code", "category", "line", "col", "hint"):
                return getattr(target, member)
        if isinstance(target, MyraStructInstance):
            return target.get_field(member, line=line)
        if isinstance(target, dict):
            if member in target:
                return target[member]
            raise BoundsError(f"Line {line}: Key/member '{member}' not found in dict", line=line)
        raise MyraTypeError(f"Line {line}: Object {target!r} has no member '{member}'", line=line)

    def _execute_frame(
        self,
        chunk: CompiledChunk,
        *,
        initial_slots: Optional[List[Any]] = None,
        initial_upvalues: Optional[List[Tuple[List[Any], Set[int], int]]] = None,
        is_root: Optional[bool] = None,
        mod_scope: Any = None,
    ) -> Any:
        code = chunk.code
        consts = chunk.consts
        var_names = chunk.var_names
        lines = chunk.lines
        slots = initial_slots if initial_slots is not None else [_UNSET] * len(var_names)
        const_slots: Set[int] = set()
        upvalues: List[Tuple[List[Any], Set[int], int]] = initial_upvalues or []
        iter_stack: List[Any] = []
        # try_stack entries: (catch_ip, finally_ip, catch_var_slot, stack_depth, iter_depth, budget_depth)
        try_stack: List[Tuple[int, int, Optional[int], int, int, int]] = []
        pending_exc: Optional[MiraPGLError] = None

        if is_root is None:
            is_root = initial_slots is None
        if mod_scope is not None:
            root_var_map, root_slots, root_const_slots, imported_globals = mod_scope
        elif is_root:
            root_var_map = {n: i for i, n in enumerate(var_names)}
            root_slots = slots
            root_const_slots = const_slots
            imported_globals = {}
            mod_scope = (root_var_map, root_slots, root_const_slots, imported_globals)
        else:
            root_var_map = {}
            root_slots = None
            root_const_slots = set()
            imported_globals = {}
            mod_scope = (root_var_map, root_slots, root_const_slots, imported_globals)

        # call_stack entries: (code, consts, var_names, lines, slots, const_slots, upvalues, ip, iter_stack, try_stack, pending_exc, mod_scope)
        call_stack: List[Tuple[Any, ...]] = []

        builtins = self.globals
        stack: List[Any] = []
        ip = 0
        steps = 0
        limit = self.step_limit
        push = stack.append
        pop = stack.pop

        while True:
            if limit is not None:
                steps += 1
                if steps > limit:
                    raise BudgetError("VM compute step budget exhausted")

            op, arg = code[ip]
            cur_line = lines[ip] if ip < len(lines) else 0
            ip += 1

            try:
              try:
                if op == OP_LOAD_CONST:
                    push(consts[arg])
                elif op == OP_MAKE_QTY:
                    num_val, unit_str = arg
                    push(Quantity.from_unit(num_val, unit_str, custom_units=self.context.custom_units))
                elif op == OP_LOAD_VAR:
                    val = slots[arg]
                    if val is _UNSET:
                        raise MiraPGLError(
                            f"Undefined identifier: '{var_names[arg]}'",
                            code="PYR-ERR-0004",
                            category="SCOPE",
                            line=cur_line,
                        )
                    push(val)
                elif op == OP_DEFINE_VAR:
                    slot_idx, is_const = arg
                    val = pop()
                    if slot_idx in const_slots:
                        raise ContractError(
                            f"Cannot redeclare constant '{var_names[slot_idx]}'",
                            code="PYR-ERR-0003",
                            category="CONST",
                            line=cur_line,
                        )
                    slots[slot_idx] = val
                    if is_const:
                        const_slots.add(slot_idx)
                        self._mark_const(val)
                elif op == OP_STORE_VAR:
                    if arg in const_slots:
                        raise ContractError(
                            f"Cannot reassign constant '{var_names[arg]}'",
                            code="PYR-ERR-0003",
                            category="CONST",
                            line=cur_line,
                        )
                    if slots[arg] is _UNSET:
                        raise MiraPGLError(
                            f"Cannot assign to undefined variable '{var_names[arg]}'",
                            code="PYR-ERR-0004",
                            category="SCOPE",
                            line=cur_line,
                        )
                    slots[arg] = pop()
                elif op == OP_LOAD_UPVALUE:
                    owner_slots, _owner_consts, owner_idx = upvalues[arg]
                    val = owner_slots[owner_idx]
                    if val is _UNSET:
                        raise MiraPGLError("Undefined identifier in closure", code="PYR-ERR-0004", category="SCOPE", line=cur_line)
                    push(val)
                elif op == OP_STORE_UPVALUE:
                    owner_slots, owner_consts, owner_idx = upvalues[arg]
                    if owner_idx in owner_consts:
                        raise ContractError("Cannot reassign constant variable", code="PYR-ERR-0003", category="CONST", line=cur_line)
                    if owner_slots[owner_idx] is _UNSET:
                        raise MiraPGLError("Cannot assign to undefined variable", code="PYR-ERR-0004", category="SCOPE", line=cur_line)
                    owner_slots[owner_idx] = pop()
                elif op == OP_LOAD_GLOBAL:
                    if root_slots is not None and arg in root_var_map and root_slots[root_var_map[arg]] is not _UNSET:
                        push(root_slots[root_var_map[arg]])
                    elif arg in imported_globals:
                        push(imported_globals[arg])
                    elif arg in builtins:
                        push(builtins[arg])
                    else:
                        raise MiraPGLError(
                            f"Undefined identifier: '{arg}'",
                            code="PYR-ERR-0004",
                            category="SCOPE",
                            line=cur_line,
                        )
                elif op == OP_STORE_GLOBAL:
                    val = pop()
                    if root_slots is not None and arg in root_var_map:
                        ridx = root_var_map[arg]
                        if ridx in root_const_slots:
                            raise ContractError(f"Cannot reassign constant '{arg}'", code="PYR-ERR-0003", category="CONST", line=cur_line)
                        if root_slots[ridx] is _UNSET:
                            raise MiraPGLError(f"Cannot assign to undefined variable '{arg}'", code="PYR-ERR-0004", category="SCOPE", line=cur_line)
                        root_slots[ridx] = val
                    elif arg in imported_globals:
                        imported_globals[arg] = val
                    elif arg in self.const_globals:
                        raise ContractError(f"Cannot reassign constant '{arg}'", code="PYR-ERR-0003", category="CONST", line=cur_line)
                    elif arg in builtins:
                        builtins[arg] = val
                    else:
                        raise MiraPGLError(f"Cannot assign to undefined variable '{arg}'", code="PYR-ERR-0004", category="SCOPE", line=cur_line)
                elif op == OP_ADD:
                    b = pop(); a = pop()
                    if type(a) is int and type(b) is int:
                        push(a + b)
                    else:
                        push(self._eval_binary(a, "+", b, cur_line))
                elif op == OP_SUB:
                    b = pop(); a = pop()
                    if type(a) is int and type(b) is int:
                        push(a - b)
                    else:
                        push(self._eval_binary(a, "-", b, cur_line))
                elif op == OP_MUL:
                    b = pop(); a = pop()
                    if type(a) is int and type(b) is int:
                        push(a * b)
                    else:
                        push(self._eval_binary(a, "*", b, cur_line))
                elif op == OP_DIV:
                    b = pop(); a = pop()
                    push(self._eval_binary(a, "/", b, cur_line))
                elif op == OP_FLOORDIV:
                    b = pop(); a = pop()
                    push(self._eval_binary(a, "//", b, cur_line))
                elif op == OP_MOD:
                    b = pop(); a = pop()
                    push(self._eval_binary(a, "%", b, cur_line))
                elif op == OP_POW:
                    b = pop(); a = pop()
                    push(self._eval_binary(a, "**", b, cur_line))
                elif op == OP_NEG:
                    a = pop()
                    if isinstance(a, TMRValue):
                        a = a.scrub()
                    if isinstance(a, (Quantity, UncertainValue)):
                        push(-a)
                    elif isinstance(a, bool) or not isinstance(a, (int, float)):
                        raise MyraTypeError(f"Line {cur_line}: Unary '-' not supported for {type(a).__name__}", line=cur_line)
                    else:
                        push(-a)
                elif op == OP_NOT:
                    push(not self._truthy(pop()))
                elif op == OP_AND:
                    b = pop(); a = pop()
                    push(b if self._truthy(a) else a)
                elif op == OP_OR:
                    b = pop(); a = pop()
                    push(a if self._truthy(a) else b)
                elif op in (OP_IN, OP_NOT_IN):
                    b = pop(); a = pop()
                    if isinstance(a, TMRValue):
                        a = a.scrub()
                    if isinstance(b, TMRValue):
                        b = b.scrub()
                    if not isinstance(b, (list, tuple, str, dict)):
                        raise MyraTypeError(
                            f"Line {cur_line}: Right operand of '{'not in' if op == OP_NOT_IN else 'in'}' must be list, dict, or string, got {type(b).__name__}",
                            line=cur_line,
                        )
                    if isinstance(b, str) and not isinstance(a, str):
                        raise MyraTypeError(
                            f"Line {cur_line}: 'in <string>' requires string left operand, got {type(a).__name__}",
                            line=cur_line,
                        )
                    try:
                        found = a in b
                    except TypeError as exc:
                        raise MyraTypeError(f"Line {cur_line}: Unhashable lookup: {exc}", line=cur_line) from exc
                    push((not found) if op == OP_NOT_IN else found)
                elif op == OP_LT:
                    b = pop(); a = pop()
                    if type(a) is int and type(b) is int:
                        push(a < b)
                    else:
                        push(self._eval_binary(a, "<", b, cur_line))
                elif op == OP_GT:
                    b = pop(); a = pop()
                    if type(a) is int and type(b) is int:
                        push(a > b)
                    else:
                        push(self._eval_binary(a, ">", b, cur_line))
                elif op == OP_LTE:
                    b = pop(); a = pop()
                    if type(a) is int and type(b) is int:
                        push(a <= b)
                    else:
                        push(self._eval_binary(a, "<=", b, cur_line))
                elif op == OP_GTE:
                    b = pop(); a = pop()
                    if type(a) is int and type(b) is int:
                        push(a >= b)
                    else:
                        push(self._eval_binary(a, ">=", b, cur_line))
                elif op == OP_EQ:
                    b = pop(); a = pop()
                    push(self._eval_binary(a, "==", b, cur_line))
                elif op == OP_NEQ:
                    b = pop(); a = pop()
                    push(self._eval_binary(a, "!=", b, cur_line))
                elif op == OP_VALUES_EQ:
                    b = pop(); a = pop()
                    push(self._values_equal(a, b))
                elif op == OP_BUILD_LIST:
                    if arg == 0:
                        push([])
                    else:
                        items = stack[-arg:]
                        del stack[-arg:]
                        push(items)
                elif op == OP_BUILD_DICT:
                    d = {}
                    if arg:
                        pairs = stack[-(arg * 2):]
                        del stack[-(arg * 2):]
                        try:
                            for i in range(0, len(pairs), 2):
                                d[pairs[i]] = pairs[i + 1]
                        except TypeError as exc:
                            raise MyraTypeError(f"Line {cur_line}: Unhashable dict key: {exc}", line=cur_line) from exc
                    push(d)
                elif op == OP_BUILD_UNCERTAIN:
                    tol = pop(); val = pop()
                    push(UncertainValue(val, tol))
                elif op == OP_BUILD_FSTRING:
                    expr_count = sum(1 for is_e, _ in arg if is_e)
                    vals = stack[-expr_count:] if expr_count else []
                    if expr_count:
                        del stack[-expr_count:]
                    vi = 0
                    out_parts: List[str] = []
                    padding = 0
                    for is_e, info in arg:
                        if not is_e:
                            out_parts.append(info)
                        else:
                            val = vals[vi]
                            vi += 1
                            if isinstance(val, TMRValue):
                                val = val.scrub()
                            if info:
                                padding = add_padding(padding, info, f"Line {cur_line}: f-string")
                                if isinstance(val, Quantity):
                                    try:
                                        num_str = format(val.number, info)
                                    except (ValueError, TypeError) as exc:
                                        raise MyraTypeError(f"Line {cur_line}: Invalid f-string format '{info}': {exc}", line=cur_line) from exc
                                    unit_lbl = val.display_unit or format_dim(val.dim)
                                    if unit_lbl == "mps":
                                        unit_lbl = "m/s"
                                    elif unit_lbl == "mps2":
                                        unit_lbl = "m/s2"
                                    elif unit_lbl == "kmh":
                                        unit_lbl = "km/h"
                                    out_parts.append(f"{num_str} {unit_lbl}".strip())
                                else:
                                    try:
                                        out_parts.append(format(val, info))
                                    except (ValueError, TypeError) as exc:
                                        raise MyraTypeError(f"Line {cur_line}: Invalid f-string format '{info}': {exc}", line=cur_line) from exc
                            else:
                                out_parts.append(self._safe_format_value(val, cur_line))
                    push("".join(out_parts))
                elif op == OP_LOAD_INDEX:
                    idx = pop(); target = pop()
                    if isinstance(target, (list, tuple, str)):
                        if isinstance(idx, bool) or not isinstance(idx, int):
                            raise MyraTypeError(f"Line {cur_line}: Index must be integer, got {type(idx).__name__}", line=cur_line)
                        try:
                            push(target[idx])
                        except IndexError as exc:
                            raise BoundsError(f"Line {cur_line}: Index {idx} out of range for length {len(target)}", line=cur_line) from exc
                    elif isinstance(target, dict):
                        try:
                            if idx not in target:
                                raise BoundsError(f"Line {cur_line}: Key {idx!r} not found in dict", line=cur_line)
                            push(target[idx])
                        except TypeError as exc:
                            raise MyraTypeError(f"Line {cur_line}: Unhashable dict key: {exc}", line=cur_line) from exc
                    else:
                        raise MyraTypeError(f"Line {cur_line}: Object of type {type(target).__name__} is not subscriptable", line=cur_line)
                elif op == OP_STORE_INDEX:
                    val = pop(); idx = pop(); target = pop()
                    self._check_mutable(target, cur_line)
                    if arg is not None:
                        is_user_local = any(lname == arg for lname in var_names)
                        is_user_root = (
                            arg in root_var_map
                            and root_slots is not None
                            and root_slots[root_var_map[arg]] is not _UNSET
                        )
                        if not is_user_local and not is_user_root and arg in self.const_globals:
                            raise ContractError(f"Line {cur_line}: Cannot mutate constant '{arg}'", code="PYR-ERR-0003", category="CONST", line=cur_line)
                        if is_user_root and root_var_map[arg] in root_const_slots:
                            raise ContractError(f"Line {cur_line}: Cannot mutate constant '{arg}'", code="PYR-ERR-0003", category="CONST", line=cur_line)
                        for lidx, lname in enumerate(var_names):
                            if lname == arg and lidx in const_slots:
                                raise ContractError(f"Line {cur_line}: Cannot mutate constant '{arg}'", code="PYR-ERR-0003", category="CONST", line=cur_line)
                    if isinstance(target, list):
                        if isinstance(idx, bool) or not isinstance(idx, int):
                            raise MyraTypeError(f"Line {cur_line}: List index must be int, got {type(idx).__name__}", line=cur_line)
                        try:
                            target[idx] = val
                        except IndexError as exc:
                            raise BoundsError(f"Line {cur_line}: List assignment index {idx} out of range", line=cur_line) from exc
                    elif isinstance(target, dict):
                        try:
                            target[idx] = val
                        except TypeError as exc:
                            raise MyraTypeError(f"Line {cur_line}: Unhashable dict key: {exc}", line=cur_line) from exc
                    else:
                        raise MyraTypeError(f"Line {cur_line}: Object of type {type(target).__name__} does not support item assignment", line=cur_line)
                elif op == OP_LOAD_SLICE:
                    step = pop(); stop = pop(); start = pop(); target = pop()
                    if not isinstance(target, (list, tuple, str)):
                        raise MyraTypeError(f"Line {cur_line}: Cannot slice object of type {type(target).__name__}", line=cur_line)
                    for label, sval in (("start", start), ("stop", stop), ("step", step)):
                        if sval is not None and (isinstance(sval, bool) or not isinstance(sval, int)):
                            raise MyraTypeError(f"Line {cur_line}: Slice {label} must be integer, got {type(sval).__name__}", line=cur_line)
                    if step == 0:
                        raise MathError(f"Line {cur_line}: Slice step cannot be zero", line=cur_line)
                    push(target[slice(start, stop, step)])
                elif op == OP_LOAD_ATTR:
                    target = pop()
                    push(self._eval_attr(target, arg, cur_line))
                elif op == OP_STORE_ATTR:
                    val = pop(); target = pop()
                    self._check_mutable(target, cur_line)
                    if isinstance(target, MyraStructInstance):
                        target.set_field(arg, val, line=cur_line)
                    elif isinstance(target, dict):
                        target[arg] = val
                    else:
                        raise MyraTypeError(f"Line {cur_line}: Cannot assign attribute '{arg}' on {type(target).__name__}", line=cur_line)
                elif op == OP_GET_ITER:
                    iterable = pop()
                    if not isinstance(iterable, (list, tuple, str, dict)):
                        raise MyraTypeError(f"Line {cur_line}: Cannot iterate over {type(iterable).__name__}", line=cur_line)
                    iter_stack.append(iter(iterable))
                elif op == OP_FOR_ITER:
                    try:
                        push(next(iter_stack[-1]))
                    except StopIteration:
                        iter_stack.pop()
                        ip = arg
                elif op == OP_POP_ITER:
                    if iter_stack:
                        iter_stack.pop()
                elif op == OP_DUP:
                    push(stack[-1])
                elif op == OP_JUMP:
                    ip = arg
                elif op == OP_JUMP_IF_FALSE:
                    if not self._truthy(pop()):
                        ip = arg
                elif op == OP_JUMP_IF_TRUE:
                    if self._truthy(pop()):
                        ip = arg
                elif op == OP_MAKE_FN:
                    fn_chunk: CompiledChunk = consts[arg]
                    captured = [
                        (slots, const_slots, idx) if is_local else upvalues[idx]
                        for is_local, idx in fn_chunk.upvalue_defs
                    ]
                    push(VMFunction(fn_chunk, captured, mod_scope=mod_scope))
                elif op == OP_MAKE_STRUCT:
                    sname, raw_specs = arg
                    def_count = sum(1 for _, _, has_d in raw_specs if has_d)
                    def_vals = stack[-def_count:] if def_count else []
                    if def_count:
                        del stack[-def_count:]
                    di = 0
                    field_specs = []
                    for fname, thint, has_d in raw_specs:
                        if has_d:
                            field_specs.append((fname, thint, def_vals[di], True))
                            di += 1
                        else:
                            field_specs.append((fname, thint, None, False))
                    push(MyraStructDef(sname, field_specs))
                elif op == OP_CALL:
                    if arg:
                        args = stack[-arg:]
                        del stack[-arg:]
                    else:
                        args = []
                    callee = pop()
                    if type(callee) is VMFunction:
                        if len(call_stack) >= 1000:
                            raise MathError(f"Line {cur_line}: Maximum recursion depth exceeded", line=cur_line)
                        new_slots = self._bind_fn_args(callee, args, {}, cur_line)
                        call_stack.append((code, consts, var_names, lines, slots, const_slots, upvalues, ip, iter_stack, try_stack, pending_exc, mod_scope))
                        fn_chunk = callee.chunk
                        code = fn_chunk.code
                        consts = fn_chunk.consts
                        var_names = fn_chunk.var_names
                        lines = fn_chunk.lines
                        slots = new_slots
                        const_slots = set()
                        upvalues = callee.upvalues
                        if callee.mod_scope is not None:
                            mod_scope = callee.mod_scope
                            root_var_map, root_slots, root_const_slots, imported_globals = mod_scope
                        ip = 0
                        iter_stack = []
                        try_stack = []
                        pending_exc = None
                    elif isinstance(callee, MyraStructDef):
                        push(callee.instantiate(args, {}, line=cur_line))
                    elif callable(callee):
                        try:
                            push(callee(*args))
                        except MiraPGLError:
                            raise
                        except (TypeError, ValueError) as exc:
                            raise MyraTypeError(f"Line {cur_line}: Invalid call arguments: {exc}", line=cur_line) from exc
                        except ZeroDivisionError as exc:
                            raise MathError(f"Line {cur_line}: Division by zero in call", line=cur_line) from exc
                        except (IndexError, KeyError) as exc:
                            raise BoundsError(f"Line {cur_line}: Bounds error in call: {exc}", line=cur_line) from exc
                        except (RecursionError, MemoryError, OverflowError) as exc:
                            raise MathError(f"Line {cur_line}: Runtime limit error in call: {exc}", line=cur_line) from exc
                    else:
                        raise MyraTypeError(f"Line {cur_line}: Object {callee!r} is not callable", line=cur_line)
                elif op == OP_CALL_KW:
                    n_pos, kw_names = arg
                    n_kw = len(kw_names)
                    kw_vals = stack[-n_kw:] if n_kw else []
                    if n_kw:
                        del stack[-n_kw:]
                    args = stack[-n_pos:] if n_pos else []
                    if n_pos:
                        del stack[-n_pos:]
                    kwargs = dict(zip(kw_names, kw_vals))
                    callee = pop()
                    if type(callee) is VMFunction:
                        if len(call_stack) >= 1000:
                            raise MathError(f"Line {cur_line}: Maximum recursion depth exceeded", line=cur_line)
                        new_slots = self._bind_fn_args(callee, args, kwargs, cur_line)
                        call_stack.append((code, consts, var_names, lines, slots, const_slots, upvalues, ip, iter_stack, try_stack, pending_exc, mod_scope))
                        fn_chunk = callee.chunk
                        code = fn_chunk.code
                        consts = fn_chunk.consts
                        var_names = fn_chunk.var_names
                        lines = fn_chunk.lines
                        slots = new_slots
                        const_slots = set()
                        upvalues = callee.upvalues
                        if callee.mod_scope is not None:
                            mod_scope = callee.mod_scope
                            root_var_map, root_slots, root_const_slots, imported_globals = mod_scope
                        ip = 0
                        iter_stack = []
                        try_stack = []
                        pending_exc = None
                    elif isinstance(callee, MyraStructDef):
                        push(callee.instantiate(args, kwargs, line=cur_line))
                    elif callable(callee):
                        try:
                            push(callee(*args, **kwargs))
                        except MiraPGLError:
                            raise
                        except (TypeError, ValueError) as exc:
                            raise MyraTypeError(f"Line {cur_line}: Invalid call arguments: {exc}", line=cur_line) from exc
                        except ZeroDivisionError as exc:
                            raise MathError(f"Line {cur_line}: Division by zero in call", line=cur_line) from exc
                        except (IndexError, KeyError) as exc:
                            raise BoundsError(f"Line {cur_line}: Bounds error in call: {exc}", line=cur_line) from exc
                        except (RecursionError, MemoryError, OverflowError) as exc:
                            raise MathError(f"Line {cur_line}: Runtime limit error in call: {exc}", line=cur_line) from exc
                    else:
                        raise MyraTypeError(f"Line {cur_line}: Object {callee!r} is not callable", line=cur_line)
                elif op == OP_RETURN:
                    ret_val = pop()
                    if not call_stack:
                        return ret_val
                    (
                        code,
                        consts,
                        var_names,
                        lines,
                        slots,
                        const_slots,
                        upvalues,
                        ip,
                        iter_stack,
                        try_stack,
                        pending_exc,
                        mod_scope,
                    ) = call_stack.pop()
                    root_var_map, root_slots, root_const_slots, imported_globals = mod_scope
                    push(ret_val)
                elif op == OP_POP:
                    pop()
                elif op == OP_PRINT:
                    if arg:
                        args = stack[-arg:]
                        del stack[-arg:]
                    else:
                        args = []
                    self.output_fn(" ".join(self._safe_format_value(x, cur_line) for x in args))
                elif op == OP_RECEIVE:
                    ch = str(pop())
                    bundle = self.dtn.receive(ch)
                    push(bundle.payload if bundle is not None else None)
                elif op == OP_SEND:
                    ttl_v = pop(); prio_v = pop(); ch_v = pop(); payload = pop()
                    channel = str(ch_v)
                    if isinstance(prio_v, bool) or not isinstance(prio_v, (int, float)):
                        raise MyraTypeError(f"Line {arg}: send priority must be an integer", line=arg)
                    priority = int(prio_v)
                    if isinstance(ttl_v, Quantity):
                        if ttl_v.dim != (0, 1, 0, 0, 0):
                            raise UnitError(f"Line {arg}: send ttl must be a time unit, got {format_dim(ttl_v.dim)}", line=arg)
                        ttl_s = ttl_v.si_value
                    elif isinstance(ttl_v, (int, float)) and not isinstance(ttl_v, bool):
                        ttl_s = float(ttl_v)
                    else:
                        raise MyraTypeError(f"Line {arg}: send ttl must be a time Quantity or number", line=arg)
                    self.dtn.enqueue(channel, payload, priority=priority, ttl_s=ttl_s)
                elif op == OP_REQUIRE:
                    msg = pop(); cond = pop()
                    if not self._truthy(cond):
                        raise ContractError(f"Line {arg}: require failed — {msg}", line=arg)
                elif op == OP_ENSURE:
                    msg = pop(); cond = pop()
                    if not self._truthy(cond):
                        raise ContractError(f"Line {arg}: ensure failed — {msg}", line=arg)
                elif op == OP_FAIL:
                    msg = pop()
                    raise MissionFault(f"Line {arg}: Mission fault: {format_mira_value(msg)}", line=arg)
                elif op == OP_ENTER_BUDGET:
                    sv = pop(); ev = pop()
                    energy_j = None
                    if ev is not None:
                        if isinstance(ev, Quantity):
                            if ev.dim != (2, -2, 1, 0, 0):
                                raise UnitError(f"Line {arg}: budget energy must have energy unit (J, kJ, Wh), got {format_dim(ev.dim)}", line=arg)
                            energy_j = ev.si_value
                        elif isinstance(ev, (int, float)) and not isinstance(ev, bool):
                            energy_j = float(ev)
                        else:
                            raise MyraTypeError(f"Line {arg}: budget energy must be a Quantity or number", line=arg)
                    if sv is not None:
                        if isinstance(sv, bool) or not isinstance(sv, (int, float)):
                            raise MyraTypeError(f"Line {arg}: budget steps must be an integer", line=arg)
                        b_steps: Optional[int] = int(sv)
                    else:
                        b_steps = None
                    self.budget_stack.append(BudgetContext(energy_remaining=energy_j, steps_remaining=b_steps))
                elif op == OP_EXIT_BUDGET:
                    if self.budget_stack:
                        self.budget_stack.pop()
                elif op == OP_ENTER_MISSION:
                    self.mission_log.append(f"START:{arg}")
                    self.output_fn(f"[MISSION] {arg}")
                elif op == OP_EXIT_MISSION:
                    mname, ok = arg
                    self.mission_log.append(f"{'OK' if ok else 'ABORT'}:{mname}")
                elif op == OP_STEP:
                    if self.budget_stack:
                        self.budget_stack[-1].consume_step(0.0)
                elif op == OP_TRACE:
                    if self.context.trace_hook is not None:
                        self.context.trace_hook(arg, dict(zip(var_names, slots)))
                elif op == OP_PUSH_TRY:
                    catch_ip, finally_ip, catch_var_slot = arg
                    try_stack.append((catch_ip, finally_ip, catch_var_slot, len(stack), len(iter_stack), len(self.budget_stack)))
                elif op == OP_POP_TRY:
                    if try_stack:
                        try_stack.pop()
                elif op == OP_END_FINALLY:
                    if pending_exc is not None:
                        exc_to_raise = pending_exc
                        pending_exc = None
                        raise exc_to_raise
                elif op == OP_IMPORT:
                    is_use, pkg_name, rel_path, alias, bind_slot = arg
                    if is_use:
                        cache_key = f"pkg:{pkg_name}"
                        if cache_key in self.context.modules:
                            mod = self.context.modules[cache_key]
                        else:
                            mod = get_builtin_package(pkg_name or "", self.context)
                            self.context.modules[cache_key] = mod
                        slots[bind_slot] = mod
                    else:
                        rp = rel_path or ""
                        if self.context.sandbox_mode or os.environ.get("MIRAPGL_NO_FILE_IO") == "1":
                            raise MyraImportError(f"Line {cur_line}: Filesystem import '{rp}' is disabled in sandbox mode", line=cur_line)
                        if ".." in Path(rp).parts:
                            raise MyraImportError(f"Line {cur_line}: Path traversal ('..') is disallowed in import '{rp}'", line=cur_line)
                        cand = Path(rp)
                        if not cand.is_absolute():
                            cand = Path(self.context.base_dir) / cand
                        if not cand.is_file() and cand.suffix != ".mj":
                            alt = Path(str(cand) + ".mj")
                            if alt.is_file():
                                cand = alt
                        abs_path = str(cand.resolve())
                        if abs_path in self.context.import_stack:
                            raise MyraImportError(f"Line {cur_line}: Circular import detected for '{rp}'", line=cur_line)
                        if abs_path in self.context.modules:
                            mod_exports = self.context.modules[abs_path]
                        else:
                            if not os.path.isfile(abs_path):
                                raise MyraImportError(f"Line {cur_line}: Imported module not found: '{rp}'", line=cur_line)
                            try:
                                with open(abs_path, "r", encoding="utf-8") as f:
                                    mod_src = f.read()
                            except OSError as exc:
                                raise MyraImportError(f"Line {cur_line}: Failed to read module '{rp}': {exc}", line=cur_line) from exc
                            prev_dir = self.context.base_dir
                            prev_file = self.context.current_file
                            prev_lines = self.context.source_lines
                            self.context.import_stack.append(abs_path)
                            self.context.base_dir = os.path.dirname(abs_path)
                            try:
                                mod_exports = self._run_module_source(mod_src, abs_path)
                            finally:
                                self.context.import_stack.pop()
                                self.context.base_dir = prev_dir
                                self.context.current_file = prev_file
                                self.context.source_lines = prev_lines
                            self.context.modules[abs_path] = mod_exports
                        slots[bind_slot] = mod_exports
                        if not alias:
                            for k, v in mod_exports.items():
                                if k in root_var_map and root_slots is not None and root_slots[root_var_map[k]] is _UNSET:
                                    root_slots[root_var_map[k]] = v
                                elif k not in builtins and k not in self.const_globals:
                                    imported_globals[k] = v
                elif op == OP_HALT:
                    return stack[-1] if stack else None
                else:
                    raise VMUnsupported(f"Unknown VM opcode {op}")
              except (RecursionError, MemoryError, OverflowError, ValueError) as py_exc:
                raise MathError(f"Line {cur_line}: {py_exc}", line=cur_line) from py_exc

            except MiraPGLError as exc:
                self.context.enrich_error(exc, cur_line)
                handled = False
                # Unwind try handlers in current frame (and across call_stack if uncaught in callee!)
                while True:
                    while try_stack:
                        catch_ip, finally_ip, catch_var_slot, s_depth, i_depth, b_depth = try_stack.pop()
                        del stack[s_depth:]
                        del iter_stack[i_depth:]
                        while len(self.budget_stack) > b_depth:
                            self.budget_stack.pop()

                        # BudgetError is NEVER caught by user catch blocks, only finally / cleanup handlers
                        if catch_ip != -1 and not isinstance(exc, (BudgetError, SandboxError)):
                            if catch_var_slot is not None:
                                slots[catch_var_slot] = MyraErrorValue(exc)
                            ip = catch_ip
                            handled = True
                            break
                        if finally_ip != -1:
                            pending_exc = exc
                            ip = finally_ip
                            handled = True
                            break
                    if handled:
                        break
                    if not call_stack:
                        raise exc
                    # Unwind one call frame
                    (
                        code,
                        consts,
                        var_names,
                        lines,
                        slots,
                        const_slots,
                        upvalues,
                        ip,
                        iter_stack,
                        try_stack,
                        pending_exc,
                        mod_scope,
                    ) = call_stack.pop()
                    root_var_map, root_slots, root_const_slots, imported_globals = mod_scope
