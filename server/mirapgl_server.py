"""
MiraPGL Commercial Web Studio, Safety Checker & Visual Simulator Server
Zero-dependency HTTP server featuring:
  - Strict HTTP validation (Content-Length, 2 MB body cap, JSON & steps bounds)
  - Sandboxed execution across /api/simulate, /api/vm, /api/trace, /api/native, /api/aot
  - Structured diagnostic JSON responses (zero HTTP 500s / zero raw Python tracebacks)
  - Lint (/api/lint), Test Runner (/api/test), Execution Tracer (/api/trace), AI Spec (/api/ai-spec)
  - Built-in HTML5 Canvas Visual Simulator
"""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from mirapgl import (
    EnvironmentManager,
    Interpreter,
    Lexer,
    LexerError,
    MODE_VERSIONS,
    MiraPGLError,
    MiraPGLVM,
    ParseError,
    Parser,
    RustCodegen,
    SandboxRunner,
    StaticSafetyChecker,
    VMUnsupported,
)
from mirapgl import ast_nodes as ast
from mirapgl.fmt import format_source
from mirapgl.runtime import BudgetContext
from mirapgl.safety import estimate_required_ram_mb, get_available_ram_mb
from mirapgl.spec_loader import load_spec
from mirapgl.stdlib import format_mira_value

MAX_BODY_BYTES = 2_097_152  # 2 MB
MAX_STEPS = 1_000_000
MAX_TRACE_EVENTS = 2_000


class _HttpInputError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _json_response(handler: BaseHTTPRequestHandler, code: int, payload: dict):
    body = json.dumps(payload, indent=2).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _read_json(handler: BaseHTTPRequestHandler) -> dict:
    raw_len = handler.headers.get("Content-Length")
    if raw_len is None or not str(raw_len).strip():
        raise _HttpInputError(400, "Missing Content-Length header")
    try:
        length = int(str(raw_len).strip())
    except ValueError as exc:
        raise _HttpInputError(400, "Invalid non-integer Content-Length header") from exc
    if length < 0:
        raise _HttpInputError(400, "Negative Content-Length header is not allowed")
    if length > MAX_BODY_BYTES:
        raise _HttpInputError(413, f"Request body exceeds {MAX_BODY_BYTES} bytes (2 MB) limit")

    raw_bytes = handler.rfile.read(length) if length > 0 else b"{}"
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _HttpInputError(400, f"Request body must be valid UTF-8: {exc}") from exc

    try:
        parsed = json.loads(text or "{}")
    except json.JSONDecodeError as exc:
        raise _HttpInputError(400, f"Invalid JSON: {exc}") from exc

    if not isinstance(parsed, dict):
        raise _HttpInputError(400, "JSON request body must be an object")
    return parsed


def _validate_steps(data: dict, default: int = 10_000) -> int:
    if "steps" not in data or data["steps"] is None:
        return default
    val = data["steps"]
    if isinstance(val, bool) or not isinstance(val, int):
        raise _HttpInputError(400, f"'steps' must be an integer in [1, {MAX_STEPS}]")
    if val < 1 or val > MAX_STEPS:
        raise _HttpInputError(400, f"'steps' must be between 1 and {MAX_STEPS}, got {val}")
    return val


def _extract_sim_frames(lines: List[str]) -> List[dict]:
    frames = []
    for line in lines:
        if line.startswith("SIM_FRAME "):
            try:
                frames.append(json.loads(line[len("SIM_FRAME "):]))
            except Exception:
                pass
    return frames


def _diagnostic_payload(err: MiraPGLError) -> dict:
    return err.to_diagnostic().to_dict()


def _safety_check_opts(check_opts: dict, *, sandbox_mode: bool = True) -> dict:
    return {
        "allow_parallel_loops": bool(check_opts.get("allow_parallel_loops", False)),
        "check_ram": bool(check_opts.get("check_ram", True)),
        "allow_nested_loops": bool(check_opts.get("allow_nested_loops", True)),
        "sandbox_mode": sandbox_mode,
    }


def _make_safety_checker(check_opts: dict, *, sandbox_mode: bool = True) -> StaticSafetyChecker:
    return StaticSafetyChecker(**_safety_check_opts(check_opts, sandbox_mode=sandbox_mode))


def _run_native_binary(code: str, check_opts: dict, timeout_s: int = 5) -> dict:
    native_ver = MODE_VERSIONS.get("native-bin", "1.0.0")
    try:
        rep = _make_safety_checker(check_opts, sandbox_mode=True).check_source(code)
    except (LexerError, ParseError, MiraPGLError) as err:
        return {
            "mode": "pre_flight_blocked",
            "passed": False,
            "error": str(err),
            "diagnostic": _diagnostic_payload(err),
        }

    if not rep.passed:
        return {
            "mode": "pre_flight_blocked",
            "passed": False,
            "ram_available_mb": rep.ram_available_mb,
            "ram_required_mb": rep.ram_required_mb,
            "ram_ok": rep.ram_ok,
            "loops_mode": rep.loops_mode,
            "issues": [str(i) for i in rep.issues],
            "diagnostics": [i.to_diagnostic().to_dict() for i in rep.issues],
            "error": "; ".join(str(i) for i in rep.issues),
        }

    mirapgl_bin = shutil.which("mirapgl")
    if not mirapgl_bin:
        return {
            "mode": f"native_rust_bin_v{native_ver}",
            "passed": False,
            "error": "Native binary 'mirapgl' not found on this host",
        }

    fd, tmp_path = tempfile.mkstemp(suffix=".mj", prefix="mirapgl_web_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(code)
        sandbox_env = dict(os.environ)
        sandbox_env["MIRAPGL_NO_FILE_IO"] = "1"
        proc = subprocess.run(
            [mirapgl_bin, tmp_path],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            env=sandbox_env,
        )
        out_lines = proc.stdout.splitlines()
        return {
            "mode": f"native_rust_bin_v{native_ver}",
            "passed": proc.returncode == 0,
            "exit_code": proc.returncode,
            "ram_available_mb": rep.ram_available_mb,
            "ram_required_mb": rep.ram_required_mb,
            "ram_ok": rep.ram_ok,
            "loops_mode": rep.loops_mode,
            "output": out_lines,
            "sim_frames": _extract_sim_frames(out_lines),
            "stderr": proc.stderr.strip() or None,
        }
    except subprocess.TimeoutExpired:
        return {
            "mode": f"native_rust_bin_v{native_ver}",
            "passed": False,
            "error": f"Execution timed out after {timeout_s}s",
        }
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def _run_aot_compiled(code: str, check_opts: dict, timeout_s: int = 10) -> dict:
    aot_ver = MODE_VERSIONS.get("rust-backend", "1.0.0")
    try:
        rep = _make_safety_checker(check_opts, sandbox_mode=True).check_source(code)
    except (LexerError, ParseError, MiraPGLError) as err:
        return {
            "mode": "pre_flight_blocked",
            "passed": False,
            "error": str(err),
            "diagnostic": _diagnostic_payload(err),
        }

    if not rep.passed:
        return {
            "mode": "pre_flight_blocked",
            "passed": False,
            "ram_available_mb": rep.ram_available_mb,
            "ram_required_mb": rep.ram_required_mb,
            "ram_ok": rep.ram_ok,
            "loops_mode": rep.loops_mode,
            "issues": [str(i) for i in rep.issues],
            "diagnostics": [i.to_diagnostic().to_dict() for i in rep.issues],
            "error": "; ".join(str(i) for i in rep.issues),
        }

    rustc = shutil.which("rustc")
    if not rustc:
        return {"mode": "aot_unavailable", "passed": False, "error": "'rustc' not found on this server"}

    try:
        rs_code = RustCodegen().emit_program(code)
    except (LexerError, ParseError, MiraPGLError) as err:
        return {
            "mode": f"aot_compiled_v{aot_ver}",
            "passed": False,
            "error": str(err),
            "diagnostic": _diagnostic_payload(err),
        }

    fd, rs_tmp = tempfile.mkstemp(suffix=".rs", prefix="mirapgl_aot_")
    bin_tmp = rs_tmp[:-3]
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(rs_code)
        tc0 = time.perf_counter()
        cproc = subprocess.run(
            [rustc, "-O", "-C", "strip=symbols", rs_tmp, "-o", bin_tmp],
            capture_output=True,
            text=True,
            timeout=30,
        )
        compile_ms = round((time.perf_counter() - tc0) * 1000.0, 2)
        if cproc.returncode != 0:
            fallback = _run_native_binary(code, check_opts, timeout_s=timeout_s)
            fallback["mode"] = "native_rust_bin_fallback"
            fallback["aot_compile_ms"] = compile_ms
            fallback["aot_fallback_reason"] = (
                cproc.stderr.strip().splitlines()[0] if cproc.stderr.strip() else "RustCodegen unsupported construct"
            )
            return fallback
        bin_kb = round(os.path.getsize(bin_tmp) / 1024.0, 1)
        tr0 = time.perf_counter()
        sandbox_env = dict(os.environ)
        sandbox_env["MIRAPGL_NO_FILE_IO"] = "1"
        rproc = subprocess.run([bin_tmp], capture_output=True, text=True, timeout=timeout_s, env=sandbox_env)
        run_ms = round((time.perf_counter() - tr0) * 1000.0, 2)
        out_lines = rproc.stdout.splitlines()
        return {
            "mode": f"aot_compiled_v{aot_ver}",
            "passed": rproc.returncode == 0,
            "exit_code": rproc.returncode,
            "compile_ms": compile_ms,
            "run_ms": run_ms,
            "binary_kb": bin_kb,
            "ram_available_mb": rep.ram_available_mb,
            "ram_required_mb": rep.ram_required_mb,
            "ram_ok": rep.ram_ok,
            "loops_mode": rep.loops_mode,
            "output": out_lines,
            "sim_frames": _extract_sim_frames(out_lines),
            "stderr": rproc.stderr.strip() or None,
        }
    except subprocess.TimeoutExpired:
        return {"mode": f"aot_compiled_v{aot_ver}", "passed": False, "error": f"Execution timed out after {timeout_s}s"}
    finally:
        for p in (rs_tmp, bin_tmp):
            if os.path.exists(p):
                os.remove(p)


def _run_sandboxed_interp(code: str, steps: int, trace_events: Optional[List[dict]] = None) -> dict:
    output: List[str] = []

    def _hook(node: ast.Node, env: Any) -> None:
        if trace_events is None or len(trace_events) >= MAX_TRACE_EVENTS:
            return
        locals_snap: Dict[str, str] = {}
        try:
            for k, v in env.values.items():
                if not callable(v):
                    locals_snap[k] = format_mira_value(v)
        except Exception:
            pass
        trace_events.append({
            "step": len(trace_events) + 1,
            "line": getattr(node, "line", 0),
            "stmt": type(node).__name__,
            "locals": locals_snap,
        })

    interp = Interpreter(
        output_fn=output.append,
        sandbox_mode=True,
        trace_hook=_hook if trace_events is not None else None,
    )
    interp.budget_stack.append(BudgetContext(energy_remaining=None, steps_remaining=steps))
    t0 = time.perf_counter()
    try:
        interp.run_source(code)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return {
            "passed": True,
            "elapsed_ms": elapsed_ms,
            "steps_budget": steps,
            "output": output,
            "sim_frames": _extract_sim_frames(output),
            "error_type": None,
            "error_message": None,
        }
    except (LexerError, ParseError, MiraPGLError) as err:
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return {
            "passed": False,
            "elapsed_ms": elapsed_ms,
            "steps_budget": steps,
            "output": output,
            "sim_frames": _extract_sim_frames(output),
            "error_type": type(err).__name__,
            "error_message": str(err),
            "diagnostic": _diagnostic_payload(err),
        }
    finally:
        interp.budget_stack.clear()


def _run_sandboxed_tests(code: str, steps: int) -> dict:
    try:
        tokens = Lexer(code).tokenize()
        program = Parser(tokens, source=code).parse()
    except (LexerError, ParseError, MiraPGLError) as err:
        return {
            "passed": False,
            "total": 0,
            "passed_count": 0,
            "failed_count": 1,
            "tests": [],
            "error": str(err),
            "diagnostic": _diagnostic_payload(err),
        }

    setup_stmts = [s for s in program.body if not isinstance(s, ast.TestStmt)]
    test_stmts = [s for s in program.body if isinstance(s, ast.TestStmt)]
    results: List[dict] = []
    passed_count = 0
    failed_count = 0

    for tnode in test_stmts:
        t_out: List[str] = []
        interp = Interpreter(output_fn=t_out.append, sandbox_mode=True)
        interp.context.set_source(code, file_path="<test>")
        interp.budget_stack.append(BudgetContext(energy_remaining=None, steps_remaining=steps))
        t0 = time.perf_counter()
        try:
            interp.exec_block(setup_stmts, interp.global_env)
            interp.exec_block(tnode.body, interp.global_env)
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            passed_count += 1
            results.append({
                "name": tnode.name,
                "line": tnode.line,
                "passed": True,
                "elapsed_ms": elapsed_ms,
                "output": t_out,
                "error": None,
            })
        except (LexerError, ParseError, MiraPGLError) as err:
            interp.context.enrich_error(err, tnode.line)
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            failed_count += 1
            results.append({
                "name": tnode.name,
                "line": tnode.line,
                "passed": False,
                "elapsed_ms": elapsed_ms,
                "output": t_out,
                "error": str(err),
                "diagnostic": _diagnostic_payload(err),
            })
        finally:
            interp.budget_stack.clear()

    return {
        "passed": failed_count == 0,
        "total": len(results),
        "passed_count": passed_count,
        "failed_count": failed_count,
        "tests": results,
    }


_FALLBACK_EXAMPLES: Dict[str, str] = {
    "dog_playing.mj": """# Visual Simulation: Dog Playing in the Ground (MiraPGL)
mission "Dog Playing in Ground":
    create variable dog_x = 60
    create variable dog_y = 0
    create variable ball_x = 520
    create variable step = 0

    while step < 28:
        update step = step + 1
        update dog_x = dog_x + 18
        if dog_x > 540:
            update dog_x = 60
        update ball_x = ball_x - 14
        if ball_x < 60:
            update ball_x = 560

        if step % 2 == 0:
            update dog_y = 32
        else:
            update dog_y = 0

        create variable frame = {"scene": "dog", "x": dog_x, "y": dog_y, "ball_x": ball_x, "label": "Buddy playing"}
        show "SIM_FRAME " + json_encode(frame)

    show "Simulation complete! Steps:", step
""",
    "calculator.mj": """# MiraPGL Calculator App v1.0
fn calc(op, a, b):
    if op == "+":
        return a + b
    elif op == "-":
        return a - b
    elif op == "*":
        return a * b
    elif op == "/":
        require b != 0, "Cannot divide by zero"
        return a / b
    elif op == "%":
        require b != 0, "Cannot modulo by zero"
        return a % b
    else:
        fail "Unknown operator"

mission "MiraPGL Safe Calculator":
    print("12 + 30 =", calc("+", 12, 30))
    print("100 - 37 =", calc("-", 100, 37))
    print("9 * 8 =", calc("*", 9, 8))
    print("84 / 4 =", calc("/", 84, 4))
    print("17 % 5 =", calc("%", 17, 5))

    let distance = 150 km
    let time = 2.5 hr
    let speed = calc("/", distance, time)
    print("Speed (150 km / 2.5 hr) =", speed.to("kmh"))

    let mars_weight = calc("*", 899 kg, 3.72 m/s2)
    print("Mars weight (899 kg * 3.72 m/s2) =", mars_weight)

    let memory = tmr(calc("+", 250 Wh, 170 Wh), "calc_mem")
    inject_fault(memory, 1, -9999 Wh)
    print("Memory after cosmic ray flip:", read(memory), "| healed:", memory.healed)
""",
    "mars_descent_visual.mj": """# Visual Simulation: Mars Lander Powered Descent (MiraPGL)
mission "Mars Descent Visual":
    create variable alt = 120
    create variable step = 0
    while step < 20:
        update step = step + 1
        update alt = clamp(alt - 6.5, 0, 120)
        create variable frame = {"scene": "mars", "alt": alt, "label": "ARES-7 Descending"}
        show "SIM_FRAME " + json_encode(frame)
    show "Touchdown! Final altitude:", alt, "meters"
""",
}


def _load_example(filename: str) -> str:
    """Single source of truth: read samples from examples/*.mj with wheel-safe fallback."""
    candidates: List[Path] = [
        Path(ROOT_DIR) / "examples" / filename,
        Path(sys.prefix) / "share" / "mirapgl" / "examples" / filename,
    ]
    data_root = sysconfig.get_path("data")
    if data_root:
        data_candidate = Path(data_root) / "share" / "mirapgl" / "examples" / filename
        if data_candidate not in candidates:
            candidates.append(data_candidate)
    for candidate in candidates:
        if candidate.is_file():
            with open(candidate, "r", encoding="utf-8") as f:
                return f.read()
    return _FALLBACK_EXAMPLES.get(filename, "")


def _registry_id_count() -> int:
    reg = load_spec("registry.json")
    return sum(len(v) for v in reg.values() if isinstance(v, dict))


def _load_ai_spec() -> Optional[dict]:
    try:
        spec = load_spec("ai_spec.json")
        return spec if isinstance(spec, dict) else None
    except FileNotFoundError:
        return None


DOG_SAMPLE = _load_example("dog_playing.mj")
CALC_SAMPLE = _load_example("calculator.mj")
MARS_SAMPLE = _load_example("mars_descent_visual.mj")

DASHBOARD_HTML = (
    """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>MiraPGL — Commercial Studio &amp; Visual Simulator</title>
<style>
  body { font-family: system-ui, -apple-system, sans-serif; background: #0b1120; color: #e2e8f0; max-width: 1080px; margin: 18px auto; padding: 0 16px; }
  header { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
  h1 { color: #38bdf8; margin: 0; font-size: 24px; }
  .badge { background: #1e293b; color: #38bdf8; border: 1px solid #334155; border-radius: 999px; padding: 3px 10px; font-size: 12px; font-weight: 600; }
  .sub { color: #94a3b8; font-size: 13px; margin-bottom: 12px; }
  textarea { width: 100%; height: 270px; background: #0f172a; color: #f8fafc; border: 1px solid #334155; border-radius: 8px; padding: 14px; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 13.5px; line-height: 1.5; box-sizing: border-box; resize: vertical; }
  .row { display: flex; gap: 8px; margin: 10px 0; flex-wrap: wrap; align-items: center; }
  .opts { background: #0f172a; border: 1px solid #1e293b; border-radius: 8px; padding: 8px 12px; font-size: 13px; color: #cbd5e1; }
  .opts label { margin-right: 16px; cursor: pointer; display: inline-flex; align-items: center; gap: 6px; }
  button { background: #0284c7; color: #fff; border: none; padding: 8px 14px; border-radius: 6px; cursor: pointer; font-weight: 600; font-size: 13px; }
  button:hover { opacity: 0.92; }
  button.native { background: #ea580c; }
  button.fmt { background: #7c3aed; }
  button.go { background: #16a34a; }
  button.alt { background: #334155; }
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-top: 12px; }
  @media (max-width: 820px) { .grid { grid-template-columns: 1fr; } }
  canvas { width: 100%; height: 240px; background: #020617; border: 1px solid #334155; border-radius: 8px; display: block; }
  .label { color: #94a3b8; font-size: 12px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; margin: 10px 0 6px; }
  pre { background: #020617; border: 1px solid #1e293b; border-radius: 8px; padding: 12px; white-space: pre-wrap; font-size: 12.5px; min-height: 110px; max-height: 240px; overflow: auto; margin: 0; color: #d1fae5; }
  pre.err { color: #fca5a5; border-color: #7f1d1d; }
  pre.meta { color: #94a3b8; min-height: 40px; font-size: 12px; }
  .ram { font-size: 12px; color: #a7f3d0; margin-left: auto; }
  .gate { padding: 8px 14px; border-radius: 8px; font-weight: 700; font-size: 13px; display: inline-flex; align-items: center; gap: 8px; border: 1px solid #334155; background: #0f172a; color: #94a3b8; }
  .gate.green { background: #052e16; border-color: #16a34a; color: #4ade80; }
  .gate.red { background: #450a0a; border-color: #dc2626; color: #fca5a5; }
  button.logbtn { background: #334155; }
  button.logbtn.alert { background: #dc2626; color: #fff; box-shadow: 0 0 0 3px rgba(220,38,38,0.45); animation: pulse 1.2s infinite; }
  @keyframes pulse { 0%,100% { opacity: 1; } 50% { opacity: 0.72; } }
</style>
</head>
<body>
  <header>
    <h1>MiraPGL &mdash; A Bot Friend</h1>
    <span class="badge">MiraPGL v__MIRAPGL_VER__ &middot; __REG_COUNT__ Unique IDs &middot; Sandboxed Studio</span>
  </header>
  <div class="sub">Write or load a <code>.mj</code> program, format, lint, run safety checks, execute tests, inspect traces, and watch visual simulations live. <a data-id="PYR-UI-0027" href="/download/mirapgl" style="color:#38bdf8;">Download Linux binary</a>.</div>

  <div class="row">
    <button data-id="PYR-UI-0001" class="alt" onclick="loadSample('dog')">Load Dog Playing</button>
    <button data-id="PYR-UI-0002" class="alt" onclick="loadSample('mars')">Load Mars Landing</button>
    <button data-id="PYR-UI-0003" class="alt" onclick="loadSample('calc')">Load Calculator</button>
    <button data-id="PYR-UI-0004" class="fmt" onclick="formatCode()">Format Code</button>
    <button data-id="PYR-UI-0005" class="alt" onclick="document.getElementById('code').value=''">Clear</button>
    <span data-id="PYR-UI-0017" id="ramBadge" class="ram">RAM: checking...</span>
  </div>

  <textarea data-id="PYR-UI-0018" id="code" spellcheck="false"></textarea>

  <div class="row opts">
    <label><input data-id="PYR-UI-0006" type="checkbox" id="strictNoNested"> Strict flight-mode (block nested loops)</label>
    <label><input data-id="PYR-UI-0007" type="checkbox" id="allowParallel"> Allow parallel processing (default: sequential processing)</label>
    <label><input data-id="PYR-UI-0008" type="checkbox" id="checkRam" checked> Check RAM before running</label>
  </div>

  <div class="row">
    <button data-id="PYR-UI-0009" class="native" onclick="callApi('/api/aot')">Run AOT Compiled</button>
    <button data-id="PYR-UI-0010" class="alt" onclick="callApi('/api/native')">Run Native Interp</button>
    <button data-id="PYR-UI-0011" class="alt" onclick="callApi('/api/simulate')">Run Sandbox</button>
    <button data-id="PYR-UI-0012" class="alt" onclick="callApi('/api/check')">Check Safety (mirapgl_check)</button>
    <button data-id="PYR-UI-0013" class="alt" onclick="callApi('/api/vm')">Run Bytecode VM</button>
    <button data-id="PYR-UI-0023" class="alt" onclick="callApi('/api/lint')">Lint</button>
    <button data-id="PYR-UI-0024" class="alt" onclick="callApi('/api/test')">Run Tests</button>
    <button data-id="PYR-UI-0025" class="alt" onclick="callApi('/api/trace')">Trace</button>
    <button data-id="PYR-UI-0014" class="go" onclick="callApi('/api/transport/submit')">Submit to Transport</button>
    <button data-id="PYR-UI-0015" class="alt" onclick="getApi('/api/version')">Versions</button>
    <button data-id="PYR-UI-0026" class="alt" onclick="getApi('/api/ai-spec')">AI Spec</button>
  </div>

  <div class="row">
    <span data-id="PYR-UI-0019" id="gateBadge" class="gate">mirapgl_check: waiting</span>
    <button data-id="PYR-UI-0016" id="logBtn" class="logbtn" onclick="openLog()">View Error Log</button>
  </div>

  <div class="grid">
    <div>
      <div class="label">Visual Simulator</div>
      <canvas data-id="PYR-UI-0020" id="simCanvas" width="640" height="240"></canvas>
    </div>
    <div>
      <div class="label">Program Output</div>
      <pre data-id="PYR-UI-0021" id="out">Click "Run Sandbox" or "Run Bytecode VM" to check safety, RAM, and run.</pre>
    </div>
  </div>

  <div class="label" id="logSection">Safety / RAM / Error Log</div>
  <pre data-id="PYR-UI-0022" id="meta" class="meta">Ready.</pre>

<script>
const SAMPLES = { dog: __DOG_JSON__, mars: __MARS_JSON__, calc: __CALC_JSON__ };
let simTimer = null;

function loadSample(k) { document.getElementById('code').value = SAMPLES[k]; }
loadSample('dog');

function getOpts() {
  return {
    allow_nested_loops: !document.getElementById('strictNoNested').checked,
    allow_parallel_loops: document.getElementById('allowParallel').checked,
    check_ram: document.getElementById('checkRam').checked
  };
}

async function formatCode() {
  const code = document.getElementById('code').value;
  const r = await fetch('/api/fmt', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ code }) });
  const data = await r.json();
  if (data.formatted !== undefined) {
    document.getElementById('code').value = data.formatted;
    document.getElementById('meta').textContent = 'Formatted cleanly.';
  } else {
    document.getElementById('meta').textContent = JSON.stringify(data, null, 2);
  }
}

function drawDogScene(ctx, f) {
  ctx.fillStyle = '#38bdf8'; ctx.fillRect(0, 0, 640, 175);
  ctx.fillStyle = '#fde047'; ctx.beginPath(); ctx.arc(570, 44, 24, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = '#f8fafc'; ctx.beginPath(); ctx.arc(140, 48, 22, 0, Math.PI*2); ctx.arc(166, 48, 18, 0, Math.PI*2); ctx.arc(118, 52, 16, 0, Math.PI*2); ctx.fill();
  ctx.fillStyle = '#16a34a'; ctx.fillRect(0, 175, 640, 65);
  const bx = f.ball_x || 480;
  ctx.fillStyle = '#ef4444'; ctx.beginPath(); ctx.arc(bx, 170, 11, 0, Math.PI * 2); ctx.fill();
  const dx = f.x || 100, dy = 160 - (f.y || 0);
  ctx.fillStyle = '#92400e'; ctx.fillRect(dx - 22, dy - 16, 44, 22);
  ctx.fillRect(dx - 18, dy + 6, 8, 14); ctx.fillRect(dx + 10, dy + 6, 8, 14);
  ctx.beginPath(); ctx.arc(dx + 24, dy - 16, 13, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = '#451a03'; ctx.beginPath(); ctx.arc(dx + 28, dy - 26, 6, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = '#fff'; ctx.beginPath(); ctx.arc(dx + 29, dy - 18, 2.5, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = '#0f172a'; ctx.font = 'bold 14px system-ui'; ctx.fillText(f.label || 'Dog playing', 16, 26);
}

function drawMarsScene(ctx, f) {
  ctx.fillStyle = '#450a0a'; ctx.fillRect(0, 0, 640, 195);
  ctx.fillStyle = '#b45309'; ctx.fillRect(0, 195, 640, 45);
  const alt = Math.max(0, Math.min(120, Number(f.alt || 0)));
  const ly = 165 - alt;
  ctx.fillStyle = '#e2e8f0'; ctx.fillRect(300, ly, 40, 26);
  ctx.strokeStyle = '#94a3b8'; ctx.lineWidth = 3;
  ctx.beginPath(); ctx.moveTo(300, ly + 26); ctx.lineTo(288, ly + 36); ctx.moveTo(340, ly + 26); ctx.lineTo(352, ly + 36); ctx.stroke();
  if (alt > 1) { ctx.fillStyle = '#fb923c'; ctx.beginPath(); ctx.moveTo(310, ly + 26); ctx.lineTo(320, ly + 46); ctx.lineTo(330, ly + 26); ctx.fill(); }
  ctx.fillStyle = '#fef3c7'; ctx.font = 'bold 14px system-ui'; ctx.fillText((f.label || 'Mars Lander') + ' | alt: ' + alt.toFixed(1) + ' m', 16, 26);
}

function playFrames(frames) {
  if (simTimer) clearInterval(simTimer);
  const canvas = document.getElementById('simCanvas');
  const ctx = canvas.getContext('2d');
  if (!frames || !frames.length) {
    ctx.fillStyle = '#020617'; ctx.fillRect(0, 0, 640, 240);
    ctx.fillStyle = '#64748b'; ctx.font = '14px system-ui'; ctx.fillText('No SIM_FRAME emitted by this program (try Load Dog Playing or Load Mars Landing).', 28, 120);
    return;
  }
  let i = 0;
  const render = () => {
    const f = frames[i % frames.length];
    if (f.scene === 'dog') drawDogScene(ctx, f);
    else if (f.scene === 'mars') drawMarsScene(ctx, f);
    else { ctx.fillStyle = '#020617'; ctx.fillRect(0, 0, 640, 240); ctx.fillStyle = '#38bdf8'; ctx.fillText(JSON.stringify(f), 20, 120); }
    i++;
  };
  render();
  simTimer = setInterval(render, 180);
}

function openLog() {
  const el = document.getElementById('meta');
  el.scrollIntoView({ behavior: 'smooth', block: 'center' });
  el.style.borderColor = '#dc2626';
  setTimeout(() => { el.style.borderColor = '#1e293b'; }, 1600);
}

function updateGate(data) {
  const badge = document.getElementById('gateBadge');
  const logBtn = document.getElementById('logBtn');
  if (data.passed === true) {
    badge.className = 'gate green';
    badge.textContent = '✓ mirapgl_check GREEN — passed' + (data.ram_available_mb != null ? ' (RAM ' + data.ram_available_mb + ' MB free)' : '');
    logBtn.className = 'logbtn';
  } else {
    badge.className = 'gate red';
    badge.textContent = '✗ mirapgl_check RED — blocked (click View Error Log)';
    logBtn.className = 'logbtn alert';
  }
}

async function callApi(url) {
  const code = document.getElementById('code').value;
  const outEl = document.getElementById('out');
  const metaEl = document.getElementById('meta');
  outEl.className = '';
  outEl.textContent = 'Running mirapgl_check...';
  const r = await fetch(url, { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ code, author: 'mecabot-web', ...getOpts() }) });
  const data = await r.json();
  updateGate(data);
  if (data.ram_available_mb !== undefined && data.ram_available_mb !== null) {
    document.getElementById('ramBadge').textContent = 'RAM avail: ' + data.ram_available_mb + ' MB | req: ' + (data.ram_required_mb || 24) + ' MB';
  }
  if (Array.isArray(data.output) && data.output.length) {
    const clean = data.output.filter(l => !l.startsWith('SIM_FRAME '));
    outEl.textContent = clean.length ? clean.join('\\n') : 'Visual simulation running (' + (data.sim_frames ? data.sim_frames.length : 0) + ' frames).';
  } else if (data.passed === true) {
    outEl.textContent = 'PASS';
  } else {
    outEl.className = 'err';
    outEl.textContent = data.stderr || data.error || data.error_message || (data.issues ? data.issues.join('\\n') : 'FAIL');
  }
  if (data.sim_frames) playFrames(data.sim_frames);
  metaEl.textContent = JSON.stringify(data, null, 2);
}

async function getApi(url) {
  const r = await fetch(url);
  const data = await r.json();
  document.getElementById('out').className = '';
  document.getElementById('out').textContent = 'Loaded ' + url;
  document.getElementById('meta').textContent = JSON.stringify(data, null, 2);
}

fetch('/api/ram').then(r => r.json()).then(d => {
  if (d.ram_available_mb !== null) document.getElementById('ramBadge').textContent = 'RAM avail: ' + d.ram_available_mb + ' MB';
});
</script>
</body>
</html>
"""
    .replace("__DOG_JSON__", json.dumps(DOG_SAMPLE))
    .replace("__MARS_JSON__", json.dumps(MARS_SAMPLE))
    .replace("__CALC_JSON__", json.dumps(CALC_SAMPLE))
    .replace("__REG_COUNT__", str(_registry_id_count()))
    .replace("__MIRAPGL_VER__", str(MODE_VERSIONS.get("mirapgl-lang", "1.0.0")))
)


class MiraPGLServerHandler(BaseHTTPRequestHandler):
    env_mgr = EnvironmentManager(root_dir=os.path.join(ROOT_DIR, ".mirapgl_env"))
    sandbox = SandboxRunner(default_steps=10_000)

    def log_message(self, format, *args):
        sys.stdout.write(f"[MIRAPGL-SERVER] {self.address_string()} - {format % args}\n")

    def do_GET(self):
        try:
            path = self.path.split("?", 1)[0]
            if path == "/" or path == "/index.html":
                body = DASHBOARD_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path == "/api/version":
                _json_response(self, 200, {"versions": MODE_VERSIONS})
                return
            if path == "/api/ram":
                _json_response(self, 200, {"ram_available_mb": get_available_ram_mb(), "base_required_mb": 24.0})
                return
            if path == "/api/ai-spec":
                spec = _load_ai_spec()
                if spec is None:
                    _json_response(self, 404, {"error": "spec/ai_spec.json not found"})
                    return
                _json_response(self, 200, spec)
                return
            if path == "/download/mirapgl":
                mirapgl_bin = shutil.which("mirapgl")
                if not mirapgl_bin or not os.path.exists(mirapgl_bin):
                    _json_response(self, 404, {"error": "Native binary not installed on this server"})
                    return
                with open(mirapgl_bin, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", 'attachment; filename="mirapgl"')
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if path == "/api/live/status":
                _json_response(self, 200, {"live": self.env_mgr.live_status()})
                return
            if path == "/api/transport/list":
                bundles = [
                    {
                        "bundle_id": b.bundle_id,
                        "version": b.version,
                        "status": b.status,
                        "author": b.author,
                        "sha256": b.sha256,
                    }
                    for b in self.env_mgr.list_bundles(include_archive=True)
                ]
                _json_response(self, 200, {"bundles": bundles})
                return
            _json_response(self, 404, {"error": f"Not found: {path}"})
        except MiraPGLError as err:
            _json_response(self, 400, {"passed": False, "error": str(err), "diagnostic": _diagnostic_payload(err)})
        except Exception as err:
            _json_response(self, 400, {"passed": False, "error": f"Request error: {type(err).__name__}"})

    def do_POST(self):
        from urllib.parse import urlparse as _urlparse
        _allowed_hosts = {"localhost", "127.0.0.1", "::1"}
        _host_hdr = (self.headers.get("Host") or "").strip().lower()
        if _host_hdr:
            _parsed_host = _urlparse(f"http://{_host_hdr}").hostname or ""
            if _parsed_host not in _allowed_hosts:
                _json_response(self, 403, {"passed": False, "error": "Forbidden Host header"})
                return
        _origin_hdr = (self.headers.get("Origin") or "").strip()
        if _origin_hdr:
            _origin_host = (_urlparse(_origin_hdr).hostname or "").lower()
            if _origin_host not in _allowed_hosts:
                _json_response(self, 403, {"passed": False, "error": "Forbidden Origin header"})
                return
        path = self.path.split("?", 1)[0]
        try:
            data = _read_json(self)
        except _HttpInputError as err:
            _json_response(self, err.status, {"passed": False, "error": err.message})
            return
        except Exception:
            _json_response(self, 400, {"passed": False, "error": "Malformed HTTP request"})
            return

        _ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if _ctype != "application/json":
            _json_response(self, 415, {"passed": False, "error": "Content-Type must be application/json"})
            return

        code = data.get("code", "")
        if code is None:
            code = ""
        if not isinstance(code, str):
            _json_response(self, 400, {"passed": False, "error": "'code' field must be a string"})
            return

        try:
            if path == "/api/fmt":
                try:
                    formatted = format_source(code)
                    _json_response(self, 200, {"passed": True, "formatted": formatted})
                except (LexerError, ParseError, MiraPGLError) as err:
                    _json_response(
                        self,
                        200,
                        {"passed": False, "error": str(err), "diagnostic": _diagnostic_payload(err)},
                    )
                return

            if path == "/api/aot":
                _json_response(self, 200, _run_aot_compiled(code, data))
                return

            if path == "/api/native":
                _json_response(self, 200, _run_native_binary(code, data))
                return

            if path == "/api/check":
                try:
                    rep = _make_safety_checker(data, sandbox_mode=True).check_source(code)
                    _json_response(self, 200, {
                        "passed": rep.passed,
                        "bindings_analyzed": rep.bindings_analyzed,
                        "loops_mode": rep.loops_mode,
                        "ram_available_mb": rep.ram_available_mb,
                        "ram_required_mb": rep.ram_required_mb,
                        "ram_ok": rep.ram_ok,
                        "zero_gc_compatible": rep.zero_gc_compatible,
                        "symbols": rep.symbols,
                        "issues": [str(i) for i in rep.issues],
                        "diagnostics": [i.to_diagnostic().to_dict() for i in rep.issues],
                    })
                except (LexerError, ParseError, MiraPGLError) as err:
                    _json_response(self, 200, {
                        "passed": False,
                        "error": str(err),
                        "issues": [str(err)],
                        "diagnostics": [_diagnostic_payload(err)],
                        "diagnostic": _diagnostic_payload(err),
                    })
                return

            if path == "/api/lint":
                try:
                    rep = _make_safety_checker(data, sandbox_mode=True).lint_source(code)
                    _json_response(self, 200, {
                        "passed": rep.passed,
                        "bindings_analyzed": rep.bindings_analyzed,
                        "issues": [str(i) for i in rep.issues],
                        "diagnostics": [i.to_diagnostic().to_dict() for i in rep.issues],
                    })
                except (LexerError, ParseError, MiraPGLError) as err:
                    _json_response(self, 200, {
                        "passed": False,
                        "error": str(err),
                        "issues": [str(err)],
                        "diagnostics": [_diagnostic_payload(err)],
                        "diagnostic": _diagnostic_payload(err),
                    })
                return

            if path == "/api/test":
                steps = _validate_steps(data, default=10_000)
                _json_response(self, 200, _run_sandboxed_tests(code, steps=steps))
                return

            if path == "/api/trace":
                steps = _validate_steps(data, default=10_000)
                events: List[dict] = []
                res = _run_sandboxed_interp(code, steps=steps, trace_events=events)
                res["steps_executed"] = len(events)
                res["trace"] = events
                _json_response(self, 200, res)
                return

            if path == "/api/simulate":
                steps = _validate_steps(data, default=10_000)
                _json_response(self, 200, _run_sandboxed_interp(code, steps=steps))
                return

            if path == "/api/vm":
                steps = _validate_steps(data, default=50_000)
                out: List[str] = []
                try:
                    MiraPGLVM(output_fn=out.append, step_limit=steps, sandbox_mode=True).run_source(code)
                    _json_response(self, 200, {
                        "mode": "vm_native",
                        "passed": True,
                        "output": out,
                        "sim_frames": _extract_sim_frames(out),
                    })
                except VMUnsupported as err:
                    rep = _run_sandboxed_interp(code, steps=min(steps, 10_000))
                    rep["mode"] = "interpreter_fallback"
                    rep["fallback_reason"] = str(err)
                    _json_response(self, 200, rep)
                except (LexerError, ParseError, MiraPGLError) as err:
                    _json_response(self, 200, {
                        "mode": "vm_native",
                        "passed": False,
                        "error": str(err),
                        "error_type": type(err).__name__,
                        "error_message": str(err),
                        "output": out,
                        "diagnostic": _diagnostic_payload(err),
                    })
                return

            if path == "/api/transport/submit":
                steps = _validate_steps(data, default=10_000)
                try:
                    check_opts = _safety_check_opts(data, sandbox_mode=True)
                    safety_rep = StaticSafetyChecker(**check_opts).check_source(code)
                    if not safety_rep.passed:
                        _json_response(self, 200, {
                            "passed": False,
                            "status": "REJECTED",
                            "error": "; ".join(str(i) for i in safety_rep.issues),
                            "issues": [str(i) for i in safety_rep.issues],
                            "diagnostics": [i.to_diagnostic().to_dict() for i in safety_rep.issues],
                        })
                        return
                    bundle = self.env_mgr.submit_candidate(
                        source=code,
                        source_name=str(data.get("name", "api_candidate.mj")),
                        author=str(data.get("author", "ai-bot")),
                        notes=str(data.get("notes", "")),
                        steps=steps,
                        check_opts=check_opts,
                    )
                    _json_response(self, 200, {
                        "passed": bundle.status == "PENDING",
                        "bundle_id": bundle.bundle_id,
                        "version": bundle.version,
                        "status": bundle.status,
                        "sha256": bundle.sha256,
                        "sandbox_report": bundle.sandbox_report,
                    })
                except (LexerError, ParseError, MiraPGLError) as err:
                    _json_response(self, 200, {
                        "passed": False,
                        "status": "REJECTED",
                        "error": str(err),
                        "diagnostic": _diagnostic_payload(err),
                    })
                return

            if path == "/api/transport/promote":
                admin_token = os.environ.get("MIRAPGL_ADMIN_TOKEN", "")
                req_token = self.headers.get("X-MiraPGL-Token", "")
                if not admin_token or req_token != admin_token:
                    _json_response(
                        self,
                        403,
                        {"error": "PYR-ERR-0003|Forbidden: valid X-MiraPGL-Token required (set MIRAPGL_ADMIN_TOKEN)"},
                    )
                    return
                try:
                    bundle = self.env_mgr.promote(data.get("bundle_id"))
                    _json_response(
                        self,
                        200,
                        {"passed": True, "status": "PROMOTED", "bundle_id": bundle.bundle_id, "version": bundle.version},
                    )
                except MiraPGLError as err:
                    _json_response(self, 400, {"passed": False, "error": str(err), "diagnostic": _diagnostic_payload(err)})
                return

            if path == "/api/live/run":
                admin_token = os.environ.get("MIRAPGL_ADMIN_TOKEN", "")
                req_token = self.headers.get("X-MiraPGL-Token", "")
                if not admin_token or req_token != admin_token:
                    _json_response(
                        self,
                        403,
                        {"error": "PYR-ERR-0003|Forbidden: valid X-MiraPGL-Token required (set MIRAPGL_ADMIN_TOKEN)"},
                    )
                    return
                try:
                    out = self.env_mgr.run_live()
                    _json_response(self, 200, {"passed": True, "output": out})
                except MiraPGLError as err:
                    _json_response(self, 400, {"passed": False, "error": str(err), "diagnostic": _diagnostic_payload(err)})
                return

            _json_response(self, 404, {"error": f"Not found: {path}"})
        except _HttpInputError as err:
            _json_response(self, err.status, {"passed": False, "error": err.message})
        except (LexerError, ParseError, MiraPGLError) as err:
            _json_response(self, 200, {"passed": False, "error": str(err), "diagnostic": _diagnostic_payload(err)})
        except Exception as err:
            _json_response(self, 400, {"passed": False, "error": f"Request error: {type(err).__name__}"})


def main():
    parser = argparse.ArgumentParser(description="MiraPGL Compiler & Visual Simulator HTTP Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), MiraPGLServerHandler)
    print(f"[MIRAPGL-SERVER] Listening at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[MIRAPGL-SERVER] Stopped.")
        server.server_close()


if __name__ == "__main__":
    main()
