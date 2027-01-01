"""Local benchmark for ride-dispatch-guard: interpreter vs VM vs native Rust (when available)."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
BLUEPRINTS = os.path.join(ROOT, "blueprints")
for path in (ROOT, BLUEPRINTS, HERE):
    if path not in sys.path:
        sys.path.insert(0, path)

import server
from _shared.bench_support import run_benchmark_cli

CANONICAL_REQUEST = {
    "pickup_eta_min": 5.0,
    "pickup_eta_uncertainty_min": 1.5,
    "surge_multiplier": 1.4,
    "driver_battery_pct": 80.0,
    "fare_cents": 12000,
    "cancellation_fee_cents": 500,
    "pickup_distance_km": 3.2,
}

if __name__ == "__main__":
    raise SystemExit(run_benchmark_cli(server.POLICY, CANONICAL_REQUEST, server.SERVICE_NAME))
