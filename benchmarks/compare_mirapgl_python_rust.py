#!/usr/bin/env python3
"""
Reproducible comparative benchmark harness for MiraPGL vs Python 3 vs Rust.

Measures 4 verified workloads with identical outputs across all available engines,
plus empty-program startup overhead:
  - sum_loop     : sum_loop(20000) -> 199990000
  - fib          : fib(25)         -> 75025
  - unit_safety  : unit_safety(2000) -> 1001 m / 1001.0
  - knapsack_n14 : 0/1 knapsack core (n=14) -> 56
  - startup      : empty program subprocess overhead

Usage:
  python benchmarks/compare_mirapgl_python_rust.py
  python benchmarks/compare_mirapgl_python_rust.py --kernels sum_loop,fib,unit_safety,knapsack_n14 --runs 5
  python benchmarks/compare_mirapgl_python_rust.py --runs 5 --out benchmarks/results/local_run.json
"""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

WORKLOADS: dict[str, dict[str, str]] = {
    "sum_loop": {
        "label": "sum_loop(20000)",
        "expected": "199990000",
        "mj": """
fn sum_loop(n):
    let total = 0
    let i = 0
    while i < n:
        total = total + i
        i = i + 1
    return total

mission "Bench Sum":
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
    "fib": {
        "label": "fib(25)",
        "expected": "75025",
        "mj": """
fn fib(n):
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)

mission "Bench Fib":
    print(fib(25))
""",
        "py": """
def fib(n):
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)

print(fib(25))
""",
        "rs": """
fn fib(n: i64) -> i64 {
    if n < 2 { return n; }
    fib(n - 1) + fib(n - 2)
}
fn main() {
    println!("{}", fib(25));
}
""",
    },
    "unit_safety": {
        "label": "unit_safety(2000)",
        "expected": "1001",
        "mj": """
fn step(dist, spd):
    require spd > 0 m/s, "positive speed"
    let d = dist + spd * 1 s
    ensure d >= 0 m, "non-negative distance"
    return d

mission "Bench Units":
    let x = 1.0 m
    let i = 0
    while i < 2000:
        x = step(x, 0.5 m/s)
        i = i + 1
    print(x)
""",
        "py": """
def step(dist, spd):
    assert spd > 0.0, "positive speed"
    d = dist + spd * 1.0
    assert d >= 0.0, "non-negative distance"
    return d

x = 1.0
i = 0
while i < 2000:
    x = step(x, 0.5)
    i += 1
print(int(x))
""",
        "rs": """
fn step(dist: f64, spd: f64) -> f64 {
    assert!(spd > 0.0, "positive speed");
    let d = dist + spd * 1.0;
    assert!(d >= 0.0, "non-negative distance");
    d
}
fn main() {
    let mut x: f64 = 1.0;
    let mut i: i64 = 0;
    while i < 2000 {
        x = step(x, 0.5);
        i += 1;
    }
    println!("{}", x as i64);
}
""",
    },
    "knapsack_n14": {
        "label": "knapsack_n14",
        "expected": "50",
        "mj": """
let COSTS = [120, 150, 140, 100, 90, 80, 110, 70, 60, 130, 50, 40, 95, 85]
let VALUES = [10, 14, 12, 9, 8, 7, 11, 6, 5, 13, 4, 3, 9, 8]

fn best(idx, rem):
    if idx >= 14:
        return 0
    let skip = best(idx + 1, rem)
    if COSTS[idx] <= rem:
        let take = VALUES[idx] + best(idx + 1, rem - COSTS[idx])
        if take > skip:
            return take
    return skip

mission "Bench Knapsack":
    print(best(0, 520))
""",
        "py": """
COSTS = [120, 150, 140, 100, 90, 80, 110, 70, 60, 130, 50, 40, 95, 85]
VALUES = [10, 14, 12, 9, 8, 7, 11, 6, 5, 13, 4, 3, 9, 8]

def best(idx, rem):
    if idx >= 14:
        return 0
    skip = best(idx + 1, rem)
    if COSTS[idx] <= rem:
        take = VALUES[idx] + best(idx + 1, rem - COSTS[idx])
        if take > skip:
            return take
    return skip

print(best(0, 520))
""",
        "rs": """
const COSTS: [i64; 14] = [120, 150, 140, 100, 90, 80, 110, 70, 60, 130, 50, 40, 95, 85];
const VALUES: [i64; 14] = [10, 14, 12, 9, 8, 7, 11, 6, 5, 13, 4, 3, 9, 8];

fn best(idx: usize, rem: i64) -> i64 {
    if idx >= 14 { return 0; }
    let skip = best(idx + 1, rem);
    if COSTS[idx] <= rem {
        let take = VALUES[idx] + best(idx + 1, rem - COSTS[idx]);
        if take > skip { return take; }
    }
    skip
}
fn main() {
    println!("{}", best(0, 520));
}
""",
    },
    "startup": {
        "label": "startup (empty)",
        "expected": "",
        "mj": "\n",
        "py": "\n",
        "rs": "fn main() {}\n",
    },
}


def git_commit_sha() -> str:
    try:
        res = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True)
        return res.stdout.strip()
    except Exception:
        return "unknown"


def time_cmd(cmd: list[str], runs: int) -> tuple[float, float, float, str]:
    times: list[float] = []
    last_out = ""
    for _ in range(runs):
        t0 = time.perf_counter()
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True)
        times.append((time.perf_counter() - t0) * 1000.0)
        last_out = proc.stdout.strip()
    return round(statistics.median(times), 2), round(min(times), 2), round(max(times), 2), last_out


def time_inproc(mj_src: str, py_src: str, runs: int) -> dict[str, float]:
    from mirapgl import Interpreter, MiraPGLVM

    py_code = compile(py_src, "<bench>", "exec")
    py_times, vm_times, interp_times = [], [], []
    for _ in range(runs):
        ns = {"print": lambda *a, **k: None}
        t0 = time.perf_counter()
        exec(py_code, ns)
        py_times.append((time.perf_counter() - t0) * 1000.0)

        t0 = time.perf_counter()
        MiraPGLVM(output_fn=lambda _: None).run_source(mj_src)
        vm_times.append((time.perf_counter() - t0) * 1000.0)

        t0 = time.perf_counter()
        Interpreter(output_fn=lambda _: None).run_source(mj_src)
        interp_times.append((time.perf_counter() - t0) * 1000.0)

    return {
        "python_inproc_ms": round(statistics.median(py_times), 2),
        "vm_inproc_ms": round(statistics.median(vm_times), 2),
        "interp_inproc_ms": round(statistics.median(interp_times), 2),
    }


def detect_native_bin(override: str | None) -> Path | None:
    if override:
        p = Path(override)
        return p if p.exists() else None
    exe = "mirapgl.exe" if platform.system() == "Windows" else "mirapgl"
    cand = ROOT / "native" / "mirapgl-rs" / "target" / "release" / exe
    return cand if cand.exists() else None


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare MiraPGL, Python 3, and Rust workloads.")
    parser.add_argument(
        "--kernels",
        default="sum_loop,fib,unit_safety,knapsack_n14,startup",
        help="Comma-separated workload keys (default: all 5).",
    )
    parser.add_argument("--runs", type=int, default=3, help="Runs per engine (median reported).")
    parser.add_argument("--native-bin", default=None, help="Path to native mirapgl binary.")
    parser.add_argument("--out", default=None, help="Optional JSON output path.")
    args = parser.parse_args()

    selected = [k.strip() for k in args.kernels.split(",") if k.strip()]
    for k in selected:
        if k not in WORKLOADS:
            raise SystemExit(f"Unknown kernel '{k}'. Valid: {', '.join(WORKLOADS)}")

    rustc = shutil.which("rustc")
    native_bin = detect_native_bin(args.native_bin)

    report = {
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git_commit": git_commit_sha(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "rustc": rustc or "unavailable",
        "native_bin": str(native_bin) if native_bin else "unavailable",
        "runs": args.runs,
        "workloads": {},
    }

    print(
        f"MiraPGL Benchmark Suite | Python {platform.python_version()} | "
        f"runs={args.runs} | rustc={'yes' if rustc else 'no'} | "
        f"native={'yes' if native_bin else 'no'}\n"
    )
    header = (
        f"{'Workload':<18} | {'Rust -O':>9} | {'Native':>9} | "
        f"{'Py (cli/in)':>15} | {'VM (cli/in)':>17} | {'Interp (cli/in)':>17}"
    )
    print(header)
    print("-" * len(header))

    with tempfile.TemporaryDirectory(prefix="mirapgl_cmp_") as td:
        tmp = Path(td)
        for key in selected:
            spec = WORKLOADS[key]
            mj_file = tmp / f"{key}.mj"
            py_file = tmp / f"{key}.py"
            rs_file = tmp / f"{key}.rs"
            rs_bin = tmp / (f"{key}.exe" if platform.system() == "Windows" else key)

            mj_file.write_text(spec["mj"].lstrip("\n"), encoding="utf-8")
            py_file.write_text(spec["py"].lstrip("\n"), encoding="utf-8")
            rs_file.write_text(spec["rs"].lstrip("\n"), encoding="utf-8")

            py_cli, py_min, py_max, py_out = time_cmd([sys.executable, str(py_file)], args.runs)
            vm_cli, vm_min, vm_max, vm_out = time_cmd([sys.executable, "-m", "mirapgl", "vm", str(mj_file)], args.runs)
            interp_cli, interp_min, interp_max, interp_out = time_cmd([sys.executable, "-m", "mirapgl", "run", str(mj_file)], args.runs)

            expected = spec["expected"]
            if expected:
                for eng, out_txt in [("python", py_out), ("vm", vm_out), ("interp", interp_out)]:
                    if expected not in out_txt:
                        raise RuntimeError(f"Output oracle mismatch on {key} ({eng}): expected '{expected}' in {out_txt!r}")

            inproc = time_inproc(spec["mj"], spec["py"], args.runs)

            rust_ms: float | None = None
            if rustc:
                subprocess.run([rustc, "-O", str(rs_file), "-o", str(rs_bin)], check=True)
                rust_ms, _, _, rs_out = time_cmd([str(rs_bin)], args.runs)
                if expected and expected not in rs_out:
                    raise RuntimeError(f"Output oracle mismatch on {key} (rust): expected '{expected}' in {rs_out!r}")

            native_ms: float | None = None
            if native_bin:
                native_ms, _, _, nat_out = time_cmd([str(native_bin), str(mj_file)], args.runs)
                if expected and expected not in nat_out:
                    raise RuntimeError(f"Output oracle mismatch on {key} (native): expected '{expected}' in {nat_out!r}")

            entry = {
                "label": spec["label"],
                "expected": expected,
                "rust_ms": rust_ms,
                "native_ms": native_ms,
                "python_cli_ms": py_cli,
                "python_cli_min_ms": py_min,
                "python_cli_max_ms": py_max,
                "vm_cli_ms": vm_cli,
                "vm_cli_min_ms": vm_min,
                "vm_cli_max_ms": vm_max,
                "interp_cli_ms": interp_cli,
                "interp_cli_min_ms": interp_min,
                "interp_cli_max_ms": interp_max,
                **inproc,
            }
            report["workloads"][key] = entry

            r_s = f"{rust_ms:.2f} ms" if rust_ms is not None else "N/A"
            n_s = f"{native_ms:.2f} ms" if native_ms is not None else "N/A"
            print(
                f"{spec['label']:<18} | {r_s:>9} | {n_s:>9} | "
                f"{py_cli:>6.1f}/{inproc['python_inproc_ms']:>5.2f} ms | "
                f"{vm_cli:>7.1f}/{inproc['vm_inproc_ms']:>6.1f} ms | "
                f"{interp_cli:>7.1f}/{inproc['interp_inproc_ms']:>6.1f} ms"
            )

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"\nSaved JSON report to {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
