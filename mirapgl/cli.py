"""
MiraPGL Commercial Command-Line Interface (v1.2.1)
Zero-traceback CLI supporting execution, REPL, static verification, linting,
formatting, autofixing, testing, step/breakpoint debugging, LSP, AI spec,
VM, AOT Rust build/compile, package management, sandbox/transport, and studio server.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .backends import RustCodegen
from .debugger import DebugSession
from .diagnostics import Diagnostic
from .environment import EnvironmentManager, SandboxRunner
from .fmt import fix_file, fix_source, format_file
from .interpreter import Interpreter
from .lexer import LexerError
from .lsp import serve_stdio
from .parser import ParseError
from .pkg import add_package, catalog_packages, init_project, list_packages
from .runtime import MiraPGLError, UNIT_DEFS
from .safety import StaticSafetyChecker, lint_source
from .spec_loader import load_spec
from .stdlib import BUILTIN_SIGNATURES
from .test_runner import run_tests
from .versions import MODE_VERSIONS, format_versions
from .vm import MiraPGLVM, VMUnsupported


_VER = MODE_VERSIONS.get("mirapgl-lang", "1.2.1")

BANNER = (
    f"MiraPGL — A Bot Friend (v{_VER} · 5D Physics Units · TMR · DTN · Static Safety · VM · Rust AOT)\n"
    "Type 'exit' or Ctrl+C to quit. Enter a blank line to run multi-line blocks."
)

_BLOCK_OPENERS = {
    "if",
    "elif",
    "elseif",
    "else",
    "while",
    "for",
    "fn",
    "match",
    "try",
    "catch",
    "finally",
    "budget",
    "mission",
    "struct",
    "test",
}

HELP_TEXT = f"""MiraPGL v{_VER} — Commercial Safety-Critical Engineering Language & Workbench

Usage:
  mirapgl [command] [options]
  mirapgl <file.mj> [--json] [--sandbox]

Core Execution & Verification:
  run <file.mj> [--json] [--sandbox]       Execute file with reference Interpreter
  repl                                          Launch interactive REPL (default when no args)
  --demo                                        Run built-in Mars rover mission demo
  check <file.mj> [options]                Static safety, unit, & ownership check
      --allow-parallel-processing               Allow parallel loop processing
      --no-nested-loops | --flight-mode         Disallow nested loops (PYR-ERR-0006)
      --skip-ram-check                          Skip system RAM pre-flight check
      --sandbox                                 Flag file I/O & FFI hazards
      --json                                    Emit structured JSON diagnostics
  lint <file.mj> [--json]                  Lint for unused vars, float ==, unreachable code
  fmt <file.mj>... [--check]               Format code (or check formatting)
  fix <file.mj> [--write] [--json]         Auto-fix common syntax/dialect slips
  test [path] [--json]                          Run `test "..."` suites in .mj files
  debug <file.mj> [options]                Trace execution or debug at breakpoints
      --trace                                   Print step-by-step execution trace
      --break LINE                              Add breakpoint at line (repeatable)
      --engine <interpreter|vm>                 Execution engine (default: interpreter)
      --json                                    Emit JSON trace & breakpoint report

Compilation, IDE & AI Tooling:
  vm <file.mj> [--json]                    Run on bytecode stack VM
  build <file.mj> [--target rust] [--out DIR]  Emit zero-GC Rust crate
  compile <file.mj> [-o OUTPUT]            Compile to native binary via rustc
  lsp                                           Start stdio JSON-RPC 2.0 Language Server
  ai-spec [--json|--markdown]                   Print authoritative AI generation spec

Packages, Scaffolding & Dual-Environment Pipeline:
  new <app_name> [--web]                        Scaffold full-stack MiraPGL web app
  pkg <init|add|list|catalog> [name]            Manage mirapgl.toml & lockfile packages
  sandbox <file.mj> [--steps N] [--json]   Run in bounded sandbox
  transport <submit|list|promote> ...           Sandbox -> Transport Gate -> Live workflow
  live <status|run|rollback>                    Manage deployed Live program
  bot-watch [--interval S] [--no-auto-promote] [--author NAME]
  server [--host H] [--port P]                  Start Web Studio IDE server
  doctor                                        Check local toolchain health
  dry-check                                     Run DRY & unique ID audit
  version | --version                           Show component versions
  help | --help | -h                            Show this help message
"""


class _CLIError(Exception):
    def __init__(self, message: str, code: str = "PYR-ERR-0023", category: str = "CLI"):
        super().__init__(message)
        self.message = message
        self.code = code
        self.category = category


def _repo_root() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def _print_cli_error(msg: str, *, as_json: bool = False, code: str = "PYR-ERR-0023", category: str = "CLI", file_path: str = "<cli>") -> int:
    if as_json:
        diag = Diagnostic(
            code=code,
            severity="ERROR",
            category=category,
            line=0,
            col=1,
            message=msg,
            file_path=file_path,
        )
        print(json.dumps({"passed": False, "diagnostics": [diag.to_dict()], "error": msg}, indent=2))
    else:
        print(f"Error: {msg}", file=sys.stderr)
    return 1


def _read_source(path: str) -> str:
    if not os.path.exists(path):
        raise _CLIError(f"file not found: {path}", code="PYR-ERR-0018", category="IO")
    if os.path.isdir(path):
        raise _CLIError(f"path is a directory, expected a .mj file: {path}", code="PYR-ERR-0018", category="IO")
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except UnicodeDecodeError as exc:
        raise _CLIError(
            f"cannot read '{path}': file is not valid UTF-8 text ({exc})",
            code="PYR-ERR-0018",
            category="IO",
        ) from exc
    except OSError as exc:
        raise _CLIError(f"cannot read '{path}': {exc}", code="PYR-ERR-0018", category="IO") from exc


def _parse_args(
    args: Sequence[str],
    *,
    bool_flags: Sequence[str] = (),
    value_flags: Sequence[str] = (),
) -> Tuple[Dict[str, bool], Dict[str, List[str]], List[str]]:
    bool_set = set(bool_flags)
    val_set = set(value_flags)
    found_bools: Dict[str, bool] = {f: False for f in bool_set}
    found_vals: Dict[str, List[str]] = {f: [] for f in val_set}
    positional: List[str] = []

    i = 0
    while i < len(args):
        tok = args[i]
        if tok in bool_set:
            found_bools[tok] = True
            i += 1
            continue
        if tok in val_set:
            if i + 1 >= len(args):
                raise _CLIError(f"Flag '{tok}' requires a value")
            found_vals[tok].append(args[i + 1])
            i += 2
            continue
        if tok.startswith("-"):
            raise _CLIError(f"Unknown flag: '{tok}'. Run 'mirapgl --help' for usage.")
        positional.append(tok)
        i += 1

    return found_bools, found_vals, positional


def _parse_int_val(raw: str, flag_name: str, *, min_val: Optional[int] = None, max_val: Optional[int] = None) -> int:
    try:
        val = int(raw)
    except ValueError as exc:
        raise _CLIError(f"Flag '{flag_name}' expects an integer, got {raw!r}") from exc
    if min_val is not None and val < min_val:
        raise _CLIError(f"Flag '{flag_name}' must be >= {min_val}, got {val}")
    if max_val is not None and val > max_val:
        raise _CLIError(f"Flag '{flag_name}' must be <= {max_val}, got {val}")
    return val


def _parse_float_val(raw: str, flag_name: str, *, min_val: Optional[float] = None) -> float:
    try:
        val = float(raw)
    except ValueError as exc:
        raise _CLIError(f"Flag '{flag_name}' expects a number, got {raw!r}") from exc
    if min_val is not None and val < min_val:
        raise _CLIError(f"Flag '{flag_name}' must be >= {min_val}, got {val}")
    return val


def _strip_comment_and_strings(line: str) -> str:
    out: List[str] = []
    i = 0
    n = len(line)
    in_q: Optional[str] = None
    while i < n:
        ch = line[i]
        if in_q is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == in_q:
                in_q = None
            i += 1
            continue
        if ch in ('"', "'"):
            in_q = ch
            i += 1
            continue
        if ch == "#":
            break
        out.append(ch)
        i += 1
    return "".join(out)


def _repl_line_opens_block(line: str) -> bool:
    code = _strip_comment_and_strings(line).strip()
    if not code:
        return False
    if code.endswith(":") or code.startswith("@"):
        return True
    first = code.split()[0]
    return first in _BLOCK_OPENERS


def _repl_unclosed_delims(lines: Sequence[str]) -> int:
    depth = 0
    for ln in lines:
        code = _strip_comment_and_strings(ln)
        for ch in code:
            if ch in ("(", "[", "{"):
                depth += 1
            elif ch in (")", "]", "}"):
                depth = max(0, depth - 1)
    return depth


def run_file(path: str, *, as_json: bool = False, sandbox_mode: bool = False) -> int:
    try:
        source = _read_source(path)
    except _CLIError as err:
        return _print_cli_error(err.message, as_json=as_json, code=err.code, category=err.category, file_path=path)

    captured: List[str] = []
    out_fn = captured.append if as_json else print
    base_dir = os.path.dirname(os.path.abspath(path)) or "."
    interp = Interpreter(output_fn=out_fn, sandbox_mode=sandbox_mode, base_dir=base_dir)
    try:
        interp.run_source(source, file_path=path)
        if as_json:
            print(json.dumps({"passed": True, "file": path, "output": captured, "diagnostics": []}, indent=2))
        return 0
    except (MiraPGLError, LexerError, ParseError) as err:
        diag = err.to_diagnostic()
        diag.file_path = path
        if as_json:
            print(
                json.dumps(
                    {
                        "passed": False,
                        "file": path,
                        "output": captured,
                        "diagnostics": [diag.to_dict()],
                        "error": str(err),
                    },
                    indent=2,
                )
            )
        else:
            print(f"[MIRAPGL {type(err).__name__}] {err}", file=sys.stderr)
        return 1


def run_repl() -> int:
    print(BANNER)
    interp = Interpreter()
    buf: List[str] = []
    while True:
        try:
            prompt = "mirapgl> " if not buf else "...   "
            line = input(prompt)
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not buf and line.strip() in ("exit", "quit"):
            break

        if not buf and not line.strip():
            continue

        if buf:
            if line.strip() == "":
                if _repl_unclosed_delims(buf) == 0:
                    source = "\n".join(buf)
                    buf.clear()
                    try:
                        res = interp.run_source(source)
                        if res is not None:
                            print(interp._format_value(res))
                    except (MiraPGLError, LexerError, ParseError) as err:
                        print(f"[MIRAPGL {type(err).__name__}] {err}")
                    continue
            buf.append(line)
            continue

        buf.append(line)
        if _repl_line_opens_block(line) or _repl_unclosed_delims(buf) > 0:
            continue

        source = "\n".join(buf)
        buf.clear()
        try:
            res = interp.run_source(source)
            if res is not None:
                print(interp._format_value(res))
        except (MiraPGLError, LexerError, ParseError) as err:
            print(f"[MIRAPGL {type(err).__name__}] {err}")

    if buf:
        source = "\n".join(buf)
        try:
            res = interp.run_source(source)
            if res is not None:
                print(interp._format_value(res))
        except (MiraPGLError, LexerError, ParseError) as err:
            print(f"[MIRAPGL {type(err).__name__}] {err}")
    return 0


def cmd_run(args: Sequence[str]) -> int:
    as_json = "--json" in args
    try:
        bools, _, pos = _parse_args(args, bool_flags=("--json", "--sandbox"))
        if not pos:
            raise _CLIError("Missing <file.mj>. Usage: mirapgl run <file.mj> [--json] [--sandbox]")
        if len(pos) > 1:
            raise _CLIError(f"Unexpected extra argument: {pos[1]!r}")
    except _CLIError as err:
        return _print_cli_error(err.message, as_json=as_json)
    return run_file(pos[0], as_json=bools["--json"], sandbox_mode=bools["--sandbox"])


def cmd_sandbox(args: Sequence[str]) -> int:
    as_json = "--json" in args
    try:
        bools, vals, pos = _parse_args(args, bool_flags=("--json",), value_flags=("--steps",))
        if not pos:
            raise _CLIError("Usage: mirapgl sandbox <file.mj> [--steps N] [--json]")
        if len(pos) > 1:
            raise _CLIError(f"Unexpected extra argument: {pos[1]!r}")
        steps_int = _parse_int_val(vals["--steps"][-1], "--steps", min_val=1) if vals["--steps"] else 10_000
        source = _read_source(pos[0])
    except _CLIError as err:
        return _print_cli_error(err.message, as_json=as_json, code=err.code, category=err.category)

    try:
        report = SandboxRunner(default_steps=steps_int).run(source)
    except (MiraPGLError, OSError, ValueError, json.JSONDecodeError) as err:
        return _print_cli_error(str(err), as_json=as_json)
    if bools["--json"]:
        print(
            json.dumps(
                {
                    "passed": report.passed,
                    "file": pos[0],
                    "steps_budget": report.steps_budget,
                    "energy_budget_j": report.energy_budget_j,
                    "elapsed_ms": report.elapsed_ms,
                    "output": report.output,
                    "error_type": report.error_type,
                    "error_message": report.error_message,
                    "mission_log": report.mission_log,
                    "dropped_bundles": report.dropped_bundles,
                },
                indent=2,
            )
        )
        return 0 if report.passed else 1

    for line in report.output:
        print(line)
    status = "PASS" if report.passed else f"FAIL ({report.error_type}: {report.error_message})"
    print(f"[SANDBOX] {status} | elapsed={report.elapsed_ms}ms | step_budget={report.steps_budget}")
    return 0 if report.passed else 1


def cmd_transport(args: Sequence[str]) -> int:
    if not args:
        return _print_cli_error("Usage: mirapgl transport <submit|list|promote> ...")
    sub = args[0]

    if sub == "submit":
        try:
            _, vals, pos = _parse_args(args[1:], value_flags=("--author", "--notes", "--steps"))
            if not pos:
                raise _CLIError("Usage: mirapgl transport submit <file.mj> [--author NAME] [--notes TEXT] [--steps N]")
            if len(pos) > 1:
                raise _CLIError(f"Unexpected extra argument: {pos[1]!r}")
            path = pos[0]
            author = vals["--author"][-1] if vals["--author"] else "developer"
            notes = vals["--notes"][-1] if vals["--notes"] else ""
            steps = _parse_int_val(vals["--steps"][-1], "--steps", min_val=1) if vals["--steps"] else None
            source = _read_source(path)
        except _CLIError as err:
            return _print_cli_error(err.message, code=err.code, category=err.category)

        try:
            env = EnvironmentManager()
            bundle = env.submit_candidate(
                source=source,
                source_name=os.path.basename(path),
                author=author,
                notes=notes,
                steps=steps,
            )
        except (MiraPGLError, OSError, ValueError, TypeError, json.JSONDecodeError) as err:
            return _print_cli_error(str(err))
        print(f"[TRANSPORT] {bundle.status} | id={bundle.bundle_id} | sha256={bundle.sha256[:12]}... | author={bundle.author}")
        if bundle.status == "REJECTED":
            rep = bundle.sandbox_report
            print(f"  reason: {rep.get('error_type')}: {rep.get('error_message')}", file=sys.stderr)
            return 1
        return 0

    if sub == "list":
        try:
            _, _, pos = _parse_args(args[1:])
            if pos:
                raise _CLIError(f"Unexpected positional argument: {pos[0]!r}")
        except _CLIError as err:
            return _print_cli_error(err.message)
        try:
            env = EnvironmentManager()
            bundles = env.list_bundles(include_archive=True)
        except (MiraPGLError, OSError, ValueError, TypeError, json.JSONDecodeError) as err:
            return _print_cli_error(str(err))
        if not bundles:
            print("[TRANSPORT] No bundles yet.")
            return 0
        for b in bundles:
            print(f"  {b.bundle_id:<22} {b.status:<9} v{b.version:<3} author={b.author:<10} sha={b.sha256[:10]}  {b.source_name}")
        return 0

    if sub == "promote":
        try:
            _, _, pos = _parse_args(args[1:])
            if len(pos) > 1:
                raise _CLIError(f"Unexpected extra argument: {pos[1]!r}")
        except _CLIError as err:
            return _print_cli_error(err.message)
        bundle_id = pos[0] if pos else None
        try:
            env = EnvironmentManager()
            bundle = env.promote(bundle_id)
            print(f"[LIVE] Promoted {bundle.bundle_id} (v{bundle.version}) from {bundle.author}")
            return 0
        except (MiraPGLError, OSError, ValueError, TypeError, json.JSONDecodeError) as err:
            print(f"[TRANSPORT BLOCKED] {err}", file=sys.stderr)
            return 1

    return _print_cli_error(f"Unknown transport subcommand: {sub}")


def cmd_live(args: Sequence[str]) -> int:
    sub = args[0] if args else "status"
    try:
        _, _, pos = _parse_args(args[1:] if args else ())
        if pos:
            raise _CLIError(f"Unexpected positional argument: {pos[0]!r}")
    except _CLIError as err:
        return _print_cli_error(err.message)

    if sub == "status":
        try:
            meta = EnvironmentManager().live_status()
        except (MiraPGLError, OSError, ValueError, TypeError, json.JSONDecodeError) as err:
            return _print_cli_error(str(err))
        if not meta:
            print("[LIVE] No active release deployed yet.")
            return 0
        print(
            f"[LIVE] v{meta['version']} | id={meta['bundle_id']} | author={meta['author']} "
            f"| sha={meta['sha256'][:12]}... | rollback_versions={meta['history_count']}"
        )
        return 0

    if sub == "run":
        try:
            EnvironmentManager().run_live(output_fn=print)
            return 0
        except (MiraPGLError, LexerError, ParseError, OSError, ValueError, TypeError, json.JSONDecodeError) as err:
            print(f"[LIVE ERROR] {err}", file=sys.stderr)
            return 1

    if sub == "rollback":
        try:
            meta = EnvironmentManager().rollback()
            print(f"[LIVE] Rolled back to v{meta['version']} ({meta['bundle_id']})")
            return 0
        except (MiraPGLError, OSError, ValueError, TypeError, json.JSONDecodeError) as err:
            print(f"[LIVE ERROR] {err}", file=sys.stderr)
            return 1

    return _print_cli_error(f"Unknown live subcommand: {sub}")


def cmd_bot_watch(args: Sequence[str]) -> int:
    try:
        bools, vals, pos = _parse_args(
            args,
            bool_flags=("--no-auto-promote",),
            value_flags=("--interval", "--author"),
        )
        if pos:
            raise _CLIError(f"Unexpected positional argument: {pos[0]!r}")
        interval = _parse_float_val(vals["--interval"][-1], "--interval", min_val=0.05) if vals["--interval"] else 2.0
        auto_promote = not bools["--no-auto-promote"]
        author = vals["--author"][-1] if vals["--author"] else "ai-bot"
    except _CLIError as err:
        return _print_cli_error(err.message)

    env = EnvironmentManager()
    print(f"[BOT-WATCH] Monitoring {env.sandbox_inbox} (auto_promote={auto_promote}, interval={interval}s)")
    try:
        while True:
            for b in env.process_inbox_once(auto_promote=auto_promote, author=author):
                print(f"[BOT-WATCH] {b.source_name} -> {b.status} ({b.bundle_id})")
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\n[BOT-WATCH] Stopped.")
    return 0


def cmd_check(args: Sequence[str]) -> int:
    as_json = "--json" in args
    try:
        bools, _, pos = _parse_args(
            args,
            bool_flags=(
                "--allow-parallel-processing",
                "--allow-parallel-loops",
                "--no-nested-loops",
                "--allow-nested-loops",
                "--flight-mode",
                "--skip-ram-check",
                "--sandbox",
                "--json",
            ),
        )
        if not pos:
            raise _CLIError(
                "Missing <file.mj>. Usage: mirapgl check <file.mj> [--allow-parallel-processing] [--no-nested-loops|--flight-mode] [--skip-ram-check] [--json]"
            )
        if len(pos) > 1:
            raise _CLIError(f"Unexpected extra argument: {pos[1]!r}")
        if bools["--allow-nested-loops"] and (bools["--no-nested-loops"] or bools["--flight-mode"]):
            raise _CLIError("Specify at most one of --allow-nested-loops or --no-nested-loops/--flight-mode")
        source = _read_source(pos[0])
    except _CLIError as err:
        return _print_cli_error(err.message, as_json=as_json, code=err.code, category=err.category)

    allow_parallel = bools["--allow-parallel-processing"] or bools["--allow-parallel-loops"]
    allow_nested = not (bools["--no-nested-loops"] or bools["--flight-mode"])
    check_ram = not bools["--skip-ram-check"]

    report = StaticSafetyChecker(
        allow_parallel_loops=allow_parallel,
        check_ram=check_ram,
        allow_nested_loops=allow_nested,
        sandbox_mode=bools["--sandbox"],
        file_path=pos[0],
    ).check_source(source)

    if bools["--json"]:
        print(report.to_json())
        return 0 if report.passed else 1

    for issue in report.issues:
        print(issue.format(), file=sys.stderr)
    status = "PASS" if report.passed else "FAIL"
    print(
        f"[SAFETY] {status} | bindings={report.bindings_analyzed} | loops={report.loops_mode} "
        f"| ram_avail={report.ram_available_mb}MB | ram_req={report.ram_required_mb}MB | zero_gc_compatible={report.zero_gc_compatible}"
    )
    return 0 if report.passed else 1


def cmd_lint(args: Sequence[str]) -> int:
    as_json = "--json" in args
    try:
        bools, _, pos = _parse_args(args, bool_flags=("--json",))
        if not pos:
            raise _CLIError("Missing <file.mj>. Usage: mirapgl lint <file.mj> [--json]")
        if len(pos) > 1:
            raise _CLIError(f"Unexpected extra argument: {pos[1]!r}")
        source = _read_source(pos[0])
    except _CLIError as err:
        return _print_cli_error(err.message, as_json=as_json, code=err.code, category=err.category)

    report = lint_source(source, file_path=pos[0])
    if bools["--json"]:
        print(report.to_json())
        return 0 if report.passed else 1

    for issue in report.issues:
        print(issue.format(), file=sys.stderr)
    status = "PASS" if report.passed else "FAIL"
    print(f"[LINT] {status} | issues={len(report.issues)} | bindings={report.bindings_analyzed}")
    return 0 if report.passed else 1


def cmd_fix(args: Sequence[str]) -> int:
    as_json = "--json" in args
    try:
        bools, _, pos = _parse_args(args, bool_flags=("--write", "--json"))
        if not pos:
            raise _CLIError("Missing <file.mj>. Usage: mirapgl fix <file.mj> [--write] [--json]")
        if len(pos) > 1:
            raise _CLIError(f"Unexpected extra argument: {pos[1]!r}")
        source = _read_source(pos[0])
    except _CLIError as err:
        return _print_cli_error(err.message, as_json=as_json, code=err.code, category=err.category)

    try:
        changed, diff = fix_file(pos[0], write=bools["--write"])
    except (OSError, UnicodeDecodeError, MiraPGLError, ValueError) as err:
        return _print_cli_error(str(err), as_json=as_json, code="PYR-ERR-0018", category="IO", file_path=pos[0])
    if bools["--json"]:
        print(
            json.dumps(
                {
                    "passed": True,
                    "file": pos[0],
                    "changed": changed,
                    "written": bool(bools["--write"] and changed),
                    "diff": diff,
                },
                indent=2,
            )
        )
        return 0

    if not changed:
        print(f"[FIX] No changes needed: {pos[0]}")
    elif bools["--write"]:
        print(f"[FIX] Updated: {pos[0]}")
    else:
        print(diff, end="" if diff.endswith("\n") else "\n")
        print(f"[FIX] Preview only (pass --write to apply to {pos[0]})")
    return 0


def cmd_test(args: Sequence[str]) -> int:
    as_json = "--json" in args
    try:
        bools, _, pos = _parse_args(args, bool_flags=("--json",))
        if len(pos) > 1:
            raise _CLIError("Usage: mirapgl test [path] [--json]")
        target = pos[0] if pos else None
    except _CLIError as err:
        return _print_cli_error(err.message, as_json=as_json)

    report = run_tests(target)
    if bools["--json"]:
        print(report.to_json())
        return 0 if report.passed else 1

    for res in report.results:
        tag = "PASS" if res.passed else "FAIL"
        print(f"  [{tag}] {res.file} :: {res.name} ({res.duration_ms}ms)")
        if not res.passed and res.error:
            err = res.error
            print(f"         [{err.get('code', 'ERR')}] Line {err.get('line', 0)}: {err.get('message', '')}", file=sys.stderr)
    status = "PASS" if report.passed else "FAIL"
    print(f"[TEST] {status} | {report.passed_count}/{report.total} passed ({len(report.files)} file(s))")
    return 0 if report.passed else 1


def cmd_debug(args: Sequence[str]) -> int:
    as_json = "--json" in args
    try:
        bools, vals, pos = _parse_args(
            args,
            bool_flags=("--trace", "--json"),
            value_flags=("--break", "--engine"),
        )
        if not pos:
            raise _CLIError("Missing <file.mj>. Usage: mirapgl debug <file.mj> [--trace] [--break LINE] [--engine interpreter|vm] [--json]")
        if len(pos) > 1:
            raise _CLIError(f"Unexpected extra argument: {pos[1]!r}")
        engine = vals["--engine"][-1] if vals["--engine"] else "interpreter"
        if engine not in ("interpreter", "vm"):
            raise _CLIError(f"Unsupported debug engine {engine!r} (expected 'interpreter' or 'vm')")
        breaks: List[int] = []
        for raw in vals["--break"]:
            for part in raw.split(","):
                part = part.strip()
                if not part:
                    continue
                breaks.append(_parse_int_val(part, "--break", min_val=1))
        source = _read_source(pos[0])
    except _CLIError as err:
        return _print_cli_error(err.message, as_json=as_json, code=err.code, category=err.category)

    captured: List[str] = []
    interactive = False if bools["--json"] else (bool(breaks))
    session = DebugSession(
        source,
        breakpoints=breaks,
        engine=engine,
        trace_enabled=True,
        file_path=pos[0],
        output_fn=captured.append if bools["--json"] else print,
        interactive=interactive,
    )
    report = session.run()

    if bools["--json"]:
        print(report.to_json())
        return 0 if report.passed else 1

    if bools["--trace"] or not breaks:
        print(f"[DEBUG] engine={report.engine} steps={report.steps} passed={report.passed}")
        for ev in report.trace:
            env_str = ", ".join(f"{k}={v}" for k, v in ev.env.items())
            print(f"  #{ev.step:<4d} L{ev.line:<4d} {ev.stmt:<18s} | {ev.source_line.strip():<38s} | {{{env_str}}}")
    if breaks and report.breakpoint_hits:
        print(f"[DEBUG] Breakpoint hits ({len(report.breakpoint_hits)}):")
        for hit in report.breakpoint_hits:
            env_str = ", ".join(f"{k}={v}" for k, v in hit.env.items())
            print(f"  * step={hit.step} L{hit.line} ({hit.stmt}) -> {{{env_str}}}")
    if not report.passed and report.error:
        print(f"[DEBUG ERROR] {report.error.get('code')} Line {report.error.get('line')}: {report.error.get('message')}", file=sys.stderr)
    return 0 if report.passed else 1


def cmd_vm(args: Sequence[str]) -> int:
    as_json = "--json" in args
    try:
        bools, _, pos = _parse_args(args, bool_flags=("--json",))
        if not pos:
            raise _CLIError("Missing <file.mj>. Usage: mirapgl vm <file.mj> [--json]")
        if len(pos) > 1:
            raise _CLIError(f"Unexpected extra argument: {pos[1]!r}")
        source = _read_source(pos[0])
    except _CLIError as err:
        return _print_cli_error(err.message, as_json=as_json, code=err.code, category=err.category)

    captured: List[str] = []
    out_fn = captured.append if bools["--json"] else print
    base_dir = os.path.dirname(os.path.abspath(pos[0])) or "."
    try:
        MiraPGLVM(output_fn=out_fn, base_dir=base_dir).run_source(source, file_path=pos[0])
        if bools["--json"]:
            print(json.dumps({"passed": True, "engine": "vm", "file": pos[0], "output": captured, "diagnostics": []}, indent=2))
        return 0
    except VMUnsupported:
        return run_file(pos[0], as_json=bools["--json"])
    except (MiraPGLError, LexerError, ParseError) as err:
        diag = err.to_diagnostic()
        diag.file_path = pos[0]
        if bools["--json"]:
            print(
                json.dumps(
                    {
                        "passed": False,
                        "engine": "vm",
                        "file": pos[0],
                        "output": captured,
                        "diagnostics": [diag.to_dict()],
                        "error": str(err),
                    },
                    indent=2,
                )
            )
        else:
            print(f"[MIRAPGL VM {type(err).__name__}] {err}", file=sys.stderr)
        return 1


def cmd_build(args: Sequence[str]) -> int:
    try:
        _, vals, pos = _parse_args(args, value_flags=("--target", "--out"))
        if not pos:
            raise _CLIError("Usage: mirapgl build <file.mj> [--target rust] [--out DIR]")
        if len(pos) > 1:
            raise _CLIError(f"Unexpected extra argument: {pos[1]!r}")
        target = vals["--target"][-1] if vals["--target"] else "rust"
        if target != "rust":
            raise _CLIError(f"Unsupported build target: {target} (supported: rust)")
        out_dir = vals["--out"][-1] if vals["--out"] else os.path.join("build", "rust_app")
        source = _read_source(pos[0])
    except _CLIError as err:
        return _print_cli_error(err.message, code=err.code, category=err.category)

    report = StaticSafetyChecker(file_path=pos[0]).check_source(source)
    if not report.passed:
        for issue in report.issues:
            print(issue.format(), file=sys.stderr)
        print("[BUILD BLOCKED] Fix static safety errors before Rust codegen.", file=sys.stderr)
        return 1
    try:
        rs_path = RustCodegen().write_crate(source, out_dir)
    except (MiraPGLError, LexerError, ParseError, OSError) as err:
        return _print_cli_error(f"Build failed: {err}")
    print(f"[BUILD] Emitted zero-GC Rust crate -> {rs_path}")
    print(f"[BUILD] Run `cargo build --release` inside {os.path.abspath(out_dir)} for native binary")
    return 0


def cmd_compile(args: Sequence[str]) -> int:
    try:
        _, vals, pos = _parse_args(args, value_flags=("-o",))
        if not pos:
            raise _CLIError("Usage: mirapgl compile <file.mj> [-o OUTPUT]")
        if len(pos) > 1:
            raise _CLIError(f"Unexpected extra argument: {pos[1]!r}")
        src_path = pos[0]
        out_path = vals["-o"][-1] if vals["-o"] else None
        source = _read_source(src_path)
    except _CLIError as err:
        return _print_cli_error(err.message, code=err.code, category=err.category)

    report = StaticSafetyChecker(file_path=src_path).check_source(source)
    if not report.passed:
        for issue in report.issues:
            print(issue.format(), file=sys.stderr)
        print("[COMPILE BLOCKED] Fix static safety errors before native compilation.", file=sys.stderr)
        return 1
    rustc = shutil.which("rustc")
    if not rustc:
        print("[COMPILE ERROR] 'rustc' not found on PATH. Install Rust or run on Ubuntu server.", file=sys.stderr)
        return 1
    try:
        rs_code = RustCodegen().emit_program(source)
    except (MiraPGLError, LexerError, ParseError) as err:
        return _print_cli_error(f"Codegen failed: {err}")
    out_bin = out_path or os.path.splitext(src_path)[0]
    fd, rs_tmp = tempfile.mkstemp(suffix=".rs", prefix="mirapgl_aot_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(rs_code)
        proc = subprocess.run([rustc, "-O", "-C", "strip=symbols", rs_tmp, "-o", out_bin], capture_output=True, text=True)
        if proc.returncode != 0:
            print(proc.stderr, file=sys.stderr)
            return proc.returncode
        print(f"[COMPILE] Native binary built -> {out_bin}")
        return 0
    finally:
        if os.path.exists(rs_tmp):
            os.remove(rs_tmp)


def cmd_pkg(args: Sequence[str]) -> int:
    if not args:
        return _print_cli_error("Usage: mirapgl pkg <init|add|list|catalog> [name]")
    sub = args[0]
    cwd = os.getcwd()
    if sub == "init":
        try:
            _, _, pos = _parse_args(args[1:])
            if len(pos) > 1:
                raise _CLIError(f"Unexpected extra argument: {pos[1]!r}")
        except _CLIError as err:
            return _print_cli_error(err.message)
        name = pos[0] if pos else os.path.basename(cwd)
        try:
            path = init_project(cwd, name=name)
        except (MiraPGLError, OSError, ValueError, json.JSONDecodeError) as err:
            return _print_cli_error(str(err))
        print(f"[PKG] Initialized {path}")
        return 0
    if sub == "add":
        try:
            _, _, pos = _parse_args(args[1:])
            if not pos:
                raise _CLIError("Usage: mirapgl pkg add <package_name>")
            if len(pos) > 1:
                raise _CLIError(f"Unexpected extra argument: {pos[1]!r}")
        except _CLIError as err:
            return _print_cli_error(err.message)
        try:
            info = add_package(cwd, pos[0])
            print(f"[PKG] Added {pos[0]}@{info['version']} (sha256={info['sha256'][:12]}...)")
            return 0
        except (MiraPGLError, ValueError, OSError, json.JSONDecodeError) as err:
            print(f"[PKG ERROR] {err}", file=sys.stderr)
            return 1
    if sub == "list":
        try:
            _, _, pos = _parse_args(args[1:])
            if pos:
                raise _CLIError(f"Unexpected positional argument: {pos[0]!r}")
        except _CLIError as err:
            return _print_cli_error(err.message)
        try:
            pkgs = list_packages(cwd)
        except (MiraPGLError, OSError, ValueError, json.JSONDecodeError) as err:
            print(f"[PKG ERROR] {err}", file=sys.stderr)
            return 1
        if not pkgs:
            print("[PKG] No packages installed.")
            return 0
        for p in pkgs:
            print(
                f"  {p.get('name', '?'):<12} {p.get('version', '?'):<8} "
                f"sha={str(p.get('sha256', ''))[:10]}  {p.get('description', '')}"
            )
        return 0
    if sub == "catalog":
        try:
            _, _, pos = _parse_args(args[1:])
            if pos:
                raise _CLIError(f"Unexpected positional argument: {pos[0]!r}")
        except _CLIError as err:
            return _print_cli_error(err.message)
        for p in catalog_packages():
            exports = ", ".join(p.get("exports", [])[:6])
            print(f"  {p['name']:<12} v{p['version']:<8} {p['desc']} (exports: {exports}...)")
        return 0
    return _print_cli_error(f"Unknown pkg subcommand: {sub}")


def cmd_new(args: Sequence[str]) -> int:
    from .scaffold import scaffold_web_app
    try:
        _, _, pos = _parse_args(args, bool_flags=("--web",))
        if not pos:
            raise _CLIError("Usage: mirapgl new <app_name> [--web]")
        if len(pos) > 1:
            raise _CLIError(f"Unexpected extra argument: {pos[1]!r}")
    except _CLIError as err:
        return _print_cli_error(err.message)
    name = pos[0]
    try:
        app_dir = scaffold_web_app(name, name)
    except (MiraPGLError, OSError, ValueError, json.JSONDecodeError) as err:
        return _print_cli_error(f"Failed to scaffold app '{name}': {err}", code="PYR-ERR-0018", category="IO")
    print(f"[NEW] Scaffolded MiraPGL web app at {app_dir}")
    print(f"      Run: cd {name} && python3 app/server.py")
    return 0


def cmd_doctor(args: Sequence[str]) -> int:
    from .safety import get_available_ram_mb
    try:
        _, _, pos = _parse_args(args)
        if pos:
            raise _CLIError(f"Unexpected positional argument: {pos[0]!r}")
    except _CLIError as err:
        return _print_cli_error(err.message)
    print(format_versions())
    print("\nToolchain Health Check:")
    for tool in ("python3", "python", "mirapgl", "rustc", "cargo", "g++", "node", "pm2"):
        found = shutil.which(tool)
        print(f"  {tool:<10}: {'OK (' + found + ')' if found else 'missing'}")
    print(f"  avail_ram : {get_available_ram_mb()} MB")
    return 0


def cmd_fmt(args: Sequence[str]) -> int:
    try:
        bools, _, files = _parse_args(args, bool_flags=("--check",))
        if not files:
            raise _CLIError("Missing <file.mj>. Usage: mirapgl fmt <file.mj>... [--check]")
    except _CLIError as err:
        return _print_cli_error(err.message)

    check_only = bools["--check"]
    changed = 0
    for path in files:
        try:
            _ = _read_source(path)
            already_ok = format_file(path, check_only=check_only)
        except (_CLIError, UnicodeDecodeError, OSError) as err:
            msg = err.message if isinstance(err, _CLIError) else str(err)
            return _print_cli_error(msg)
        if not already_ok:
            changed += 1
            if check_only:
                print(f"[FMT] Would reformat: {path}")
            else:
                print(f"[FMT] Formatted: {path}")
        else:
            print(f"[FMT] Already formatted: {path}")
    return 1 if (check_only and changed > 0) else 0


def _fallback_ai_spec_json() -> Dict[str, Any]:
    return {
        "name": "MiraPGL",
        "versions": MODE_VERSIONS,
        "units": sorted(UNIT_DEFS.keys()),
        "builtins": {k: v for k, v in sorted(BUILTIN_SIGNATURES.items())},
        "packages": [p["name"] for p in catalog_packages()],
        "rules": [
            "Use 4-space indentation; colon ':' on block headers is optional.",
            "Declare variables with `let x = ...` or `const K = ...` (or `create variable` / `create constant`).",
            "Physical quantities attach units directly to numbers (e.g., `100 km`, `3.72 m/s2`).",
            "Use `require cond, msg` / `ensure cond, msg` for formal contracts.",
            "Use `try: ... catch err: ...` for recoverable errors (BudgetError always propagates).",
        ],
    }


def _fallback_ai_spec_markdown() -> str:
    spec = _fallback_ai_spec_json()
    units = ", ".join(spec["units"])
    pkgs = ", ".join(spec["packages"])
    rules = "\n".join(f"- {r}" for r in spec["rules"])
    return (
        f"# MiraPGL AI Code Generation Guide (v{_VER})\n\n"
        f"## Core Rules\n{rules}\n\n"
        f"## Supported Units\n`{units}`\n\n"
        f"## Built-in Commercial Modules (`use <pkg>`)\n`{pkgs}`\n\n"
        f"## Built-in Functions ({len(spec['builtins'])})\n"
        + ", ".join(f"`{k}`" for k in spec["builtins"])
        + "\n"
    )


def cmd_ai_spec(args: Sequence[str]) -> int:
    try:
        bools, _, pos = _parse_args(args, bool_flags=("--json", "--markdown"))
        if pos:
            raise _CLIError("Usage: mirapgl ai-spec [--json|--markdown]")
        if bools["--json"] and bools["--markdown"]:
            raise _CLIError("Specify at most one of --json or --markdown")
    except _CLIError as err:
        return _print_cli_error(err.message)

    if bools["--json"]:
        try:
            data = load_spec("ai_spec.json")
            print(json.dumps(data, indent=2))
        except Exception:
            print(json.dumps(_fallback_ai_spec_json(), indent=2))
        return 0

    guide_path = os.path.join(_repo_root(), "PROMPT_GUIDE.md")
    if os.path.isfile(guide_path):
        try:
            with open(guide_path, "r", encoding="utf-8") as f:
                print(f.read(), end="")
            return 0
        except OSError:
            pass
    print(_fallback_ai_spec_markdown(), end="")
    return 0


def cmd_server(args: Sequence[str]) -> int:
    try:
        _, vals, pos = _parse_args(args, value_flags=("--host", "--port"))
        if pos:
            raise _CLIError(f"Unexpected positional argument: {pos[0]!r}")
        if vals["--port"]:
            _parse_int_val(vals["--port"][-1], "--port", min_val=1, max_val=65535)
    except _CLIError as err:
        return _print_cli_error(err.message)

    from server.mirapgl_server import main as server_main
    prev_argv = sys.argv
    try:
        sys.argv = ["mirapgl_server.py"] + list(args)
        server_main()
        return 0
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 0
    finally:
        sys.argv = prev_argv


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    if not args or args[0] == "repl":
        return run_repl()

    cmd = args[0]
    if cmd in ("--help", "-h", "help"):
        print(HELP_TEXT)
        return 0

    if len(args) > 1 and ("--help" in args[1:] or "-h" in args[1:]):
        print(HELP_TEXT)
        return 0

    if cmd == "--demo":
        return run_file(os.path.join(_repo_root(), "examples", "mars_rover.mj"))
    if cmd in ("version", "--version"):
        try:
            bools, _, pos = _parse_args(args[1:], bool_flags=("--json",))
            if pos:
                raise _CLIError(f"Unexpected positional argument: {pos[0]!r}")
        except _CLIError as err:
            return _print_cli_error(err.message, as_json="--json" in args[1:])
        if bools["--json"]:
            print(json.dumps(MODE_VERSIONS, indent=2))
        else:
            print(format_versions())
        return 0
    if cmd == "dry-check":
        try:
            _, _, pos = _parse_args(args[1:])
            if pos:
                raise _CLIError(f"Unexpected positional argument: {pos[0]!r}")
        except _CLIError as err:
            return _print_cli_error(err.message)
        from .dry_check import run_dry_check
        found = run_dry_check(_repo_root())
        if found:
            for item in found:
                print(f"[DRY FAIL] {item}", file=sys.stderr)
            return 1
        print("[DRY PASS] All single-source-of-truth & unique ID checks passed (0 duplicates detected).")
        return 0
    if cmd == "run":
        return cmd_run(args[1:])
    if cmd == "lint":
        return cmd_lint(args[1:])
    if cmd == "fix":
        return cmd_fix(args[1:])
    if cmd == "test":
        return cmd_test(args[1:])
    if cmd == "debug":
        return cmd_debug(args[1:])
    if cmd == "lsp":
        try:
            _, _, pos = _parse_args(args[1:])
            if pos:
                raise _CLIError(f"Unexpected positional argument: {pos[0]!r}")
        except _CLIError as err:
            return _print_cli_error(err.message)
        return serve_stdio()
    if cmd == "ai-spec":
        return cmd_ai_spec(args[1:])
    if cmd == "compile":
        return cmd_compile(args[1:])
    if cmd == "new":
        return cmd_new(args[1:])
    if cmd == "doctor":
        return cmd_doctor(args[1:])
    if cmd == "fmt":
        return cmd_fmt(args[1:])
    if cmd == "check":
        return cmd_check(args[1:])
    if cmd == "vm":
        return cmd_vm(args[1:])
    if cmd == "build":
        return cmd_build(args[1:])
    if cmd == "pkg":
        return cmd_pkg(args[1:])
    if cmd == "sandbox":
        return cmd_sandbox(args[1:])
    if cmd == "transport":
        return cmd_transport(args[1:])
    if cmd == "live":
        return cmd_live(args[1:])
    if cmd == "bot-watch":
        return cmd_bot_watch(args[1:])
    if cmd == "server":
        return cmd_server(args[1:])

    if cmd.startswith("-"):
        return _print_cli_error(f"Unknown option: '{cmd}'. Run 'mirapgl --help' for usage.")

    return cmd_run(args)


if __name__ == "__main__":
    raise SystemExit(main())
