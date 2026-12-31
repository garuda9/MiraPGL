#!/usr/bin/env python3
"""DeepSeek V4.1 Flash Free (High) audit benchmark: MiraPGL vs Python 3 vs Rust.

Measures identical workloads with:
  - CPython (subprocess and in-process)
  - MiraPGL reference interpreter (CLI and in-process)
  - MiraPGL bytecode VM (CLI and in-process)
  - Rust (rustc -O) if rustc is installed
  - MiraPGL standalone native Rust binary if already built

Run from the repository root:
    python benchmarks/deepseek_audit/audit_compare.py
    python benchmarks/deepseek_audit/audit_compare.py --runs 5 --json results.json
"""
from __future__ import annotations

import argparse
import io
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

RUNS = 5

SUM_MJ = """fn sum_loop(n):
    let total = 0
    let i = 0
    while i < n:
        total = total + i
        i = i + 1
    return total

mission "Bench Sum":
    print(sum_loop({n}))
"""

FIB_MJ = """fn fib(n):
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)

mission "Bench Fib":
    print(fib({n}))
"""

EMPTY_MJ = """mission "Bench Empty":
    let x = 1
"""

SUM_PY = """total = 0
i = 0
while i < {n}:
    total += i
    i += 1
print(total)
"""

FIB_PY = """def fib(n):
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)

print(fib({n}))
"""

EMPTY_PY = "x = 1\n"

SUM_RS = """fn sum_loop(n: i64) -> i64 {{
    let mut total: i64 = 0;
    let mut i: i64 = 0;
    while i < n {{
        total += i;
        i += 1;
    }}
    total
}}
fn main() {{
    println!("{{}}", sum_loop({n}));
}}
"""

FIB_RS = """fn fib(n: i64) -> i64 {{
    if n < 2 {{
        return n;
    }}
    fib(n - 1) + fib(n - 2)
}}
fn main() {{
    println!("{{}}", fib({n}));
}}
"""

EMPTY_RS = "fn main() {{}}\n"


def write_workloads(tmp: Path) -> dict[str, dict[str, Path]]:
    specs = [
        ("sum_20k", SUM_MJ, SUM_PY, SUM_RS, 20000),
        ("sum_200k", SUM_MJ, SUM_PY, SUM_RS, 200000),
        ("fib_22", FIB_MJ, FIB_PY, FIB_RS, 22),
        ("empty", EMPTY_MJ, EMPTY_PY, EMPTY_RS, 0),
    ]
    wls: dict[str, dict[str, Path]] = {}
    for name, mj_tpl, py_tpl, rs_tpl, n in specs:
        mj = tmp / f"{name}.mj"
        py = tmp / f"{name}.py"
        rs = tmp / f"{name}.rs"
        mj.write_text(mj_tpl.format(n=n), encoding="utf-8")
        py.write_text(py_tpl.format(n=n), encoding="utf-8")
        rs.write_text(rs_tpl.format(n=n), encoding="utf-8")
        wls[name] = {"mj": mj, "py": py, "rs": rs}
    return wls


def time_subprocess(cmd: list[str], runs: int = RUNS) -> dict:
    times: list[float] = []
    last_line = ""
    for _ in range(runs):
        t0 = time.perf_counter()
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
        dt = (time.perf_counter() - t0) * 1000.0
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip().replace("\r", "")
            return {"error": err.splitlines()[-1][-200:] if err else "non-zero exit"}
        lines = (proc.stdout or "").strip().splitlines()
        last_line = lines[-1].strip() if lines else ""
        times.append(dt)
    return {
        "median_ms": round(statistics.median(times), 2),
        "min_ms": round(min(times), 2),
        "max_ms": round(max(times), 2),
        "last_line": last_line,
    }


def time_inproc_python(src: str, runs: int = RUNS) -> dict:
    sink = io.StringIO()
    code = compile(src, "<bench>", "exec")
    times: list[float] = []
    for _ in range(runs):
        buf = io.StringIO()
        old = sys.stdout
        sys.stdout = buf
        t0 = time.perf_counter()
        try:
            exec(code, {})
        finally:
            sys.stdout = old
        times.append((time.perf_counter() - t0) * 1000.0)
        sink = buf
    return {
        "median_ms": round(statistics.median(times), 2),
        "last_line": sink.getvalue().strip().splitlines()[-1] if sink.getvalue().strip() else "",
    }


def time_inproc_mira(kind: str, src: str, runs: int = RUNS) -> dict:
    from mirapgl import Interpreter, MiraPGLVM

    cls = Interpreter if kind == "interpreter" else MiraPGLVM
    times: list[float] = []
    last = ""
    for _ in range(runs):
        buf: list[str] = []
        t0 = time.perf_counter()
        cls(output_fn=buf.append).run_source(src)
        times.append((time.perf_counter() - t0) * 1000.0)
        last = buf[-1].strip() if buf else ""
    return {"median_ms": round(statistics.median(times), 2), "last_line": last}


def compile_rust(rs: Path, exe: Path) -> bool:
    rustc = shutil.which("rustc")
    if not rustc:
        return False
    proc = subprocess.run([rustc, "-O", str(rs), "-o", str(exe)], capture_output=True, text=True)
    return proc.returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=RUNS)
    parser.add_argument("--json", type=Path, default=None, help="Write full results as JSON")
    args = parser.parse_args()
    runs = args.runs

    native = ROOT / "native" / "mirapgl-rs" / "target" / "release" / (
        "mirapgl.exe" if sys.platform == "win32" else "mirapgl"
    )
    env = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
        "runs": runs,
        "rustc": shutil.which("rustc") or "not installed",
        "cargo": shutil.which("cargo") or "not installed",
        "native_binary_present": native.exists(),
    }

    results: dict = {"environment": env, "workloads": {}}
    with tempfile.TemporaryDirectory(prefix="mirapgl_audit_") as td:
        tmp = Path(td)
        wls = write_workloads(tmp)

        for wl, paths in wls.items():
            entry: dict = {}
            entry["python_cli"] = time_subprocess([sys.executable, str(paths["py"])], runs)
            entry["mira_interpreter_cli"] = time_subprocess(
                [sys.executable, "mirapgl.py", "run", str(paths["mj"])], runs
            )
            entry["mira_vm_cli"] = time_subprocess(
                [sys.executable, "mirapgl.py", "vm", str(paths["mj"])], runs
            )

            exe = tmp / ("rust_bench.exe" if sys.platform == "win32" else "rust_bench")
            if compile_rust(paths["rs"], exe):
                entry["rust_cli"] = time_subprocess([str(exe)], runs)
            else:
                entry["rust_cli"] = {"unavailable": "rustc not installed or compile failed"}

            if native.exists():
                entry["mira_native_cli"] = time_subprocess([str(native), str(paths["mj"])], runs)
            else:
                entry["mira_native_cli"] = {"unavailable": "native binary not built"}

            py_src = paths["py"].read_text(encoding="utf-8")
            mj_src = paths["mj"].read_text(encoding="utf-8")
            entry["python_inproc"] = time_inproc_python(py_src, runs)
            entry["mira_interpreter_inproc"] = time_inproc_mira("interpreter", mj_src, runs)
            entry["mira_vm_inproc"] = time_inproc_mira("vm", mj_src, runs)
            results["workloads"][wl] = entry

    if args.json:
        args.json.write_text(json.dumps(results, indent=2), encoding="utf-8")

    def fmt(r: dict) -> str:
        return f"{r['median_ms']:.1f}" if "median_ms" in r else "N/A"

    print("Environment:", json.dumps(env))
    print()
    print("### CLI wall time (median ms, includes process startup)")
    print("| Workload | Python 3 | MiraPGL Interpreter | MiraPGL VM | Rust (rustc -O) | MiraPGL Native Rust |")
    print("| :--- | ---: | ---: | ---: | ---: | ---: |")
    for wl, entry in results["workloads"].items():
        print(
            f"| {wl} | {fmt(entry['python_cli'])} | {fmt(entry['mira_interpreter_cli'])} "
            f"| {fmt(entry['mira_vm_cli'])} | {fmt(entry['rust_cli'])} | {fmt(entry['mira_native_cli'])} |"
        )

    print()
    print("### In-process time (median ms, Python-hosted engines only)")
    print("| Workload | Python 3 | MiraPGL Interpreter | MiraPGL VM |")
    print("| :--- | ---: | ---: | ---: |")
    for wl, entry in results["workloads"].items():
        print(
            f"| {wl} | {fmt(entry['python_inproc'])} | {fmt(entry['mira_interpreter_inproc'])} "
            f"| {fmt(entry['mira_vm_inproc'])} |"
        )

    print()
    mismatches = []
    for wl, entry in results["workloads"].items():
        if wl == "empty":
            continue
        vals = {
            "python": entry["python_cli"].get("last_line"),
            "interp": entry["mira_interpreter_cli"].get("last_line"),
            "vm": entry["mira_vm_cli"].get("last_line"),
        }
        if len(set(vals.values())) != 1:
            mismatches.append((wl, vals))
    if mismatches:
        print("OUTPUT MISMATCH:", mismatches)
        return 1
    print("Output equivalence: all compared engines produced identical final output lines.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
