#!/usr/bin/env python3
"""
Reproducible comparison benchmark: MiraPGL (Interpreter, VM, Native Rust) vs Python 3 vs Rust.
Run from repo root:
  python benchmarks/compare_mirapgl_python_rust.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

MJ_LOOP = """
fn sum_loop(n):
    let total = 0
    let i = 0
    while i < n:
        total = total + i
        i = i + 1
    return total

mission "Bench Loop":
    print(sum_loop(20000))
"""

PY_LOOP = """
def sum_loop(n):
    total = 0
    i = 0
    while i < n:
        total += i
        i += 1
    return total

print(sum_loop(20000))
"""

RS_LOOP = """
fn sum_loop(n: i64) -> i64 {
    let mut total: i64 = 0;
    let mut i: i64 = 0;
    while i < n {
        total += i;
        i += 1;
    }
    total
}
fn main() {
    println!("{}", sum_loop(20000));
}
"""


def time_cmd(cmd: list[str], runs: int = 3) -> float | None:
    times: list[float] = []
    for _ in range(runs):
        t0 = time.perf_counter()
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
        dt = (time.perf_counter() - t0) * 1000.0
        if proc.returncode != 0:
            return None
        times.append(dt)
    times.sort()
    return times[len(times) // 2]


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        mj_file = tmp / "bench_loop.mj"
        py_file = tmp / "bench_loop.py"
        rs_file = tmp / "bench_loop.rs"
        rs_bin = tmp / ("bench_loop.exe" if sys.platform == "win32" else "bench_loop")

        mj_file.write_text(MJ_LOOP.strip() + "\n", encoding="utf-8")
        py_file.write_text(PY_LOOP.strip() + "\n", encoding="utf-8")
        rs_file.write_text(RS_LOOP.strip() + "\n", encoding="utf-8")

        results: list[tuple[str, float | None, str]] = []

        # 1. Python 3
        results.append(("Python 3", time_cmd([sys.executable, str(py_file)]), "CPython subprocess"))

        # 2. MiraPGL Interpreter
        results.append(
            ("MiraPGL Interpreter", time_cmd([sys.executable, "mirapgl.py", "run", str(mj_file)]), "Python-hosted AST")
        )

        # 3. MiraPGL Bytecode VM
        results.append(
            ("MiraPGL Bytecode VM", time_cmd([sys.executable, "mirapgl.py", "vm", str(mj_file)]), "Python-hosted stack VM")
        )

        # 4. MiraPGL Native Rust binary (if built)
        native_bin = ROOT / "native" / "mirapgl-rs" / "target" / "release" / (
            "mirapgl.exe" if sys.platform == "win32" else "mirapgl"
        )
        if native_bin.exists():
            results.append(("MiraPGL Native Rust", time_cmd([str(native_bin), str(mj_file)]), "Standalone Rust runtime"))
        else:
            results.append(("MiraPGL Native Rust", None, "Not built locally (run cargo build --release)"))

        # 5. Native Rust (if rustc installed)
        if shutil.which("rustc"):
            comp = subprocess.run(["rustc", "-O", str(rs_file), "-o", str(rs_bin)], capture_output=True, text=True)
            if comp.returncode == 0:
                results.append(("Rust (rustc -O)", time_cmd([str(rs_bin)]), "AOT native binary"))
            else:
                results.append(("Rust (rustc -O)", None, "Compile failed"))
        else:
            results.append(("Rust (rustc -O)", None, "rustc not installed locally"))

        print("\n### Benchmark Results: `sum_loop(20000)` (median of 3 runs, includes process startup)\n")
        print("| Engine | Median Time (ms) | Notes |")
        print("| :--- | ---: | :--- |")
        for name, ms, note in results:
            val = f"{ms:.1f} ms" if ms is not None else "N/A"
            print(f"| {name} | {val} | {note} |")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
