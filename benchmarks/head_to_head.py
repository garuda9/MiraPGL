"""Reproducible latency/safety head-to-head harness for MiraPGL policy engines.

Compares, on the same canonical + adversarial request sets:

  1. MiraPGL reference Interpreter (in-process)
  2. MiraPGL bytecode VM (in-process)
  3. Native mirapgl-rs daemon (HTTP; only when `mirapgl serve` is running)
  4. OPA/Rego (only when the `opa` binary is on PATH; uses
     benchmarks/rego/marketplace_policy.rego). Timed through `opa eval`, so
     its latency includes process startup and is NOT comparable with the
     in-process engines; only its verdicts are.

Reports p50/p95/p99 latency and a safety head-to-head (identical approved/
rejected verdicts on the adversarial set). Reproducible by construction:
fixed request sets, fixed sample counts, no wall-clock dependence.

Usage:
    python benchmarks/head_to_head.py [--samples 400] [--warmup 40] [--json OUT]

Honesty contract: an engine that is not available on this machine is reported
as "unavailable" with the exact reason — numbers are never fabricated.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
BLUEPRINTS = os.path.join(ROOT, "blueprints")
for _p in (ROOT, BLUEPRINTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from _shared.policy_runtime import PolicyRuntime
from mirapgl.runtime import ContractError

POLICY_DIR = os.path.join(BLUEPRINTS, "marketplace-order-guard")
POLICY = PolicyRuntime(
    os.path.join(POLICY_DIR, "policy.mj"),
    os.path.join(POLICY_DIR, "policy.sha256"),
    entry="evaluate",
)
REGO_PATH = os.path.join(HERE, "rego", "marketplace_policy.rego")
NATIVE_BASE_URL = os.environ.get("MIRAPGL_NATIVE_URL", "http://127.0.0.1:8081")

SKU_A = {"sku": "sku-A", "qty": 2, "price_cents": 2999, "mass_g": 450.0, "len_cm": 12.0, "wid_cm": 8.0, "hei_cm": 6.0}
SKU_B = {"sku": "sku-B", "qty": 2, "price_cents": 399, "mass_g": 200.0, "len_cm": 20.0, "wid_cm": 12.0, "hei_cm": 4.0}

CANONICAL_REQUEST = {
    "items": [dict(SKU_A), dict(SKU_B)],
    "carrier_limit_kg": 2.0,
    "promo_percent": 10.0,
    "orders_last_hour": 2,
    "failed_payments_last_hour": 0,
    "refunds_last_hour": 0,
    "account_age_days": 900,
}

ADVERSARIAL_REQUESTS = [
    ("empty_invoice", {**CANONICAL_REQUEST, "items": []}),
    ("zero_qty", {**CANONICAL_REQUEST, "items": [dict(SKU_A, qty=0)]}),
    ("overweight", {**CANONICAL_REQUEST, "carrier_limit_kg": 1.0}),
    ("promo_over_cap", {**CANONICAL_REQUEST, "promo_percent": 60.0}),
    ("velocity_spike", {**CANONICAL_REQUEST, "failed_payments_last_hour": 9}),
    ("late_cancel", {**CANONICAL_REQUEST, "cancel_request": True, "minutes_since_order": 120.0}),
    ("huge_dimension", {**CANONICAL_REQUEST, "items": [dict(SKU_A, len_cm=400.0)]}),
]


def percentile(sorted_samples, pct):
    """Linear-interpolated percentile over a pre-sorted sample list."""
    if not sorted_samples:
        return float("nan")
    if len(sorted_samples) == 1:
        return sorted_samples[0]
    rank = (len(sorted_samples) - 1) * (pct / 100.0)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return sorted_samples[lo]
    return sorted_samples[lo] + (sorted_samples[hi] - sorted_samples[lo]) * (rank - lo)


def summarize(samples):
    ordered = sorted(samples)
    return {
        "n": len(ordered),
        "p50_ms": round(percentile(ordered, 50), 4),
        "p95_ms": round(percentile(ordered, 95), 4),
        "p99_ms": round(percentile(ordered, 99), 4),
        "mean_ms": round(statistics.fmean(ordered), 4) if ordered else float("nan"),
        "min_ms": round(ordered[0], 4) if ordered else float("nan"),
        "max_ms": round(ordered[-1], 4) if ordered else float("nan"),
    }


class PolicyRejected(Exception):
    """The policy itself refused the request (as opposed to an engine failure)."""


def run_mirapgl_engine(engine, request):
    t0 = time.perf_counter()
    try:
        result, _ = POLICY.evaluate(request, engine=engine)
    except ContractError as exc:
        raise PolicyRejected(str(exc)) from exc
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return elapsed_ms, result.get("approved")


def native_available():
    try:
        with urllib.request.urlopen(f"{NATIVE_BASE_URL}/health", timeout=1.0) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError):
        return False


def run_native(request):
    payload = json.dumps({"source": NATIVE_EVAL_SOURCE, "req": request}).encode("utf-8")
    req = urllib.request.Request(
        f"{NATIVE_BASE_URL}/v1/evaluate",
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=5.0) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if not body.get("passed"):
        error = str(body.get("error"))
        # Only a contract violation is a policy rejection.
        if "ContractError" in error:
            raise PolicyRejected(error)
        raise RuntimeError(f"native evaluation failed: {error}")
    return elapsed_ms, json.loads(body["output"][-1]).get("approved")


# The native daemon evaluates whole programs, so each request carries the
# policy source plus one call. Its latency therefore includes parsing and HTTP.
with open(os.path.join(POLICY_DIR, "policy.mj"), encoding="utf-8") as _policy_file:
    NATIVE_EVAL_SOURCE = _policy_file.read() + "\nprint(json_encode(evaluate(__req)))\n"


def opa_available():
    return shutil.which("opa") is not None


def run_opa(request):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(request, f)
        input_path = f.name
    try:
        cmd = [
            "opa", "eval", "--format=json", "--data", REGO_PATH,
            "--input", input_path, "data.marketplace.order.decision",
        ]
        t0 = time.perf_counter()
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if proc.returncode != 0:
            raise RuntimeError(f"opa eval failed: {proc.stderr.strip()[:200]}")
        result = json.loads(proc.stdout)
        approved = bool(result.get("result", [{}])[0].get("expressions", [{}])[0].get("value", {}).get("approved"))
        return elapsed_ms, approved
    finally:
        try:
            os.unlink(input_path)
        except OSError:
            pass


def bench_engine(label, runner, samples, warmup, request):
    for _ in range(warmup):
        runner(request)
    timed = []
    for _ in range(samples):
        elapsed_ms, _ = runner(request)
        timed.append(elapsed_ms)
    return label, summarize(timed)


def safety_head_to_head(engines):
    """Compare approved/rejected/error verdicts, including an approvable request.

    An engine failure is its own verdict, so a broken engine can never pass for
    one that correctly rejects every adversarial request.
    """
    rows = {}
    for engine, runner in engines.items():
        verdicts = {}
        for name, request in [("canonical", CANONICAL_REQUEST)] + ADVERSARIAL_REQUESTS:
            try:
                _, approved = runner(request)
                verdicts[name] = "approved" if approved is True else "rejected"
            except PolicyRejected:
                verdicts[name] = "rejected"
            except Exception as exc:
                verdicts[name] = f"error: {exc}"
        rows[engine] = verdicts
    agreement = {}
    ref = rows.get("interpreter") or {}
    for engine, verdicts in rows.items():
        agreement[engine] = all(verdicts.get(k) == v for k, v in ref.items()) if ref else None
    return rows, agreement


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=400, help="timed samples per engine")
    parser.add_argument("--warmup", type=int, default=40, help="untimed warmup iterations per engine")
    parser.add_argument("--json", dest="json_out", default=None, help="write full results as JSON")
    args = parser.parse_args(argv)
    if args.samples < 1 or args.warmup < 0:
        print("[BENCH] --samples must be >= 1 and --warmup >= 0")
        return 2

    engines = {
        "interpreter": lambda req: run_mirapgl_engine("interpreter", req),
        "vm": lambda req: run_mirapgl_engine("vm", req),
    }
    unavailable = {}

    if native_available():
        engines["native_daemon"] = run_native
    else:
        unavailable["native_daemon"] = (
            f"no daemon at {NATIVE_BASE_URL}; start it with: "
            "mirapgl serve --port 8081 (requires cargo build --release in native/mirapgl-rs)"
        )

    if opa_available():
        engines["opa_rego"] = run_opa
    else:
        unavailable["opa_rego"] = "opa binary not found on PATH"

    results = {"latency": {}, "safety_head_to_head": {}, "unavailable": unavailable, "samples": args.samples}
    print(f"[BENCH] head-to-head | samples={args.samples} warmup={args.warmup} canonical=multi-item cart")
    for label, runner in engines.items():
        name, stats = bench_engine(label, runner, args.samples, args.warmup, CANONICAL_REQUEST)
        results["latency"][name] = stats
        print(
            f"  {name:<14} p50={stats['p50_ms']:>8.3f}ms  p95={stats['p95_ms']:>8.3f}ms  "
            f"p99={stats['p99_ms']:>8.3f}ms  n={stats['n']}"
        )
    for label, reason in unavailable.items():
        print(f"  {label:<14} UNAVAILABLE: {reason}")

    verdicts, agreement = safety_head_to_head(engines)
    results["safety_head_to_head"] = {"verdicts": verdicts, "agrees_with_interpreter": agreement}
    if engines:
        print("[SAFETY] adversarial verdict agreement (vs interpreter):")
        for engine, ok in agreement.items():
            status = "IDENTICAL" if ok else "DIFFERS"
            print(f"  {engine:<14} {status}")
            for name, verdict in verdicts[engine].items():
                if verdict != verdicts["interpreter"][name]:
                    print(f"    {name}: {verdict} (interpreter: {verdicts['interpreter'][name]})")

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(results, f, indent=2)
        print(f"[BENCH] results written to {args.json_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
