import os
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
MIRAPGL = os.path.join(ROOT, "mirapgl.py")
POLICY = os.path.join(HERE, "policy.mj")

def percentile(sorted_vals, pct):
    idx = min(len(sorted_vals) - 1, int(round((pct / 100.0) * (len(sorted_vals) - 1))))
    return sorted_vals[idx]

def run_bench(mode, n=10):
    samples = []
    for _ in range(n):
        t0 = time.perf_counter()
        res = subprocess.run([sys.executable, MIRAPGL, mode, POLICY],
                             capture_output=True, text=True, timeout=15)
        if res.returncode != 0:
            raise RuntimeError(f"{mode} failed: {res.stderr}")
        samples.append((time.perf_counter() - t0) * 1000.0)
    samples.sort()
    print(f"{mode:6s} | n={n} | p50={percentile(samples,50):.1f} ms | p95={percentile(samples,95):.1f} ms | p99={percentile(samples,99):.1f} ms | mean={statistics.mean(samples):.1f} ms")

if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    print(f"Benchmarking subprocess latency for {POLICY} (includes Python startup):")
    for mode in ("check", "run", "vm"):
        run_bench(mode, n=n)