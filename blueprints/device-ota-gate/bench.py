"""Local benchmark for device-ota-gate: interpreter vs VM vs native Rust (when available)."""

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
    "firmware_manifest": "ota-firmware-v2.4.1",
    "staged_sha256": "a9522dedc8e24059998ff99b28b92879343127b6e2336aed88db3b8e3f3d06ed",
    "battery_energy_wh": 60.0,
    "charger_power_w": 10.0,
    "ota_load_w": 7.5,
    "voltage_v": 3.8,
    "voltage_uncertainty_v": 0.2,
    "temperature_c": 30.0,
    "temperature_uncertainty_c": 5.0,
}

if __name__ == "__main__":
    raise SystemExit(run_benchmark_cli(server.POLICY, CANONICAL_REQUEST, server.SERVICE_NAME))
