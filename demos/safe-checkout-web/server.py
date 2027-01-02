"""Thin host wrapper for the Safe Checkout Web Storefront demo.

All checkout business logic (prices, parcel mass, weight limit, ETA uncertainty,
and contracts) lives in the static, SHA-256-pinned policy.mj file. This module
only handles HTTP routing, strict JSON schema validation, number normalization,
and serving index.html. No .mj source is generated per request.
"""

from __future__ import annotations

import http.server
import json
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

from _shared.http_service import ReusableThreadingHTTPServer, _send_json, discard_body
from _shared.observability import emit_audit_line, get_registry
from _shared.policy_runtime import PolicyRuntime, classify_policy_error

POLICY_PATH = os.path.join(HERE, "policy.mj")
HASH_PATH = os.path.join(HERE, "policy.sha256")
MAX_BODY_BYTES = 64 * 1024
PORT = 8765
HOST = "127.0.0.1"

POLICY = PolicyRuntime(POLICY_PATH, HASH_PATH, entry="evaluate")
METRICS = get_registry("safe-checkout-web")

_ALLOWED_FIELDS = (
    "items",
    "sensor",
    "mount",
    "cable",
    "limit_kg",
    "promo_percent",
    "orders_last_hour",
    "failed_payments_last_hour",
    "refunds_last_hour",
    "account_age_days",
    "cancel_request",
    "minutes_since_order",
    "eta_hours",
    "eta_uncertainty_hours",
)
_INT_FIELDS = ("sensor", "mount", "cable", "orders_last_hour", "failed_payments_last_hour", "refunds_last_hour", "account_age_days")
_FLOAT_FIELDS = ("limit_kg", "promo_percent", "minutes_since_order", "eta_hours", "eta_uncertainty_hours")
_BOOL_FIELDS = ("cancel_request",)
_MAX_ITEMS = 10
_ITEM_ALLOWED_FIELDS = ("sku", "qty", "price_cents", "mass_g", "len_cm", "wid_cm", "hei_cm")
_ITEM_INT_FIELDS = ("qty", "price_cents")


def _is_number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float))


def _validate_items(value: Any) -> Tuple[Optional[list], Optional[Tuple[str, str]]]:
    """Schema check for the rich cart list. Domain bounds live in policy.mj."""
    if not isinstance(value, list):
        return None, ("INVALID_TYPE", "Field items must be a list")
    if len(value) > _MAX_ITEMS:
        return None, ("INVALID_TYPE", f"Field items must contain at most {_MAX_ITEMS} entries")
    items: list = []
    for idx, entry in enumerate(value):
        if not isinstance(entry, dict):
            return None, ("INVALID_TYPE", f"items[{idx}] must be an object")
        for key in entry:
            if key not in _ITEM_ALLOWED_FIELDS:
                return None, ("UNKNOWN_FIELD", f"Unknown field in items[{idx}]: {key}")
        sku = entry.get("sku")
        if not isinstance(sku, str) or not (1 <= len(sku) <= 64):
            return None, ("INVALID_TYPE", f"items[{idx}].sku must be a string of 1..64 characters")
        item: Dict[str, Any] = {"sku": sku}
        for key in _ITEM_ALLOWED_FIELDS[1:]:
            if key not in entry:
                continue
            val = entry[key]
            if not _is_number(val):
                return None, ("INVALID_TYPE", f"items[{idx}].{key} must be numeric")
            if not math.isfinite(float(val)):
                return None, ("NON_FINITE", f"items[{idx}].{key} must be finite")
            if key in _ITEM_INT_FIELDS:
                if float(val) != int(val):
                    return None, ("INVALID_TYPE", f"items[{idx}].{key} must be an integer")
                item[key] = int(val)
            else:
                item[key] = float(val)
        items.append(item)
    return items, None


def validate_payload(data: Any) -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[str, str]]]:
    """Validate JSON schema only; domain bounds live in policy.mj."""
    if not isinstance(data, dict):
        return None, ("INVALID_SCHEMA", "Request body must be a JSON object")
    for key in data:
        if key not in _ALLOWED_FIELDS:
            return None, ("UNKNOWN_FIELD", f"Unknown field: {key}")

    params: Dict[str, Any] = {}

    if "items" in data:
        items, err = _validate_items(data["items"])
        if err is not None:
            return None, err
        params["items"] = items

    for key in data:
        if key == "items":
            continue
        value = data[key]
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
            numeric = float(value)
            if numeric != int(numeric):
                return None, ("INVALID_TYPE", f"Field {key} must be an integer")
            params[key] = int(numeric)
        else:
            params[key] = float(value)
    return params, None


def _fmt_number(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def evaluate_checkout(params: Dict[str, Any]) -> Dict[str, Any]:
    """Run the static MiraPGL policy in-process (no generated source or temp files)."""
    t0 = time.perf_counter()
    try:
        result, elapsed_ms = POLICY.evaluate(params, engine="vm")
    except Exception as exc:
        if hasattr(exc, "code") or hasattr(exc, "category"):
            info = classify_policy_error(exc)
            METRICS.inc("policy_evaluations_total", ("safe-checkout-web", "rejected"))
            METRICS.observe_latency(
                "policy_evaluation_latency_seconds", time.perf_counter() - t0
            )
            emit_audit_line(
                "policy_evaluation",
                {
                    "service": "safe-checkout-web",
                    "stage": "mirapgl_policy",
                    "status": 422,
                    "approved": False,
                    "error_code": info["error_code"],
                    "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                },
            )
            return {
                "ok": False,
                "policy_sha256": POLICY.sha256,
                "safety_output": POLICY.safety_text,
                "run_output": (
                    f"[BLOCKED] {info['error_code']} ({info['category']}): {info['message']}"
                ),
                "policy_mj": POLICY.source,
                "error_code": info["error_code"],
                "category": info["category"],
                "message": info["message"],
            }
        raise
    METRICS.inc("policy_evaluations_total", ("safe-checkout-web", "approved"))
    METRICS.observe_latency("policy_evaluation_latency_seconds", elapsed_ms / 1000.0)
    emit_audit_line(
        "policy_evaluation",
        {
            "service": "safe-checkout-web",
            "stage": "mirapgl_policy",
            "status": 200,
            "approved": True,
            "elapsed_ms": round(elapsed_ms, 3),
        },
    )

    mass_text = f"{float(result['parcel_mass_kg']):.2f}".rstrip("0").rstrip(".")
    output = "\n".join(
        [
            f"line_items={_fmt_number(result['line_items'])}",
            f"piece_count={_fmt_number(result['piece_count'])}",
            f"subtotal_cents={_fmt_number(result['subtotal_cents'])}",
            f"items={_fmt_number(result['item_count'])}",
            f"promo_cents={_fmt_number(result['promo_cents'])}",
            f"net_total_cents={_fmt_number(result['net_total_cents'])}",
            f"refund_cents={_fmt_number(result['refund_cents'])}",
            f"fraud_score={_fmt_number(result['fraud_score'])}",
            f"parcel_mass={mass_text} kg",
            f"within_limit={str(result['within_limit']).lower()}",
            f"cancellation_eligible={str(result['cancellation_eligible']).lower()}",
            f"eta_min={_fmt_number(result['eta_min_hr'])} hr",
            f"eta_max={_fmt_number(result['eta_max_hr'])} hr",
        ]
    )
    return {
        "ok": True,
        "policy_sha256": POLICY.sha256,
        "safety_output": POLICY.safety_text,
        "run_output": output,
        "policy_mj": POLICY.source,
        "elapsed_ms": elapsed_ms,
        "result": result,
    }


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        if self.path == "/metrics":
            body = METRICS.render_prometheus().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path in ("/", "/index.html"):
            try:
                with open(os.path.join(HERE, "index.html"), "rb") as f:
                    data = f.read()
            except OSError:
                _send_json(self, 500, {"ok": False, "error_code": "INTERNAL_ERROR", "message": "index.html unavailable"})
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        _send_json(
            self,
            404,
            {"ok": False, "error_code": "NOT_FOUND", "message": "Use GET / or POST /api/validate"},
        )

    def do_POST(self) -> None:
        if self.headers.get("Transfer-Encoding"):
            self.close_connection = True  # chunked bodies are not read
        if self.path != "/api/validate":
            discard_body(self)
            _send_json(
                self,
                404,
                {"ok": False, "error_code": "NOT_FOUND", "message": "Unknown endpoint"},
                close=True,
            )
            return
        try:
            raw_len = self.headers.get("Content-Length", "0")
            length = int(raw_len)
        except ValueError:
            _send_json(self, 400, {"ok": False, "error_code": "INVALID_CONTENT_LENGTH", "message": "Content-Length must be an integer"}, close=True)
            return
        if length < 0:
            _send_json(self, 400, {"ok": False, "error_code": "INVALID_CONTENT_LENGTH", "message": "Content-Length must be non-negative"}, close=True)
            return
        if length > MAX_BODY_BYTES:
            discard_body(self)
            _send_json(self, 413, {"ok": False, "error_code": "PAYLOAD_TOO_LARGE", "message": f"Request body exceeds {MAX_BODY_BYTES} bytes"}, close=True)
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, OSError):
            _send_json(self, 400, {"ok": False, "error_code": "INVALID_JSON", "message": "Malformed JSON body"})
            return

        params, err = validate_payload(payload)
        if err is not None:
            code, message = err
            _send_json(
                self,
                422,
                {
                    "ok": False,
                    "error_code": code,
                    "message": message,
                    "policy_sha256": POLICY.sha256,
                    "safety_output": POLICY.safety_text,
                    "run_output": f"[BLOCKED] {code}: {message}",
                    "policy_mj": POLICY.source,
                },
            )
            return

        try:
            _send_json(self, 200, evaluate_checkout(params))  # type: ignore[arg-type]
        except Exception:
            _send_json(self, 500, {"ok": False, "error_code": "INTERNAL_ERROR", "message": "Internal storefront error"})


if __name__ == "__main__":
    print(f"MiraPGL Storefront running at http://{HOST}:{PORT} (policy sha256={POLICY.sha256[:12]}...)")
    ReusableThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
