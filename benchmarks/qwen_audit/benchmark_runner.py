#!/usr/bin/env python3
"""
Portable 3-workload benchmark runner adapted from the Qwen4-Max High v1.0.2 audit.
Compares MiraPGL (Interpreter, Bytecode VM, Native Rust binary) against Python 3 and Rust.

Run from the repository root:
  python benchmarks/qwen_audit/benchmark_runner.py
  python benchmarks/qwen_audit/benchmark_runner.py --runs 5 --native-bin path/to/mirapgl
"""

from __future__ import annotations

import argparse
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

WORKLOADS: dict[str, dict[str, str]] = {
    "sum_loop(20000)": {
        "mj": """
fn sum_loop(n):
    let total = 0
    let i = 0
    while i < n:
        total = total + i
        i = i + 1
    return total

mission "Bench Loop":
    print(sum_loop(20000))
""",
        "py": """
def sum_loop(n):
    total = 0
    i = 0
    while i < n:
        total += i
        i += 1
    return total

print(sum_loop(20000))
""",
        "rs": """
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
""",
    },
    "fib(25)": {
        "mj": """
fn fib(n):
    if n <= 1:
        return n
    return fib(n - 1) + fib(n - 2)

mission "Bench Fib":
    print(fib(25))
""",
        "py": """
def fib(n):
    if n <= 1:
        return n
    return fib(n - 1) + fib(n - 2)

print(fib(25))
""",
        "rs": """
fn fib(n: i64) -> i64 {
    if n <= 1 {
        return n;
    }
    fib(n - 1) + fib(n - 2)
}
fn main() {
    println!("{}", fib(25));
}
""",
    },
    "unit_safety(2000)": {
        "mj": """
fn check_distances(n):
    let total = 0 m
    let i = 0
    while i < n:
        let step = 1000 m + 0.5 m
        total = total + step
        i = i + 1
    return total

mission "Bench Units":
    print(check_distances(2000))
""",
        "py": """
def check_distances(n):
    total = 0.0
    i = 0
    while i < n:
        step = 1000.0 + 0.5
        total += step
        i += 1
    return total

print(f"{check_distances(2000)} m")
""",
        "rs": """
fn check_distances(n: i64) -> f64 {
    let mut total: f64 = 0.0;
    let mut i: i64 = 0;
    while i < n {
        let step: f64 = 1000.0 + 0.5;
        total += step;
        i += 1;
    }
    total
}
fn main() {
    println!("{} m", check_distances(2000));
}
""",
    },
}


def time_cmd(cmd: list[str], runs: int) -> float | None:
    times: list[float] = []
    for _ in range(runs):
        t0 = time.perf_counter()
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        if proc.returncode != 0:
            return None
        times.append(dt_ms)
    return statistics.median(times)


def find_native_bin(explicit: str | None) -> Path | None:
    if explicit:
        p = Path(explicit).expanduser().resolve()
        return p if p.exists() else None
    exe = "mirapgl.exe" if sys.platform == "win32" else "mirapgl"
    candidate = ROOT / "native" / "mirapgl-rs" / "target" / "release" / exe
    return candidate if candidate.exists() else None


def fmt_ms(val: float | None) -> str:
    return f"{val:8.2f} ms" if val is not None else "        n/a"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run MiraPGL vs Python vs Rust audit benchmarks.")
    parser.add_argument("--runs", type=int, default=3, help="Runs per workload (median reported).")
    parser.add_argument("--native-bin", type=str, default=None, help="Path to standalone mirapgl native binary.")
    args = parser.parse_args()

    native_bin = find_native_bin(args.native_bin)
    rustc = shutil.which("rustc")

    print(f"Repo root:   {ROOT}")
    print(f"Python:      {sys.version.split()[0]}")
    print(f"Native bin:  {native_bin if native_bin else 'not found (pass --native-bin or cargo build --release)'}")
    print(f"rustc:       {rustc if rustc else 'not installed'}")
    print(f"Runs:        {args.runs} (median, subprocess wall-clock)\n")

    header = f"{'Workload':<19} | {'Rust (AOT)':>11} | {'MiraPGL Nat':>11} | {'Python 3':>11} | {'MiraPGL VM':>11} | {'MiraPGL Int':>11}"
    print(header)
    print("-" * len(header))

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for name, sources in WORKLOADS.items():
            slug = name.split("(")[0]
            mj_file = tmp / f"{slug}.mj"
            py_file = tmp / f"{slug}.py"
            rs_file = tmp / f"{slug}.rs"
            rs_bin = tmp / (f"{slug}.exe" if sys.platform == "win32" else slug)

            mj_file.write_text(sources["mj"].strip() + "\n", encoding="utf-8")
            py_file.write_text(sources["py"].strip() + "\n", encoding="utf-8")
            rs_file.write_text(sources["rs"].strip() + "\n", encoding="utf-8")

            rust_ms = None
            if rustc:
                comp = subprocess.run([rustc, "-O", str(rs_file), "-o", str(rs_bin)], capture_output=True, text=True)
                if comp.returncode == 0:
                    rust_ms = time_cmd([str(rs_bin)], args.runs)

            native_ms = time_cmd([str(native_bin), str(mj_file)], args.runs) if native_bin else None
            py_ms = time_cmd([sys.executable, str(py_file)], args.runs)
            vm_ms = time_cmd([sys.executable, "mirapgl.py", "vm", str(mj_file)], args.runs)
            interp_ms = time_cmd([sys.executable, "mirapgl.py", "run", str(mj_file)], args.runs)

            print(
                f"{name:<19} | {fmt_ms(rust_ms)} | {fmt_ms(native_ms)} | "
                f"{fmt_ms(py_ms)} | {fmt_ms(vm_ms)} | {fmt_ms(interp_ms)}"
            )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
