"""ride-dispatch-guard production policy service wrapper.

MiraPGL owns the static policy in policy.mj (pickup ETA uncertainty interval,
hard surge-multiplier cap, driver battery floor, cancellation-fee contracts,
deterministic dispatch scoring, bounded compute budget).
The host stack owns HTTP, schema validation, dispatch persistence, maps and queues.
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
SERVICE_NAME = "ride-dispatch-guard"
ENDPOINT_PATH = "/v1/rides/dispatch"

POLICY = PolicyRuntime(POLICY_PATH, HASH_PATH, entry="evaluate")

_FIELDS = (
    "pickup_eta_min",
    "pickup_eta_uncertainty_min",
    "surge_multiplier",
    "driver_battery_pct",
    "fare_cents",
    "cancellation_fee_cents",
    "pickup_distance_km",
)
_INT_FIELDS = ("fare_cents", "cancellation_fee_cents")
_FLOAT_FIELDS = (
    "pickup_eta_min",
    "pickup_eta_uncertainty_min",
    "surge_multiplier",
    "driver_battery_pct",
    "pickup_distance_km",
)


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
        value = data[key]
        if not _is_number(value):
            return None, ("INVALID_TYPE", f"Field {key} must be numeric")
        if not math.isfinite(float(value)):
            return None, ("NON_FINITE", f"Field {key} must be finite")

    for key in _INT_FIELDS:
        as_int = int(data[key])
        if data[key] != as_int:
            return None, ("INVALID_TYPE", f"Field {key} must be an integer")
    fare = int(data["fare_cents"])
    cancel_fee = int(data["cancellation_fee_cents"])

    eta = float(data["pickup_eta_min"])
    eta_unc = float(data["pickup_eta_uncertainty_min"])
    surge = float(data["surge_multiplier"])
    battery = float(data["driver_battery_pct"])
    distance = float(data["pickup_distance_km"])

    return {
        "pickup_eta_min": eta,
        "pickup_eta_uncertainty_min": eta_unc,
        "surge_multiplier": surge,
        "driver_battery_pct": battery,
        "fare_cents": fare,
        "cancellation_fee_cents": cancel_fee,
        "pickup_distance_km": distance,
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
        f"dispatch_score={result['dispatch_score']}",
        f"effective_fare_cents={result['effective_fare_cents']}",
        "approved=true",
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
