"""inventory-allocation-guard production policy service wrapper.

MiraPGL owns the static policy in policy.mj (zero-oversell stock reservation
invariants, markdown margin floor, warehouse lead-time uncertainty interval,
restock trigger thresholds, bounded compute budget).
The host stack owns HTTP, schema validation, warehouse databases, ledgers and queues.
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
SERVICE_NAME = "inventory-allocation-guard"
ENDPOINT_PATH = "/v1/inventory/allocate"

POLICY = PolicyRuntime(POLICY_PATH, HASH_PATH, entry="evaluate")

_FIELDS = (
    "requested_units",
    "on_hand_units",
    "reserved_units",
    "reorder_point_units",
    "unit_price_cents",
    "unit_cost_cents",
    "markdown_pct",
    "warehouse_lead_time_hr",
    "lead_time_uncertainty_hr",
)
_INT_FIELDS = (
    "requested_units",
    "on_hand_units",
    "reserved_units",
    "reorder_point_units",
    "unit_price_cents",
    "unit_cost_cents",
)
_FLOAT_FIELDS = (
    "markdown_pct",
    "warehouse_lead_time_hr",
    "lead_time_uncertainty_hr",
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

    requested = int(data["requested_units"])
    on_hand = int(data["on_hand_units"])
    reserved = int(data["reserved_units"])
    reorder_point = int(data["reorder_point_units"])
    price_cents = int(data["unit_price_cents"])
    cost_cents = int(data["unit_cost_cents"])
    markdown_pct = float(data["markdown_pct"])
    lead_hr = float(data["warehouse_lead_time_hr"])
    lead_unc_hr = float(data["lead_time_uncertainty_hr"])

    return {
        "requested_units": requested,
        "on_hand_units": on_hand,
        "reserved_units": reserved,
        "reorder_point_units": reorder_point,
        "unit_price_cents": price_cents,
        "unit_cost_cents": cost_cents,
        "markdown_pct": markdown_pct,
        "warehouse_lead_time_hr": lead_hr,
        "lead_time_uncertainty_hr": lead_unc_hr,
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
        f"remaining_units={result['remaining_units']}",
        f"restock_required={result['restock_required']}",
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
