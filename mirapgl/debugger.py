"""
MiraPGL Step Tracer & Breakpoint Debugger (v1.0.0)
Hooks ExecutionContext.trace_hook on Interpreter and MiraPGLVM to record
line/statement/environment snapshots, render execution traces (--trace / --json),
and inspect breakpoints (--break LINE) interactively or in batch mode.
"""

from dataclasses import asdict, dataclass, field
import json
import os
import sys
from typing import Any, Callable, Dict, Iterable, List, Optional, Set

from .diagnostics import Diagnostic, extract_source_line
from .interpreter import Interpreter, MiraPGLFunction
from .lexer import LexerError
from .parser import ParseError
from .runtime import ExecutionContext, MiraPGLError, MyraStructDef
from .stdlib import BUILTIN_NAMES, format_mira_value
from .vm import MiraPGLVM, _UNSET as _VM_UNSET


class _DebugAbort(Exception):
    pass


@dataclass
class TraceEvent:
    step: int
    line: int
    stmt: str
    source_line: str
    env: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class BreakpointHit:
    step: int
    line: int
    stmt: str
    source_line: str
    env: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DebugReport:
    passed: bool
    engine: str
    steps: int
    output: List[str] = field(default_factory=list)
    trace: List[TraceEvent] = field(default_factory=list)
    breakpoint_hits: List[BreakpointHit] = field(default_factory=list)
    error: Optional[Dict[str, Any]] = None
    aborted: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "engine": self.engine,
            "steps": self.steps,
            "output": list(self.output),
            "trace": [t.to_dict() for t in self.trace],
            "breakpoint_hits": [b.to_dict() for b in self.breakpoint_hits],
            "error": self.error,
            "aborted": self.aborted,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)


def _snapshot_value(val: Any) -> str:
    try:
        return format_mira_value(val)
    except Exception:
        return repr(val)


def _extract_env_snapshot(env_obj: Any) -> Dict[str, str]:
    snap: Dict[str, str] = {}
    if isinstance(env_obj, dict):
        for k, v in env_obj.items():
            if v is _VM_UNSET or str(k).startswith("__vm_tmp"):
                continue
            if k in BUILTIN_NAMES and callable(v) and not isinstance(v, MyraStructDef):
                continue
            snap[str(k)] = _snapshot_value(v)
        return snap

    # Interpreter Environment chain (walk from outermost to innermost so locals shadow)
    chain = []
    cur = env_obj
    while cur is not None:
        chain.append(cur)
        cur = getattr(cur, "parent", None)
    for frame in reversed(chain):
        vals = getattr(frame, "values", {})
        for k, v in vals.items():
            if k in BUILTIN_NAMES and callable(v) and not isinstance(v, (MiraPGLFunction, MyraStructDef)):
                continue
            snap[str(k)] = _snapshot_value(v)
    return snap


class DebugSession:
    """Configurable trace & breakpoint debugging session for MiraPGL."""

    def __init__(
        self,
        source: str,
        *,
        breakpoints: Optional[Iterable[int]] = None,
        engine: str = "interpreter",
        trace_enabled: bool = True,
        max_trace_events: int = 5000,
        file_path: str = "<input>",
        output_fn: Optional[Callable[[str], None]] = None,
        dbg_out: Optional[Callable[[str], None]] = None,
        input_fn: Optional[Callable[[str], str]] = None,
        interactive: Optional[bool] = None,
    ):
        self.source = source
        self.breakpoints: Set[int] = {int(b) for b in (breakpoints or ())}
        self.engine = engine
        self.trace_enabled = trace_enabled
        self.max_trace_events = max_trace_events
        self.file_path = file_path
        self.output_fn = output_fn
        self.dbg_out = dbg_out or (lambda msg: print(msg, file=sys.stderr))
        self.input_fn = input_fn
        if interactive is None:
            self.interactive = bool(self.breakpoints)
        else:
            self.interactive = interactive

        self._step_count = 0
        self._step_mode = False
        self._last_cmd = "n"
        self._trace: List[TraceEvent] = []
        self._hits: List[BreakpointHit] = []
        self._captured_output: List[str] = []
        self._source_lines = source.replace("\r\n", "\n").replace("\r", "\n").splitlines()

    def _emit_output(self, line: str) -> None:
        self._captured_output.append(line)
        if self.output_fn is not None:
            self.output_fn(line)

    def _read_cmd(self, prompt: str) -> str:
        if self.input_fn is not None:
            return self.input_fn(prompt)
        if sys.stdin is None or sys.stdin.closed:
            raise EOFError()
        if sys.stdin.isatty():
            sys.stderr.write(prompt)
            sys.stderr.flush()
        line = sys.stdin.readline()
        if line == "":
            raise EOFError()
        return line.rstrip("\r\n")

    def _format_listing(self, cur_line: int, radius: int = 3) -> str:
        start = max(1, cur_line - radius)
        end = min(len(self._source_lines), cur_line + radius)
        out = []
        for ln in range(start, end + 1):
            marker = "=>" if ln == cur_line else "  "
            bp = "*" if ln in self.breakpoints else " "
            out.append(f"{marker}{bp}{ln:4d} | {self._source_lines[ln - 1]}")
        return "\n".join(out)

    def _prompt_interactive(self, step: int, line: int, stmt_name: str, src_line: str, env_snap: Dict[str, str]) -> None:
        self.dbg_out(f"[BREAK] step={step} {self.file_path}:{line} ({stmt_name}) | {src_line.strip()}")
        while True:
            try:
                raw = self._read_cmd("(mirapgl-dbg) ").strip()
            except (EOFError, KeyboardInterrupt):
                self._step_mode = False
                return
            cmd = raw or self._last_cmd
            if raw:
                self._last_cmd = raw
            parts = cmd.split(maxsplit=1)
            verb = parts[0].lower()
            arg = parts[1].strip() if len(parts) > 1 else ""

            if verb in ("c", "continue"):
                self._step_mode = False
                return
            if verb in ("n", "next", "s", "step"):
                self._step_mode = True
                return
            if verb in ("q", "quit", "exit"):
                raise _DebugAbort()
            if verb in ("vars", "locals", "info"):
                if not env_snap:
                    self.dbg_out("  (no user bindings)")
                else:
                    for k, v in env_snap.items():
                        self.dbg_out(f"  {k} = {v}")
                continue
            if verb in ("p", "print"):
                if not arg:
                    self.dbg_out("Usage: p <variable>")
                elif arg in env_snap:
                    self.dbg_out(f"  {arg} = {env_snap[arg]}")
                else:
                    self.dbg_out(f"  <undefined: {arg}>")
                continue
            if verb in ("l", "list"):
                self.dbg_out(self._format_listing(line))
                continue
            if verb in ("bt", "where"):
                self.dbg_out(f"  at {self.file_path}:{line} ({stmt_name}) step={step}")
                continue
            if verb in ("b", "break"):
                try:
                    bp_line = int(arg)
                    self.breakpoints.add(bp_line)
                    self.dbg_out(f"  Breakpoint added at line {bp_line}")
                except ValueError:
                    self.dbg_out("Usage: b <line_number>")
                continue
            if verb in ("h", "help", "?"):
                self.dbg_out("Commands: n(ext), c(ontinue), p <var>, vars, l(ist), b <line>, bt, q(uit)")
                continue
            self.dbg_out(f"Unknown debugger command: {verb!r} (type 'help')")

    def _on_trace(self, node_or_line: Any, env_obj: Any) -> None:
        self._step_count += 1
        if isinstance(node_or_line, int):
            line = node_or_line
            stmt_name = "VMOp"
        else:
            line = getattr(node_or_line, "line", 0)
            stmt_name = type(node_or_line).__name__

        src_line = extract_source_line(self.source, line)
        env_snap = _extract_env_snapshot(env_obj)

        if self.trace_enabled and len(self._trace) < self.max_trace_events:
            self._trace.append(
                TraceEvent(
                    step=self._step_count,
                    line=line,
                    stmt=stmt_name,
                    source_line=src_line,
                    env=env_snap,
                )
            )

        hit_bp = line in self.breakpoints
        if hit_bp:
            self._hits.append(
                BreakpointHit(
                    step=self._step_count,
                    line=line,
                    stmt=stmt_name,
                    source_line=src_line,
                    env=env_snap,
                )
            )
        if hit_bp or self._step_mode:
            if self.interactive:
                self._prompt_interactive(self._step_count, line, stmt_name, src_line, env_snap)
            elif hit_bp and self.dbg_out is not None and self.output_fn is not None:
                pass

    def run(self) -> DebugReport:
        self._step_count = 0
        self._trace.clear()
        self._hits.clear()
        self._captured_output.clear()

        base_dir = (
            os.path.dirname(os.path.abspath(self.file_path)) or "."
            if self.file_path and self.file_path != "<input>"
            else "."
        )
        ctx = ExecutionContext(
            output_fn=self._emit_output,
            base_dir=base_dir,
            trace_hook=self._on_trace,
        )
        try:
            if self.engine == "vm":
                vm = MiraPGLVM(context=ctx)
                vm.run_source(self.source, file_path=self.file_path)
            else:
                interp = Interpreter(context=ctx)
                interp.run_source(self.source, file_path=self.file_path)
            return DebugReport(
                passed=True,
                engine=self.engine,
                steps=self._step_count,
                output=list(self._captured_output),
                trace=list(self._trace),
                breakpoint_hits=list(self._hits),
            )
        except _DebugAbort:
            return DebugReport(
                passed=True,
                engine=self.engine,
                steps=self._step_count,
                output=list(self._captured_output),
                trace=list(self._trace),
                breakpoint_hits=list(self._hits),
                aborted=True,
            )
        except (MiraPGLError, LexerError, ParseError) as err:
            diag: Diagnostic = err.to_diagnostic()
            if diag.file_path == "<input>" and self.file_path:
                diag.file_path = self.file_path
            return DebugReport(
                passed=False,
                engine=self.engine,
                steps=self._step_count,
                output=list(self._captured_output),
                trace=list(self._trace),
                breakpoint_hits=list(self._hits),
                error=diag.to_dict(),
            )


def trace_source(
    source: str,
    *,
    breakpoints: Optional[Iterable[int]] = None,
    engine: str = "interpreter",
    file_path: str = "<input>",
    interactive: bool = False,
) -> DebugReport:
    """Convenience helper to trace or batch-debug MiraPGL source without interactive stdin."""
    session = DebugSession(
        source,
        breakpoints=breakpoints,
        engine=engine,
        trace_enabled=True,
        file_path=file_path,
        interactive=interactive,
    )
    return session.run()
