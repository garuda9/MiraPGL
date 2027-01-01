"""marketplace-order-guard production policy service wrapper.

MiraPGL owns the static policy in policy.mj (pricing/discount/refund invariants,
kg parcel limits, hr ETA uncertainty intervals, compute budget).
The host stack owns HTTP, schema validation, persistence, payments and queues.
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
SERVICE_NAME = "marketplace-order-guard"
ENDPOINT_PATH = "/v1/orders/validate"

POLICY = PolicyRuntime(POLICY_PATH, HASH_PATH, entry="evaluate")

_REQUIRED_FIELDS = (
    "subtotal_cents",
    "discount_cents",
    "item_count",
    "parcel_mass_kg",
    "carrier_limit_kg",
)
_OPTIONAL_DEFAULTS = {
    "refund_cents": 0,
    "refund_cap_cents": None,
    "min_net_total_cents": 0,
    "eta_hours": 48.0,
    "eta_uncertainty_hours": 6.0,
}
_ALLOWED_FIELDS = set(_REQUIRED_FIELDS) | set(_OPTIONAL_DEFAULTS)


def verify_policy_integrity() -> str:
    return _verify_integrity(POLICY_PATH, HASH_PATH)


def _is_number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float))


def validate_payload(data: Any) -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[str, str]]]:
    if not isinstance(data, dict):
        return None, ("INVALID_SCHEMA", "Request body must be a JSON object")

    for key in data:
        if key not in _ALLOWED_FIELDS:
            return None, ("UNKNOWN_FIELD", f"Unknown field: {key}")
    for key in _REQUIRED_FIELDS:
        if key not in data:
            return None, ("MISSING_FIELD", f"Missing required field: {key}")

    for key in _ALLOWED_FIELDS:
        if key not in data:
            continue
        value = data[key]
        if key in ("refund_cents", "refund_cap_cents", "min_net_total_cents") and value is None and _OPTIONAL_DEFAULTS[key] is None:
            continue
        if not _is_number(value):
            return None, ("INVALID_TYPE", f"Field {key} must be numeric")
        if not math.isfinite(float(value)):
            return None, ("NON_FINITE", f"Field {key} must be finite")

    subtotal = int(data["subtotal_cents"])
    discount = int(data["discount_cents"])
    items = int(data["item_count"])
    if data["subtotal_cents"] != subtotal or data["discount_cents"] != discount or data["item_count"] != items:
        return None, ("INVALID_TYPE", "subtotal_cents, discount_cents, and item_count must be integers")

    refund = data.get("refund_cents", _OPTIONAL_DEFAULTS["refund_cents"])
    if refund is None:
        refund = 0
    refund_cap_raw = data.get("refund_cap_cents", _OPTIONAL_DEFAULTS["refund_cap_cents"])
    refund_cap = subtotal if refund_cap_raw is None else int(refund_cap_raw)
    if refund_cap_raw is not None and refund_cap_raw != refund_cap:
        return None, ("INVALID_TYPE", "refund_cap_cents must be an integer")
    min_net_raw = data.get("min_net_total_cents", _OPTIONAL_DEFAULTS["min_net_total_cents"])
    min_net = int(min_net_raw)
    if min_net_raw != min_net:
        return None, ("INVALID_TYPE", "min_net_total_cents must be an integer")
    if not isinstance(refund, int) or float(refund) != int(refund):
        return None, ("INVALID_TYPE", "refund_cents must be an integer")
    refund = int(refund)

    mass = float(data["parcel_mass_kg"])
    limit = float(data["carrier_limit_kg"])
    eta_hours = float(data.get("eta_hours", _OPTIONAL_DEFAULTS["eta_hours"]))
    eta_uncertainty = float(data.get("eta_uncertainty_hours", _OPTIONAL_DEFAULTS["eta_uncertainty_hours"]))

    return {
        "subtotal_cents": subtotal,
        "discount_cents": discount,
        "item_count": items,
        "refund_cents": refund,
        "refund_cap_cents": refund_cap,
        "min_net_total_cents": min_net,
        "parcel_mass_kg": mass,
        "carrier_limit_kg": limit,
        "eta_hours": eta_hours,
        "eta_uncertainty_hours": eta_uncertainty,
    }, None


def _fmt_number(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def evaluate_with_mirapgl(params: Dict[str, Any], mode: str = "vm") -> Dict[str, Any]:
    """Evaluate the static policy in-process (no generated source, no temp .mj)."""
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
        f"net_cents={_fmt_number(result['net_total_cents'])}",
        f"parcel_mass={_fmt_number(result['parcel_mass_kg'])} kg",
        f"eta_min={_fmt_number(result['eta_min_hr'])} hr",
        f"eta_max={_fmt_number(result['eta_max_hr'])} hr",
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
