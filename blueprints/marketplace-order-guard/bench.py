"""Local benchmark for marketplace-order-guard: interpreter vs VM vs native Rust (when available)."""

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
    "subtotal_cents": 6796,
    "discount_cents": 500,
    "item_count": 4,
    "refund_cents": 0,
    "refund_cap_cents": 6796,
    "min_net_total_cents": 0,
    "parcel_mass_kg": 1.3,
    "carrier_limit_kg": 2.0,
    "eta_hours": 48.0,
    "eta_uncertainty_hours": 6.0,
}

if __name__ == "__main__":
    raise SystemExit(run_benchmark_cli(server.POLICY, CANONICAL_REQUEST, server.SERVICE_NAME))
