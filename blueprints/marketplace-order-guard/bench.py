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
    "items": [
        {"sku": "sku-A", "qty": 2, "price_cents": 2999, "mass_g": 450.0, "len_cm": 12.0, "wid_cm": 8.0, "hei_cm": 6.0},
        {"sku": "sku-B", "qty": 2, "price_cents": 399, "mass_g": 200.0, "len_cm": 20.0, "wid_cm": 12.0, "hei_cm": 4.0},
    ],
    "carrier_limit_kg": 2.0,
}

if __name__ == "__main__":
    raise SystemExit(run_benchmark_cli(server.POLICY, CANONICAL_REQUEST, server.SERVICE_NAME))
