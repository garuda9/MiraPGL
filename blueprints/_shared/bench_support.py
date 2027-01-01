"""Honest local benchmark support for MiraPGL blueprint policies."""

from __future__ import annotations

import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import tracemalloc
from typing import Any, Dict, List, Optional

from .policy_runtime import PolicyRuntime, REPO_ROOT


def percentile(sorted_vals: List[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(round((pct / 100.0) * (len(sorted_vals) - 1)))))
    return sorted_vals[idx]


def measure_engine(
    runtime: PolicyRuntime,
    request: Dict[str, Any],
    engine: str,
    iterations: int = 50,
    warmup: int = 5,
) -> Dict[str, Any]:
    for _ in range(max(0, warmup)):
        runtime.evaluate(request, engine)

    samples: List[float] = []
    for _ in range(iterations):
        t0 = time.perf_counter_ns()
        runtime.evaluate(request, engine)
        samples.append((time.perf_counter_ns() - t0) / 1_000_000.0)
    samples.sort()
    total_seconds = sum(samples) / 1000.0

    tracemalloc.start()
    runtime.evaluate(request, engine)
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    return {
        "engine": engine,
        "available": True,
        "measurement": "in_process_policy_call",
        "iterations": iterations,
        "p50_ms": round(percentile(samples, 50), 4),
        "p95_ms": round(percentile(samples, 95), 4),
        "p99_ms": round(percentile(samples, 99), 4),
        "mean_ms": round(statistics.mean(samples), 4),
        "min_ms": round(samples[0], 4),
        "max_ms": round(samples[-1], 4),
        "throughput_per_sec": round(iterations / total_seconds, 1) if total_seconds > 0 else 0.0,
        "tracemalloc_peak_bytes": peak,
    }


def _native_binary() -> Optional[str]:
    env_bin = os.environ.get("MIRAPGL_NATIVE_BIN")
    candidates = [env_bin] if env_bin else []
    rel_root = os.path.join(REPO_ROOT, "native", "mirapgl-rs", "target", "release")
    candidates.extend([os.path.join(rel_root, "mirapgl.exe"), os.path.join(rel_root, "mirapgl")])
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return candidate
    return None


def _build_native_if_possible() -> tuple[Optional[str], str]:
    existing = _native_binary()
    if existing:
        return existing, ""
    cargo = shutil.which("cargo")
    rustc = shutil.which("rustc")
    if not cargo and not rustc:
        return None, "rustc/cargo not installed; native Rust measurement skipped (no native numbers reported)"
    manifest = os.path.join(REPO_ROOT, "native", "mirapgl-rs", "Cargo.toml")
    if cargo:
        try:
            proc = subprocess.run(
                [cargo, "build", "--release", "--manifest-path", manifest],
                capture_output=True,
                text=True,
                timeout=180,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return None, f"cargo build failed or timed out: {exc}"
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1] if (proc.stderr or proc.stdout).strip() else "unknown error"
            return None, f"cargo build failed: {tail}"
        built = _native_binary()
        if built:
            return built, ""
        return None, "cargo build succeeded but release binary was not found"
    if rustc:
        out_dir = tempfile.mkdtemp(prefix="mirapgl_native_bench_")
        out_bin = os.path.join(out_dir, "mirapgl.exe" if os.name == "nt" else "mirapgl")
        src = os.path.join(REPO_ROOT, "native", "mirapgl-rs", "src", "main.rs")
        try:
            proc = subprocess.run([rustc, "-O", src, "-o", out_bin], capture_output=True, text=True, timeout=180)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return None, f"rustc build failed or timed out: {exc}"
        if proc.returncode != 0 or not os.path.isfile(out_bin):
            return None, "rustc build failed"
        return out_bin, ""
    return None, "rustc/cargo unavailable"


def measure_native(
    runtime: PolicyRuntime,
    request: Dict[str, Any],
    iterations: int = 50,
) -> Dict[str, Any]:
    """Attempt native Rust measurement; never invent numbers when toolchain is absent."""
    binary, reason = _build_native_if_possible()
    if not binary:
        return {
            "engine": "native_rust",
            "available": False,
            "measurement": "unavailable",
            "reason": reason,
        }
    harness_source = runtime.source + "\nprint(evaluate(" + json.dumps(request) + "))\n"
    tmp_dir = tempfile.mkdtemp(prefix="mirapgl_native_policy_")
    harness = os.path.join(tmp_dir, "policy_harness.mj")
    try:
        with open(harness, "w", encoding="utf-8") as f:
            f.write(harness_source)
        samples: List[float] = []
        for _ in range(iterations):
            t0 = time.perf_counter_ns()
            proc = subprocess.run([binary, harness], capture_output=True, text=True, timeout=30)
            samples.append((time.perf_counter_ns() - t0) / 1_000_000.0)
            if proc.returncode != 0:
                tail = (proc.stderr or proc.stdout or "").strip().splitlines()
                return {
                    "engine": "native_rust",
                    "available": False,
                    "measurement": "failed",
                    "reason": f"native runtime rejected policy harness (rc={proc.returncode}): {tail[-1] if tail else 'no output'}",
                }
        samples.sort()
        total_seconds = sum(samples) / 1000.0
        return {
            "engine": "native_rust",
            "available": True,
            "measurement": "native_subprocess_e2e",
            "iterations": iterations,
            "p50_ms": round(percentile(samples, 50), 4),
            "p95_ms": round(percentile(samples, 95), 4),
            "p99_ms": round(percentile(samples, 99), 4),
            "mean_ms": round(statistics.mean(samples), 4),
            "min_ms": round(samples[0], 4),
            "max_ms": round(samples[-1], 4),
            "throughput_per_sec": round(iterations / total_seconds, 1) if total_seconds > 0 else 0.0,
            "tracemalloc_peak_bytes": None,
            "note": "Native numbers are subprocess end-to-end wall time, not resident-call latency.",
        }
    finally:
        try:
            if os.path.exists(harness):
                os.remove(harness)
            if os.path.isdir(tmp_dir):
                os.rmdir(tmp_dir)
        except OSError:
            pass


def run_benchmark_cli(
    runtime: PolicyRuntime,
    canonical_request: Dict[str, Any],
    service_name: str,
    argv: Optional[List[str]] = None,
) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    iterations = 50
    as_json = False
    include_native = True
    i = 0
    while i < len(args):
        tok = args[i]
        if tok == "--json":
            as_json = True
            i += 1
        elif tok == "--no-native":
            include_native = False
            i += 1
        elif tok in ("--iterations", "-n"):
            if i + 1 >= len(args):
                print("Error: --iterations requires an integer", file=sys.stderr)
                return 2
            iterations = max(1, int(args[i + 1]))
            i += 2
        elif tok.isdigit():
            iterations = max(1, int(tok))
            i += 1
        else:
            print(f"Error: unknown benchmark argument {tok!r}", file=sys.stderr)
            return 2

    results: List[Dict[str, Any]] = [
        measure_engine(runtime, canonical_request, "interpreter", iterations=iterations),
        measure_engine(runtime, canonical_request, "vm", iterations=iterations),
    ]
    if include_native:
        results.append(measure_native(runtime, canonical_request, iterations=min(iterations, 20)))
    else:
        results.append({
            "engine": "native_rust",
            "available": False,
            "measurement": "skipped",
            "reason": "disabled by --no-native",
        })

    report = {
        "service": service_name,
        "policy_sha256": runtime.sha256,
        "iterations": iterations,
        "note": "Interpreter/VM are in-process policy call latencies. Native Rust is subprocess end-to-end wall time when available.",
        "engines": results,
    }
    if as_json:
        print(json.dumps(report, indent=2))
        return 0

    print(f"Benchmark: {service_name} | policy_sha256={runtime.sha256[:12]}... | iterations={iterations}")
    for item in results:
        name = item["engine"]
        if item.get("available"):
            peak = item.get("tracemalloc_peak_bytes")
            mem = f" | tracemalloc_peak={peak} B" if peak is not None else ""
            print(
                f"{name:12s} | {item['measurement']} | p50={item['p50_ms']:.4f} ms | "
                f"p95={item['p95_ms']:.4f} ms | p99={item['p99_ms']:.4f} ms | "
                f"throughput={item['throughput_per_sec']:.1f}/s{mem}"
            )
        else:
            print(f"{name:12s} | UNAVAILABLE | {item.get('reason', 'unknown reason')}")
    return 0
