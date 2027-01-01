"""Local benchmark for inventory-allocation-guard: interpreter vs VM vs native Rust (when available)."""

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
    "requested_units": 3,
    "on_hand_units": 10,
    "reserved_units": 2,
    "reorder_point_units": 5,
    "unit_price_cents": 5000,
    "unit_cost_cents": 3000,
    "markdown_pct": 20.0,
    "warehouse_lead_time_hr": 48.0,
    "lead_time_uncertainty_hr": 6.0,
}

if __name__ == "__main__":
    raise SystemExit(run_benchmark_cli(server.POLICY, CANONICAL_REQUEST, server.SERVICE_NAME))
