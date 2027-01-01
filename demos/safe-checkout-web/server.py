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
from typing import Any, Dict, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
BLUEPRINTS = os.path.join(ROOT, "blueprints")
for _p in (ROOT, BLUEPRINTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from _shared.http_service import ReusableThreadingHTTPServer
from _shared.policy_runtime import PolicyRuntime, classify_policy_error

POLICY_PATH = os.path.join(HERE, "policy.mj")
HASH_PATH = os.path.join(HERE, "policy.sha256")
MAX_BODY_BYTES = 64 * 1024
PORT = 8765
HOST = "127.0.0.1"

POLICY = PolicyRuntime(POLICY_PATH, HASH_PATH, entry="evaluate")

_ALLOWED_FIELDS = ("sensor", "mount", "cable", "limit_kg")
_INT_FIELDS = ("sensor", "mount", "cable")


def _is_number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float))


def validate_payload(data: Any) -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[str, str]]]:
    """Validate JSON schema only; domain bounds live in policy.mj."""
    if not isinstance(data, dict):
        return None, ("INVALID_SCHEMA", "Request body must be a JSON object")
    for key in data:
        if key not in _ALLOWED_FIELDS:
            return None, ("UNKNOWN_FIELD", f"Unknown field: {key}")

    params: Dict[str, Any] = {}
    for key in _ALLOWED_FIELDS:
        default = 2.0 if key == "limit_kg" else 0
        value = data.get(key, default)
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
    try:
        result, elapsed_ms = POLICY.evaluate(params, engine="vm")
    except Exception as exc:
        if hasattr(exc, "code") or hasattr(exc, "category"):
            info = classify_policy_error(exc)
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

    mass_text = f"{float(result['parcel_mass_kg']):.2f}".rstrip("0").rstrip(".")
    output = "\n".join(
        [
            f"subtotal_cents={_fmt_number(result['subtotal_cents'])}",
            f"items={_fmt_number(result['item_count'])}",
            f"parcel_mass={mass_text} kg",
            f"within_limit={str(result['within_limit']).lower()}",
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


def _send_json(handler: http.server.BaseHTTPRequestHandler, status: int, payload: Dict[str, Any]) -> None:
    body = json.dumps(payload).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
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
        if self.path != "/api/validate":
            _send_json(
                self,
                404,
                {"ok": False, "error_code": "NOT_FOUND", "message": "Unknown endpoint"},
            )
            return
        try:
            raw_len = self.headers.get("Content-Length", "0")
            length = int(raw_len)
        except ValueError:
            _send_json(self, 400, {"ok": False, "error_code": "INVALID_CONTENT_LENGTH", "message": "Content-Length must be an integer"})
            return
        if length < 0:
            _send_json(self, 400, {"ok": False, "error_code": "INVALID_CONTENT_LENGTH", "message": "Content-Length must be non-negative"})
            return
        if length > MAX_BODY_BYTES:
            _send_json(self, 413, {"ok": False, "error_code": "PAYLOAD_TOO_LARGE", "message": f"Request body exceeds {MAX_BODY_BYTES} bytes"})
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
