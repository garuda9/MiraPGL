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
    "items",
    "carrier_limit_kg",
)
_OPTIONAL_DEFAULTS: Dict[str, Any] = {
    "promo_percent": 0.0,
    "min_net_total_cents": 0,
    "orders_last_hour": 0,
    "failed_payments_last_hour": 0,
    "refunds_last_hour": 0,
    "account_age_days": 365,
    "cancel_request": False,
    "minutes_since_order": 0.0,
    "eta_hours": 48.0,
    "eta_uncertainty_hours": 6.0,
}
_ALLOWED_FIELDS = set(_REQUIRED_FIELDS) | set(_OPTIONAL_DEFAULTS)
_INT_FIELDS = (
    "min_net_total_cents",
    "orders_last_hour",
    "failed_payments_last_hour",
    "refunds_last_hour",
    "account_age_days",
)
_FLOAT_FIELDS = ("carrier_limit_kg", "promo_percent", "minutes_since_order", "eta_hours", "eta_uncertainty_hours")
_BOOL_FIELDS = ("cancel_request",)
_MAX_ITEMS = 10
_ITEM_REQUIRED_FIELDS = ("sku", "qty", "price_cents", "mass_g", "len_cm", "wid_cm", "hei_cm")
_ITEM_INT_FIELDS = ("qty", "price_cents")
_ITEM_FLOAT_FIELDS = ("mass_g", "len_cm", "wid_cm", "hei_cm")


# v1.2.0 request form: precomputed totals instead of an itemized invoice.
_SUMMARY_REQUIRED_FIELDS = (
    "subtotal_cents",
    "discount_cents",
    "item_count",
    "parcel_mass_kg",
    "carrier_limit_kg",
)
_SUMMARY_OPTIONAL_DEFAULTS: Dict[str, Any] = {
    "refund_cents": 0,
    "refund_cap_cents": None,
    "min_net_total_cents": 0,
    "eta_hours": 48.0,
    "eta_uncertainty_hours": 6.0,
}
_SUMMARY_ALLOWED_FIELDS = set(_SUMMARY_REQUIRED_FIELDS) | set(_SUMMARY_OPTIONAL_DEFAULTS)
# A request without "items" that uses any of these is a summary-form request.
_SUMMARY_ONLY_FIELDS = _SUMMARY_ALLOWED_FIELDS - _ALLOWED_FIELDS


def verify_policy_integrity() -> str:
    return _verify_integrity(POLICY_PATH, HASH_PATH)


def _is_number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float))


def _validate_items(value: Any) -> Tuple[Optional[list], Optional[Tuple[str, str]]]:
    """Schema check for the itemized invoice. Domain bounds live in policy.mj."""
    if not isinstance(value, list):
        return None, ("INVALID_TYPE", "Field items must be a list")
    if len(value) > _MAX_ITEMS:
        return None, ("INVALID_TYPE", f"Field items must contain at most {_MAX_ITEMS} entries")
    items: list = []
    for idx, entry in enumerate(value):
        if not isinstance(entry, dict):
            return None, ("INVALID_TYPE", f"items[{idx}] must be an object")
        for key in entry:
            if key not in _ITEM_REQUIRED_FIELDS:
                return None, ("UNKNOWN_FIELD", f"Unknown field in items[{idx}]: {key}")
        for key in _ITEM_REQUIRED_FIELDS:
            if key not in entry:
                return None, ("MISSING_FIELD", f"Missing required field in items[{idx}]: {key}")
        sku = entry["sku"]
        if not isinstance(sku, str) or not (1 <= len(sku) <= 64):
            return None, ("INVALID_TYPE", f"items[{idx}].sku must be a string of 1..64 characters")
        item: Dict[str, Any] = {"sku": sku}
        for key in _ITEM_INT_FIELDS:
            val = entry[key]
            if not _is_number(val):
                return None, ("INVALID_TYPE", f"items[{idx}].{key} must be numeric")
            if not math.isfinite(float(val)):
                return None, ("NON_FINITE", f"items[{idx}].{key} must be finite")
            if float(val) != int(val):
                return None, ("INVALID_TYPE", f"items[{idx}].{key} must be an integer")
            item[key] = int(val)
        for key in _ITEM_FLOAT_FIELDS:
            val = entry[key]
            if not _is_number(val):
                return None, ("INVALID_TYPE", f"items[{idx}].{key} must be numeric")
            if not math.isfinite(float(val)):
                return None, ("NON_FINITE", f"items[{idx}].{key} must be finite")
            item[key] = float(val)
        items.append(item)
    return items, None


def _validate_summary_payload(data: Any) -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[str, str]]]:
    """Schema check for the v1.2.0 summary form, kept identical to v1.2.0."""
    if not isinstance(data, dict):
        return None, ("INVALID_SCHEMA", "Request body must be a JSON object")

    for key in data:
        if key not in _SUMMARY_ALLOWED_FIELDS:
            return None, ("UNKNOWN_FIELD", f"Unknown field: {key}")
    for key in _SUMMARY_REQUIRED_FIELDS:
        if key not in data:
            return None, ("MISSING_FIELD", f"Missing required field: {key}")

    for key in _SUMMARY_ALLOWED_FIELDS:
        if key not in data:
            continue
        value = data[key]
        if key in ("refund_cents", "refund_cap_cents", "min_net_total_cents") and value is None and _SUMMARY_OPTIONAL_DEFAULTS[key] is None:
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

    refund = data.get("refund_cents", _SUMMARY_OPTIONAL_DEFAULTS["refund_cents"])
    if refund is None:
        refund = 0
    refund_cap_raw = data.get("refund_cap_cents", _SUMMARY_OPTIONAL_DEFAULTS["refund_cap_cents"])
    refund_cap = subtotal if refund_cap_raw is None else int(refund_cap_raw)
    if refund_cap_raw is not None and refund_cap_raw != refund_cap:
        return None, ("INVALID_TYPE", "refund_cap_cents must be an integer")
    min_net_raw = data.get("min_net_total_cents", _SUMMARY_OPTIONAL_DEFAULTS["min_net_total_cents"])
    min_net = int(min_net_raw)
    if min_net_raw != min_net:
        return None, ("INVALID_TYPE", "min_net_total_cents must be an integer")
    if not isinstance(refund, int) or float(refund) != int(refund):
        return None, ("INVALID_TYPE", "refund_cents must be an integer")
    refund = int(refund)

    mass = float(data["parcel_mass_kg"])
    limit = float(data["carrier_limit_kg"])
    eta_hours = float(data.get("eta_hours", _SUMMARY_OPTIONAL_DEFAULTS["eta_hours"]))
    eta_uncertainty = float(data.get("eta_uncertainty_hours", _SUMMARY_OPTIONAL_DEFAULTS["eta_uncertainty_hours"]))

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


def validate_payload(data: Any) -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[str, str]]]:
    if not isinstance(data, dict):
        return None, ("INVALID_SCHEMA", "Request body must be a JSON object")

    if "items" not in data and any(key in _SUMMARY_ONLY_FIELDS for key in data):
        return _validate_summary_payload(data)

    for key in data:
        if key not in _ALLOWED_FIELDS:
            return None, ("UNKNOWN_FIELD", f"Unknown field: {key}")
    for key in _REQUIRED_FIELDS:
        if key not in data:
            return None, ("MISSING_FIELD", f"Missing required field: {key}")

    params: Dict[str, Any] = {}

    items, err = _validate_items(data["items"])
    if err is not None:
        return None, err
    params["items"] = items

    for key, default in _OPTIONAL_DEFAULTS.items():
        value = data.get(key, default)
        if key in _BOOL_FIELDS:
            if not isinstance(value, bool):
                return None, ("INVALID_TYPE", f"Field {key} must be a boolean")
            params[key] = value
            continue
        if not _is_number(value):
            return None, ("INVALID_TYPE", f"Field {key} must be numeric")
        if not math.isfinite(float(value)):
            return None, ("NON_FINITE", f"Field {key} must be finite")
        if key in _INT_FIELDS:
            if float(value) != int(value):
                return None, ("INVALID_TYPE", f"Field {key} must be an integer")
            params[key] = int(value)
        else:
            params[key] = float(value)

    limit_raw = data["carrier_limit_kg"]
    if not _is_number(limit_raw):
        return None, ("INVALID_TYPE", "Field carrier_limit_kg must be numeric")
    if not math.isfinite(float(limit_raw)):
        return None, ("NON_FINITE", "Field carrier_limit_kg must be finite")
    params["carrier_limit_kg"] = float(limit_raw)

    return params, None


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
    if "items" in params:
        output = "\n".join([
            f"item_count={_fmt_number(result['item_count'])}",
            f"subtotal_cents={_fmt_number(result['subtotal_cents'])}",
            f"discount_cents={_fmt_number(result['discount_cents'])}",
            f"net_cents={_fmt_number(result['net_total_cents'])}",
            f"refund_cents={_fmt_number(result['refund_cents'])}",
            f"fraud_score={_fmt_number(result['fraud_score'])}",
            f"parcel_mass={_fmt_number(result['parcel_mass_kg'])} kg",
            f"eta_min={_fmt_number(result['eta_min_hr'])} hr",
            f"eta_max={_fmt_number(result['eta_max_hr'])} hr",
            "approved=true",
        ])
    else:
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
