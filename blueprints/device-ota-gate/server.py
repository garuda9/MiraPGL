"""device-ota-gate production policy service wrapper.

MiraPGL owns the static policy in policy.mj (thermal/power envelope in degC/W/Wh,
battery-minimum OTA gating, sensor voltage uncertainty bounds, SHA-256 staging
gate, bounded compute budget).
The host stack owns HTTP, schema validation, firmware storage/CDN, device
registries and rollout orchestration.
"""

from __future__ import annotations

import math
import os
import sys
import time
from typing import Any, Dict, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
BLUEPRINTS = os.path.join(ROOT, "blueprints")
for _p in (ROOT, BLUEPRINTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from _shared.http_service import make_handler, serve
from _shared.policy_runtime import PolicyRuntime, classify_policy_error, verify_policy_integrity as _verify_integrity

POLICY_PATH = os.path.join(HERE, "policy.mj")
HASH_PATH = os.path.join(HERE, "policy.sha256")
SERVICE_NAME = "device-ota-gate"
ENDPOINT_PATH = "/v1/devices/ota/evaluate"

POLICY = PolicyRuntime(POLICY_PATH, HASH_PATH, entry="evaluate")

_FIELDS = (
    "firmware_manifest",
    "staged_sha256",
    "battery_energy_wh",
    "charger_power_w",
    "ota_load_w",
    "voltage_v",
    "voltage_uncertainty_v",
    "temperature_c",
    "temperature_uncertainty_c",
)
_NUMERIC_FIELDS = _FIELDS[2:]


def verify_policy_integrity() -> str:
    return _verify_integrity(POLICY_PATH, HASH_PATH)


def _is_number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float))


def validate_payload(data: Any) -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[str, str]]]:
    if not isinstance(data, dict):
        return None, ("INVALID_SCHEMA", "Request body must be a JSON object")
    for key in data:
        if key not in _FIELDS:
            return None, ("UNKNOWN_FIELD", f"Unknown field: {key}")
    for key in _FIELDS:
        if key not in data:
            return None, ("MISSING_FIELD", f"Missing required field: {key}")

    manifest = data["firmware_manifest"]
    staged = data["staged_sha256"]
    if not isinstance(manifest, str):
        return None, ("INVALID_TYPE", "Field firmware_manifest must be a string")
    if not isinstance(staged, str):
        return None, ("INVALID_TYPE", "Field staged_sha256 must be a string")

    for key in _NUMERIC_FIELDS:
        value = data[key]
        if not _is_number(value):
            return None, ("INVALID_TYPE", f"Field {key} must be numeric")
        if not math.isfinite(float(value)):
            return None, ("NON_FINITE", f"Field {key} must be finite")

    battery_wh = float(data["battery_energy_wh"])
    charger_w = float(data["charger_power_w"])
    load_w = float(data["ota_load_w"])
    voltage_v = float(data["voltage_v"])
    voltage_unc_v = float(data["voltage_uncertainty_v"])
    temp_c = float(data["temperature_c"])
    temp_unc_c = float(data["temperature_uncertainty_c"])

    return {
        "firmware_manifest": manifest,
        "staged_sha256": staged.lower(),
        "battery_energy_wh": battery_wh,
        "charger_power_w": charger_w,
        "ota_load_w": load_w,
        "voltage_v": voltage_v,
        "voltage_uncertainty_v": voltage_unc_v,
        "temperature_c": temp_c,
        "temperature_uncertainty_c": temp_unc_c,
    }, None


def evaluate_with_mirapgl(params: Dict[str, Any], mode: str = "vm") -> Dict[str, Any]:
    t0 = time.perf_counter()
    try:
        result, elapsed_ms = POLICY.evaluate(params, engine=mode)
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        mapped_mode = {"run": "interpreter", "interpreter": "interpreter", "vm": "vm"}.get(mode, mode)
        if hasattr(exc, "code") or hasattr(exc, "category"):
            info = classify_policy_error(exc)
            return {
                "approved": False,
                "mode": mapped_mode,
                "elapsed_ms": elapsed_ms,
                "policy_sha256": POLICY.sha256,
                "error_code": info["error_code"],
                "engine_code": info["engine_code"],
                "category": info["category"],
                "message": info["message"],
            }
        raise
    mapped_mode = {"run": "interpreter", "interpreter": "interpreter", "vm": "vm"}.get(mode, mode)
    output = "\n".join([
        f"staged_sha256={result['staged_sha256']}",
        f"power_margin_w={result['power_margin_w']}",
        "allowed=true",
    ])
    return {
        "approved": True,
        "mode": mapped_mode,
        "elapsed_ms": elapsed_ms,
        "policy_sha256": POLICY.sha256,
        "result": result,
        "safety": POLICY.safety_text,
        "output": output,
    }


def evaluate_request(params: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    res = evaluate_with_mirapgl(params, mode="vm")
    if res.get("approved"):
        return 200, res
    status = 500 if res.get("error_code") == "INTERNAL_ERROR" else 422
    res["stage"] = "mirapgl_policy"
    return status, res


HANDLER = make_handler(
    runtime=POLICY,
    validate_payload=validate_payload,
    evaluate_request=evaluate_request,
    service_name=SERVICE_NAME,
    endpoint_path=ENDPOINT_PATH,
)


if __name__ == "__main__":
    print(f"{SERVICE_NAME} starting (policy sha256={POLICY.sha256[:12]}...)")
    serve(HANDLER, service_name=SERVICE_NAME, default_port=8080)
