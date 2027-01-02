import math
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from . import ast_nodes as ast
from .lexer import Lexer
from .parser import Parser
from .runtime import (
    BudgetContext,
    BudgetError,
    ContractError,
    DIM_NONE,
    DTNNetwork,
    ExecutionContext,
    MathError,
    BoundsError,
    MissionFault,
    MyraErrorValue,
    MiraIOError, SandboxError,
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
    dim_scale,
    dim_sub,
    format_dim,
    require_same_dim,
)
from .stdlib import FMT_FIELDS, add_padding, format_mira_value, format_percent, get_builtin_package, install_stdlib


class _ReturnSignal(Exception):
    def __init__(self, value: Any):
        self.value = value


class _BreakSignal(Exception):
    pass


class _ContinueSignal(Exception):
    pass


class Environment:
    def __init__(self, parent: Optional["Environment"] = None):
        self.parent = parent
        self.values: Dict[str, Any] = {}
        self.consts: set = set()

    def is_const(self, name: str) -> bool:
        if name in self.values:
            return name in self.consts
        if self.parent:
            return self.parent.is_const(name)
        return False

    def define(self, name: str, value: Any, is_const: bool = False):
        if name in self.consts:
            raise ContractError(
                f"Cannot redeclare constant '{name}'",
                code="PYR-ERR-0003",
                category="CONST",
            )
        self.values[name] = value
        if is_const:
            self.consts.add(name)

    def get(self, name: str) -> Any:
        if name in self.values:
            return self.values[name]
        if self.parent:
            return self.parent.get(name)
        raise MiraPGLError(
            f"Undefined identifier: '{name}'",
            code="PYR-ERR-0004",
            category="SCOPE",
        )

    def assign(self, name: str, value: Any):
        if name in self.values:
            if name in self.consts:
                raise ContractError(
                    f"Cannot reassign constant '{name}'",
                    code="PYR-ERR-0003",
                    category="CONST",
                )
            self.values[name] = value
            return
        if self.parent:
            self.parent.assign(name, value)
            return
        raise MiraPGLError(
            f"Cannot assign to undefined variable '{name}'",
            code="PYR-ERR-0004",
            category="SCOPE",
        )


class MiraPGLFunction:
    def __init__(self, node: Any, closure: Environment, is_lambda: bool = False):
        self.node = node
        self.closure = closure
        self.is_lambda = is_lambda
        self.name = "<lambda>" if is_lambda else node.name
        self.params = node.params

    def __repr__(self) -> str:
        return f"<fn {self.name}({', '.join(self.params)})>"


FMT_FIELDS.append((MiraPGLFunction, ("name", "params", "is_lambda")))


class Interpreter:
    def __init__(
        self,
        output_fn: Optional[Callable[[str], None]] = None,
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
        self.context.call_fn = self._call_dynamic
        self.builtin_env = Environment()
        self.global_env = Environment(parent=self.builtin_env)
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

    def _call_dynamic(self, callee: Any, args: List[Any], kwargs: Dict[str, Any]) -> Any:
        return self._call(callee, args, kwargs, 0)

    def _install_builtins(self):
        env = self.builtin_env

        def _print(*args):
            self.output_fn(" ".join(self._format_value(a) for a in args))
            return None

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
                    raise BudgetError(f"range() size {len(r)} exceeds maximum allowed (10,000,000)")
                return list(r)
            except (OverflowError, MemoryError) as exc:
                raise BudgetError(f"range() too large: {exc}") from exc

        def _str(x):
            return self._format_value(x)

        def _abs(x):
            if isinstance(x, TMRValue):
                x = x.scrub()
            if isinstance(x, Quantity):
                return Quantity(abs(x.si_value), x.dim, x.display_unit)
            if isinstance(x, bool) or not isinstance(x, (int, float)):
                raise MyraTypeError(f"abs() expects a number or Quantity, got {type(x).__name__}")
            return abs(x)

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
            if isinstance(val, TMRValue):
                return val.scrub()
            return val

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

        def _pending_bundles(channel):
            return len(self.dtn.channels.get(str(channel), []))

        def _dropped_bundles():
            return self.dtn.dropped_expired

        def _append(lst, item):
            if not isinstance(lst, list):
                raise MyraTypeError(f"append() expects a list, got {type(lst).__name__}")
            self.context.check_mutable(lst)
            lst.append(item)
            return lst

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
            if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
                raise MathError(f"Cannot round non-finite float {x!r}")
            try:
                val = round(x, d)
                return int(val) if d == 0 else val
            except (OverflowError, ValueError) as exc:
                raise MathError(f"round() math error: {exc}") from exc

        def _int(x):
            if isinstance(x, TMRValue):
                x = x.scrub()
            try:
                if isinstance(x, Quantity):
                    v = x.number
                    if math.isnan(v) or math.isinf(v):
                        raise MathError(f"Cannot convert non-finite {x!r} to int")
                    return int(v)
                if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
                    raise MathError(f"Cannot convert non-finite float {x!r} to int")
                return int(x)
            except MiraPGLError:
                raise
            except OverflowError as exc:
                raise MathError(f"Integer overflow converting {x!r} to int") from exc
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

        builtins = {
            "print": _print,
            "show": _print,
            "len": _len,
            "range": _range,
            "str": _str,
            "int": _int,
            "float": _float,
            "abs": _abs,
            "tmr": _tmr,
            "inject_fault": _inject_fault,
            "read": _read,
            "uncertain": _uncertain,
            "link_delay": _link_delay,
            "advance_clock": _advance_clock,
            "clock": _clock,
            "spend": _spend,
            "pending_bundles": _pending_bundles,
            "dropped_bundles": _dropped_bundles,
            "append": _append,
            "round": _round,
        }
        for name, fn in builtins.items():
            env.define(name, fn, is_const=True)
        install_stdlib(env.define, context=self.context, call_fn=self._call_dynamic)

    def _format_value(self, val: Any) -> str:
        return format_mira_value(val)

    def _consume_step(self):
        if self.budget_stack:
            self.budget_stack[-1].consume_step(0.0)

    def run_source(self, source: str, env: Optional[Environment] = None, file_path: str = "<input>") -> Any:
        self.context.set_source(source, file_path=file_path)
        tokens = Lexer(source).tokenize()
        program = Parser(tokens, source=source).parse()
        with active_custom_units(self.context.custom_units):
            try:
                return self.exec_block(program.body, env or self.global_env)
            except _BreakSignal as exc:
                raise self.context.enrich_error(
                    MiraPGLError("'break' used outside loop", code="PYR-ERR-0010", category="SYNTAX")
                ) from exc
            except _ContinueSignal as exc:
                raise self.context.enrich_error(
                    MiraPGLError("'continue' used outside loop", code="PYR-ERR-0010", category="SYNTAX")
                ) from exc
            except _ReturnSignal as exc:
                raise self.context.enrich_error(
                    MiraPGLError("'return' used outside function", code="PYR-ERR-0010", category="SYNTAX")
                ) from exc
            except RecursionError as exc:
                raise self.context.enrich_error(
                    MiraPGLError(
                        "Maximum recursion depth exceeded",
                        code="PYR-ERR-0020",
                        category="RUNTIME",
                    )
                ) from exc
            except MiraPGLError as err:
                raise self.context.enrich_error(err)

    def exec_block(self, stmts: List[ast.Node], env: Environment) -> Any:
        last = None
        for stmt in stmts:
            last = self.exec_stmt(stmt, env)
        return last

    def exec_stmt(self, node: ast.Node, env: Environment) -> Any:
        self._consume_step()
        if self.context.trace_hook is not None:
            self.context.trace_hook(node, env)

        if isinstance(node, ast.LetStmt):
            val = self.eval_expr(node.value, env)
            try:
                env.define(node.name, val, is_const=node.is_const)
                if node.is_const:
                    self.context.mark_const(val)
            except MiraPGLError as err:
                raise self.context.enrich_error(err, node.line)
            return val

        if isinstance(node, ast.AssignStmt):
            val = self.eval_expr(node.value, env)
            self._assign_target(node.target, val, env, node.line)
            return val

        if isinstance(node, ast.CompoundAssignStmt):
            op = node.op[:-1]  # "+", "-", "*", "/"
            cur_val = self.eval_expr(node.target, env)
            rhs = self.eval_expr(node.value, env)
            new_val = self._eval_binary(cur_val, op, rhs, node.line)
            self._assign_target(node.target, new_val, env, node.line)
            return new_val

        if isinstance(node, ast.ExprStmt):
            return self.eval_expr(node.expr, env)

        if isinstance(node, ast.ReturnStmt):
            val = self.eval_expr(node.value, env) if node.value is not None else None
            raise _ReturnSignal(val)

        if isinstance(node, ast.BreakStmt):
            raise _BreakSignal()

        if isinstance(node, ast.ContinueStmt):
            raise _ContinueSignal()

        if isinstance(node, ast.FailStmt):
            msg = self.eval_expr(node.message, env)
            raise MissionFault(
                f"Line {node.line}: Mission fault: {self._format_value(msg)}",
                line=node.line,
                source_line=self.context.source_line(node.line),
            )

        if isinstance(node, ast.RequireStmt):
            ok = self.eval_expr(node.condition, env)
            if not self._truthy(ok):
                msg = self.eval_expr(node.message, env) if node.message else "Precondition failed"
                raise ContractError(
                    f"Line {node.line}: require failed — {msg}",
                    line=node.line,
                    source_line=self.context.source_line(node.line),
                )
            return None

        if isinstance(node, ast.EnsureStmt):
            ok = self.eval_expr(node.condition, env)
            if not self._truthy(ok):
                msg = self.eval_expr(node.message, env) if node.message else "Postcondition failed"
                raise ContractError(
                    f"Line {node.line}: ensure failed — {msg}",
                    line=node.line,
                    source_line=self.context.source_line(node.line),
                )
            return None

        if isinstance(node, ast.IfStmt):
            for cond, body in node.branches:
                if self._truthy(self.eval_expr(cond, env)):
                    return self.exec_block(body, env)
            if node.else_body:
                return self.exec_block(node.else_body, env)
            return None

        if isinstance(node, ast.WhileStmt):
            last = None
            while self._truthy(self.eval_expr(node.condition, env)):
                self._consume_step()
                try:
                    last = self.exec_block(node.body, env)
                except _ContinueSignal:
                    continue
                except _BreakSignal:
                    break
            return last

        if isinstance(node, ast.ForStmt):
            iterable = self.eval_expr(node.iterable, env)
            if not isinstance(iterable, (list, tuple, str, dict)):
                raise MyraTypeError(
                    f"Line {node.line}: Cannot iterate over {type(iterable).__name__}",
                    line=node.line,
                    source_line=self.context.source_line(node.line),
                )
            last = None
            for item in iterable:
                self._consume_step()
                try:
                    env.define(node.var_name, item)
                    last = self.exec_block(node.body, env)
                except MiraPGLError as err:
                    raise self.context.enrich_error(err, node.line)
                except _ContinueSignal:
                    continue
                except _BreakSignal:
                    break
            return last

        if isinstance(node, ast.MatchStmt):
            subject = self.eval_expr(node.subject, env)
            for pattern, body in node.cases:
                if pattern is None:
                    return self.exec_block(body, env)
                pat_val = self.eval_expr(pattern, env)
                if self._values_equal(subject, pat_val):
                    return self.exec_block(body, env)
            return None

        if isinstance(node, ast.TryStmt):
            result = None
            try:
                result = self.exec_block(node.try_body, env)
            except (BudgetError, SandboxError):
                raise
            except MiraPGLError as err:
                if node.catch_body is None:
                    raise
                self.context.enrich_error(err, node.line)
                if node.catch_var:
                    env.define(node.catch_var, MyraErrorValue(err))
                result = self.exec_block(node.catch_body, env)
            finally:
                if node.finally_body is not None:
                    self.exec_block(node.finally_body, env)
            return result

        if isinstance(node, ast.FnDef):
            fn = MiraPGLFunction(node, env)
            env.define(node.name, fn)
            return fn

        if isinstance(node, ast.StructDef):
            field_specs = []
            for f in node.fields:
                if f.default is not None:
                    default_val = self.eval_expr(f.default, env)
                    field_specs.append((f.name, f.type_hint, default_val, True))
                else:
                    field_specs.append((f.name, f.type_hint, None, False))
            sdef = MyraStructDef(node.name, field_specs)
            env.define(node.name, sdef)
            return sdef

        if isinstance(node, ast.ImportStmt):
            return self._exec_import(node, env)

        if isinstance(node, ast.TestStmt):
            # test "..." blocks are skipped during normal execution (executed by test runner)
            return None

        if isinstance(node, ast.BudgetStmt):
            energy_j = None
            if node.energy is not None:
                ev = self.eval_expr(node.energy, env)
                if isinstance(ev, Quantity):
                    if ev.dim != (2, -2, 1, 0, 0):
                        raise UnitError(
                            f"Line {node.line}: budget energy must have energy unit (J, kJ, Wh), got {format_dim(ev.dim)}",
                            line=node.line,
                        )
                    energy_j = ev.si_value
                elif isinstance(ev, (int, float)) and not isinstance(ev, bool):
                    energy_j = float(ev)
                else:
                    raise MyraTypeError(f"Line {node.line}: budget energy must be a Quantity or number", line=node.line)
            if node.steps is not None:
                sv = self.eval_expr(node.steps, env)
                if isinstance(sv, bool) or not isinstance(sv, (int, float)):
                    raise MyraTypeError(f"Line {node.line}: budget steps must be an integer", line=node.line)
                steps = int(sv)
            else:
                steps = None
            ctx = BudgetContext(energy_remaining=energy_j, steps_remaining=steps)
            self.budget_stack.append(ctx)
            try:
                return self.exec_block(node.body, env)
            finally:
                self.budget_stack.pop()

        if isinstance(node, ast.MissionStmt):
            self.mission_log.append(f"START:{node.name}")
            self.output_fn(f"[MISSION] {node.name}")
            try:
                result = self.exec_block(node.body, env)
                self.mission_log.append(f"OK:{node.name}")
                return result
            except MiraPGLError:
                self.mission_log.append(f"ABORT:{node.name}")
                raise

        if isinstance(node, ast.SendStmt):
            payload = self.eval_expr(node.payload, env)
            channel = str(self.eval_expr(node.channel, env))
            if node.priority is not None:
                pv = self.eval_expr(node.priority, env)
                if isinstance(pv, bool) or not isinstance(pv, (int, float)):
                    raise MyraTypeError(f"Line {node.line}: send priority must be an integer", line=node.line)
                priority = int(pv)
            else:
                priority = 5
            if node.ttl is not None:
                tv = self.eval_expr(node.ttl, env)
                if isinstance(tv, Quantity):
                    if tv.dim != (0, 1, 0, 0, 0):
                        raise UnitError(f"Line {node.line}: send ttl must be a time unit, got {format_dim(tv.dim)}", line=node.line)
                    ttl_s = tv.si_value
                elif isinstance(tv, (int, float)) and not isinstance(tv, bool):
                    ttl_s = float(tv)
                else:
                    raise MyraTypeError(f"Line {node.line}: send ttl must be a time Quantity or number", line=node.line)
            else:
                ttl_s = 86400.0
            bundle = self.dtn.enqueue(channel, payload, priority=priority, ttl_s=ttl_s)
            return bundle

        raise MiraPGLError(f"Unsupported statement node: {node}", line=getattr(node, "line", 0))

    def _assign_target(self, target: ast.Node, val: Any, env: Environment, line: int) -> None:
        if isinstance(target, ast.Ident):
            try:
                env.assign(target.name, val)
            except MiraPGLError as err:
                raise self.context.enrich_error(err, line)
            return
        if isinstance(target, ast.IndexExpr):
            if isinstance(target.target, ast.Ident) and env.is_const(target.target.name):
                raise ContractError(
                    f"Line {line}: Cannot mutate constant '{target.target.name}'",
                    code="PYR-ERR-0003",
                    category="CONST",
                    line=line,
                )
            container = self.eval_expr(target.target, env)
            self.context.check_mutable(container, line=line)
            idx = self.eval_expr(target.index, env)
            if isinstance(container, list):
                if isinstance(idx, bool) or not isinstance(idx, int):
                    raise MyraTypeError(f"Line {line}: List index must be int, got {type(idx).__name__}", line=line)
                try:
                    container[idx] = val
                except IndexError as exc:
                    raise BoundsError(f"Line {line}: List assignment index {idx} out of range", line=line) from exc
                return
            if isinstance(container, dict):
                try:
                    container[idx] = val
                except TypeError as exc:
                    raise MyraTypeError(f"Line {line}: Unhashable dict key: {exc}", line=line) from exc
                return
            raise MyraTypeError(f"Line {line}: Object of type {type(container).__name__} does not support item assignment", line=line)
        if isinstance(target, ast.MemberExpr):
            obj = self.eval_expr(target.target, env)
            self.context.check_mutable(obj, line=line)
            if isinstance(obj, MyraStructInstance):
                obj.set_field(target.member, val, line=line)
                return
            if isinstance(obj, dict):
                obj[target.member] = val
                return
            raise MyraTypeError(f"Line {line}: Cannot assign attribute '{target.member}' on {type(obj).__name__}", line=line)
        raise MiraPGLError(f"Line {line}: Invalid assignment target", line=line)

    def _exec_import(self, node: ast.ImportStmt, env: Environment) -> Any:
        if node.is_use or node.package is not None:
            pkg_name = node.package or ""
            cache_key = f"pkg:{pkg_name}"
            if cache_key in self.context.modules:
                mod = self.context.modules[cache_key]
            else:
                try:
                    mod = get_builtin_package(pkg_name, self.context)
                except MiraPGLError as err:
                    raise self.context.enrich_error(err, node.line)
                self.context.modules[cache_key] = mod
            bind_name = node.alias or pkg_name.replace("-", "_")
            env.define(bind_name, mod)
            return mod

        rel_path = node.path or ""
        if self.context.sandbox_mode or os.environ.get("MIRAPGL_NO_FILE_IO") == "1":
            raise MyraImportError(
                f"Line {node.line}: Filesystem import '{rel_path}' is disabled in sandbox mode",
                line=node.line,
            )
        if ".." in Path(rel_path).parts:
            raise MyraImportError(
                f"Line {node.line}: Path traversal ('..') is disallowed in import '{rel_path}'",
                line=node.line,
            )

        candidate = Path(rel_path)
        if not candidate.is_absolute():
            candidate = Path(self.context.base_dir) / candidate
        if not candidate.is_file() and candidate.suffix != ".mj":
            alt = Path(str(candidate) + ".mj")
            if alt.is_file():
                candidate = alt
        abs_path = str(candidate.resolve())

        if abs_path in self.context.import_stack:
            raise MyraImportError(f"Line {node.line}: Circular import detected for '{rel_path}'", line=node.line)

        if abs_path in self.context.modules:
            mod_exports = self.context.modules[abs_path]
        else:
            if not os.path.isfile(abs_path):
                raise MyraImportError(f"Line {node.line}: Imported module not found: '{rel_path}'", line=node.line)
            try:
                with open(abs_path, "r", encoding="utf-8") as f:
                    mod_src = f.read()
            except OSError as exc:
                raise MyraImportError(f"Line {node.line}: Failed to read module '{rel_path}': {exc}", line=node.line) from exc

            mod_env = Environment(parent=self.global_env)
            prev_dir = self.context.base_dir
            prev_file = self.context.current_file
            prev_lines = self.context.source_lines
            self.context.import_stack.append(abs_path)
            self.context.base_dir = os.path.dirname(abs_path)
            try:
                self.run_source(mod_src, env=mod_env, file_path=abs_path)
            finally:
                self.context.import_stack.pop()
                self.context.base_dir = prev_dir
                self.context.current_file = prev_file
                self.context.source_lines = prev_lines

            mod_exports = dict(mod_env.values)
            self.context.modules[abs_path] = mod_exports

        if node.alias:
            env.define(node.alias, mod_exports)
        else:
            stem = Path(rel_path).stem
            env.define(stem, mod_exports)
            for k, v in mod_exports.items():
                if k not in env.values and k not in env.consts:
                    env.define(k, v)
        return mod_exports

    def eval_expr(self, node: ast.Node, env: Environment) -> Any:
        if isinstance(node, ast.NumberLit):
            if node.unit is not None:
                return Quantity.from_unit(node.value, node.unit, custom_units=self.context.custom_units)
            return node.value

        if isinstance(node, ast.StringLit):
            return node.value

        if isinstance(node, ast.FStringExpr):
            out_parts: List[str] = []
            padding = 0
            for is_expr, item, fmt_spec in node.parts:
                if not is_expr:
                    out_parts.append(item)
                else:
                    val = self.eval_expr(item, env)
                    if isinstance(val, TMRValue):
                        val = val.scrub()
                    if fmt_spec:
                        padding = add_padding(padding, fmt_spec, f"Line {node.line}: f-string")
                        if isinstance(val, Quantity):
                            try:
                                num_str = format(val.number, fmt_spec)
                            except (ValueError, TypeError, OverflowError) as exc:
                                raise MyraTypeError(f"Line {node.line}: Invalid f-string format '{fmt_spec}': {exc}", line=node.line) from exc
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
                                out_parts.append(format(val, fmt_spec))
                            except (ValueError, TypeError, OverflowError) as exc:
                                raise MyraTypeError(f"Line {node.line}: Invalid f-string format '{fmt_spec}': {exc}", line=node.line) from exc
                    else:
                        out_parts.append(self._format_value(val))
            return "".join(out_parts)

        if isinstance(node, ast.BoolLit):
            return node.value

        if isinstance(node, ast.NoneLit):
            return None

        if isinstance(node, ast.Ident):
            try:
                return env.get(node.name)
            except MiraPGLError as err:
                raise self.context.enrich_error(err, node.line)

        if isinstance(node, ast.LambdaExpr):
            return MiraPGLFunction(node, env, is_lambda=True)

        if isinstance(node, ast.ListLit):
            return [self.eval_expr(el, env) for el in node.elements]

        if isinstance(node, ast.DictLit):
            d: Dict[Any, Any] = {}
            for k_node, v_node in node.pairs:
                k = self.eval_expr(k_node, env)
                v = self.eval_expr(v_node, env)
                try:
                    d[k] = v
                except TypeError as exc:
                    raise MyraTypeError(f"Line {node.line}: Unhashable dict key of type {type(k).__name__}", line=node.line) from exc
            return d

        if isinstance(node, ast.UncertainExpr):
            val = self.eval_expr(node.value, env)
            tol = self.eval_expr(node.tolerance, env)
            return UncertainValue(val, tol)

        if isinstance(node, ast.ReceiveExpr):
            ch = str(self.eval_expr(node.channel, env))
            bundle = self.dtn.receive(ch)
            return bundle.payload if bundle is not None else None

        if isinstance(node, ast.UnaryOp):
            operand = self.eval_expr(node.operand, env)
            if node.op == "not":
                return not self._truthy(operand)
            if node.op == "-":
                if isinstance(operand, TMRValue):
                    operand = operand.scrub()
                if isinstance(operand, (Quantity, UncertainValue)):
                    return -operand
                if isinstance(operand, bool) or not isinstance(operand, (int, float)):
                    raise MyraTypeError(f"Line {node.line}: Unary '-' not supported for {type(operand).__name__}", line=node.line)
                return -operand

        if isinstance(node, ast.BinaryOp):
            if node.op == "and":
                left = self.eval_expr(node.left, env)
                return left if not self._truthy(left) else self.eval_expr(node.right, env)
            if node.op == "or":
                left = self.eval_expr(node.left, env)
                return left if self._truthy(left) else self.eval_expr(node.right, env)
            left = self.eval_expr(node.left, env)
            right = self.eval_expr(node.right, env)
            return self._eval_binary(left, node.op, right, node.line)

        if isinstance(node, ast.IndexExpr):
            target = self.eval_expr(node.target, env)
            idx = self.eval_expr(node.index, env)
            return self._eval_index(target, idx, node.line)

        if isinstance(node, ast.SliceExpr):
            target = self.eval_expr(node.target, env)
            if not isinstance(target, (list, tuple, str)):
                raise MyraTypeError(f"Line {node.line}: Cannot slice object of type {type(target).__name__}", line=node.line)
            start = self.eval_expr(node.start, env) if node.start is not None else None
            stop = self.eval_expr(node.stop, env) if node.stop is not None else None
            step = self.eval_expr(node.step, env) if node.step is not None else None
            for label, sval in (("start", start), ("stop", stop), ("step", step)):
                if sval is not None and (isinstance(sval, bool) or not isinstance(sval, int)):
                    raise MyraTypeError(f"Line {node.line}: Slice {label} must be integer, got {type(sval).__name__}", line=node.line)
            if step == 0:
                raise MathError(f"Line {node.line}: Slice step cannot be zero", line=node.line)
            return target[slice(start, stop, step)]

        if isinstance(node, ast.MemberExpr):
            target = self.eval_expr(node.target, env)
            return self._eval_member(target, node.member, node.line)

        if isinstance(node, ast.Call):
            callee = self.eval_expr(node.callee, env)
            args = [self.eval_expr(a, env) for a in node.args]
            kwargs = {k: self.eval_expr(v, env) for k, v in node.kwargs}
            return self._call(callee, args, kwargs, node.line)

        raise MiraPGLError(f"Unsupported expression node: {node}", line=getattr(node, "line", 0))

    def _eval_index(self, target: Any, idx: Any, line: int) -> Any:
        if isinstance(target, (list, tuple, str)):
            if isinstance(idx, bool) or not isinstance(idx, int):
                raise MyraTypeError(
                    f"Line {line}: {type(target).__name__} index must be an integer, got {type(idx).__name__}",
                    line=line,
                )
            try:
                return target[idx]
            except IndexError as exc:
                raise BoundsError(
                    f"Line {line}: Index {idx} out of range for length {len(target)}",
                    line=line,
                ) from exc
        if isinstance(target, dict):
            try:
                if idx not in target:
                    raise BoundsError(f"Line {line}: Key {idx!r} not found in dict", line=line)
                return target[idx]
            except TypeError as exc:
                raise MyraTypeError(f"Line {line}: Unhashable dict key: {exc}", line=line) from exc
        raise MyraTypeError(
            f"Line {line}: Object of type {type(target).__name__} is not subscriptable",
            line=line,
        )

    def _eval_member(self, target: Any, member: str, line: int) -> Any:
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
        if isinstance(target, MyraErrorValue):
            if member in ("message", "code", "category", "line", "col", "hint"):
                return getattr(target, member)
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
        if isinstance(target, MyraStructInstance):
            return target.get_field(member, line=line)
        if isinstance(target, dict):
            if member in target:
                return target[member]
            raise BoundsError(f"Line {line}: Key/member '{member}' not found in dict", line=line)
        raise MyraTypeError(f"Line {line}: Object {target!r} has no member '{member}'", line=line)

    def _eval_binary(self, left: Any, op: str, right: Any, line: int) -> Any:
        # Auto-scrub TMR values in expressions
        if isinstance(left, TMRValue):
            left = left.scrub()
        if isinstance(right, TMRValue):
            right = right.scrub()

        # Membership operators
        if op in ("in", "not in"):
            if not isinstance(right, (list, tuple, str, dict)):
                raise MyraTypeError(
                    f"Line {line}: Right operand of '{op}' must be list, dict, or string, got {type(right).__name__}",
                    line=line,
                )
            if isinstance(right, str) and not isinstance(left, str):
                raise MyraTypeError(
                    f"Line {line}: 'in <string>' requires string left operand, got {type(left).__name__}",
                    line=line,
                )
            try:
                found = left in right
            except TypeError as exc:
                raise MyraTypeError(f"Line {line}: Unhashable lookup in '{op}': {exc}", line=line) from exc
            return (not found) if op == "not in" else found

        # UncertainValue propagation
        if isinstance(left, UncertainValue) or isinstance(right, UncertainValue):
            if op == "+":
                return left + right
            if op == "-":
                return left - right
            if op == "*":
                return left * right
            if op == "/":
                return left / right
            if op == "==":
                return left == right
            if op == "!=":
                return not (left == right)
            raise MyraTypeError(f"Line {line}: Unsupported operator '{op}' for UncertainValue", line=line)

        # Quantity operations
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
                if op == "==": return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))
                if op == "!=": return abs(a - b) > 1e-9 * max(1.0, abs(a), abs(b))
                if op == "<":  return a < b
                if op == ">":  return a > b
                if op == "<=": return a <= b
                if op == ">=": return a >= b

            raise MyraTypeError(f"Line {line}: Unsupported operator '{op}' for quantities", line=line)

        # Standard scalar/container operations with structured errors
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
            if op == "==": return left == right
            if op == "!=": return left != right
            if op == "<":  return left < right
            if op == ">":  return left > right
            if op == "<=": return left <= right
            if op == ">=": return left >= right
        except MiraPGLError:
            raise
        except ZeroDivisionError as exc:
            raise MathError(f"Line {line}: Division by zero", line=line) from exc
        except MemoryError as exc:
            raise BudgetError(f"Line {line}: Memory limit exceeded for '{op}'", line=line) from exc
        except (OverflowError, ValueError) as exc:
            raise MathError(f"Line {line}: Math error for '{op}': {exc}", line=line) from exc
        except TypeError as exc:
            raise MyraTypeError(
                f"Line {line}: Type mismatch for '{op}': {type(left).__name__} and {type(right).__name__}",
                line=line,
            ) from exc

        raise MiraPGLError(f"Line {line}: Unknown operator '{op}'", line=line)

    def _call(self, callee: Any, args: List[Any], kwargs: Dict[str, Any], line: int) -> Any:
        if isinstance(callee, MyraStructDef):
            return callee.instantiate(args, kwargs, line=line)

        if isinstance(callee, MiraPGLFunction):
            if callee.is_lambda:
                if kwargs:
                    raise MyraTypeError(f"Line {line}: Lambda does not accept keyword arguments", line=line)
                if len(args) != len(callee.params):
                    raise MyraTypeError(
                        f"Line {line}: Lambda expects {len(callee.params)} args, got {len(args)}",
                        code="PYR-ERR-0005",
                        category="ARITY",
                        line=line,
                    )
                local = Environment(parent=callee.closure)
                for p, a in zip(callee.params, args):
                    local.define(p, a)
                return self.eval_expr(callee.node.body, local)

            expected = len(callee.params)
            if len(args) + len(kwargs) != expected and not kwargs:
                raise MyraTypeError(
                    f"Line {line}: '{callee.name}' expects {expected} args, got {len(args)}",
                    code="PYR-ERR-0005",
                    category="ARITY",
                    line=line,
                )
            bound: Dict[str, Any] = {}
            if len(args) > expected:
                raise MyraTypeError(
                    f"Line {line}: '{callee.name}' expects {expected} args, got {len(args)}",
                    code="PYR-ERR-0005",
                    category="ARITY",
                    line=line,
                )
            for p, a in zip(callee.params, args):
                bound[p] = a
            for k, v in kwargs.items():
                if k not in callee.params:
                    raise MyraTypeError(f"Line {line}: '{callee.name}' got unexpected keyword argument '{k}'", line=line)
                if k in bound:
                    raise MyraTypeError(f"Line {line}: '{callee.name}' got multiple values for argument '{k}'", line=line)
                bound[k] = v
            if len(bound) != expected:
                missing = [p for p in callee.params if p not in bound]
                raise MyraTypeError(
                    f"Line {line}: '{callee.name}' missing required argument(s): {', '.join(missing)}",
                    code="PYR-ERR-0005",
                    category="ARITY",
                    line=line,
                )
            local = Environment(parent=callee.closure)
            for p in callee.params:
                local.define(p, bound[p])
            try:
                return self.exec_block(callee.node.body, local)
            except _ReturnSignal as ret:
                return ret.value
            except _BreakSignal as exc:
                raise MiraPGLError(f"Line {line}: 'break' used outside loop", code="PYR-ERR-0010", category="SYNTAX", line=line) from exc
            except _ContinueSignal as exc:
                raise MiraPGLError(f"Line {line}: 'continue' used outside loop", code="PYR-ERR-0010", category="SYNTAX", line=line) from exc

        if callable(callee):
            try:
                return callee(*args, **kwargs)
            except MiraPGLError:
                raise
            except (TypeError, ValueError) as exc:
                raise MyraTypeError(f"Line {line}: Invalid call arguments: {exc}", line=line) from exc
            except ZeroDivisionError as exc:
                raise MathError(f"Line {line}: Division by zero in call", line=line) from exc
            except (IndexError, KeyError) as exc:
                raise BoundsError(f"Line {line}: Bounds error in call: {exc}", line=line) from exc

        raise MyraTypeError(f"Line {line}: Object {callee!r} is not callable", line=line)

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
