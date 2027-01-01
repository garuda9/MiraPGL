import hashlib
import http.server
import json
import math
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
MIRAPGL = os.path.join(ROOT, "mirapgl.py")
POLICY_PATH = os.path.join(HERE, "policy.mj")
HASH_PATH = os.path.join(HERE, "policy.sha256")

def verify_policy_integrity():
    with open(POLICY_PATH, "rb") as f:
        actual = hashlib.sha256(f.read()).hexdigest().lower()
    with open(HASH_PATH, "r", encoding="utf-8") as f:
        expected = f.read().strip().split()[0].lower()
    if actual != expected:
        raise RuntimeError(f"Policy integrity mismatch: expected {expected}, got {actual}")
    return actual

def validate_payload(data):
    if not isinstance(data, dict):
        return None, ("INVALID_SCHEMA", "Request body must be a JSON object")
    required = ("subtotal_cents", "discount_cents", "item_count", "parcel_mass_kg", "carrier_limit_kg")
    for k in required:
        if k not in data:
            return None, ("MISSING_FIELD", f"Missing required field: {k}")
        if isinstance(data[k], bool) or not isinstance(data[k], (int, float)):
            return None, ("INVALID_TYPE", f"Field {k} must be numeric")
        if not math.isfinite(float(data[k])):
            return None, ("NON_FINITE", f"Field {k} must be finite")

    subtotal = int(data["subtotal_cents"])
    discount = int(data["discount_cents"])
    items = int(data["item_count"])
    mass = float(data["parcel_mass_kg"])
    limit = float(data["carrier_limit_kg"])

    if data["subtotal_cents"] != subtotal or data["discount_cents"] != discount or data["item_count"] != items:
        return None, ("INVALID_TYPE", "subtotal_cents, discount_cents, and item_count must be integers")
    if items <= 0:
        return None, ("CONTRACT_ITEMS", "item_count must be > 0")
    if subtotal <= 0:
        return None, ("CONTRACT_SUBTOTAL", "subtotal_cents must be > 0")
    if discount < 0 or discount > subtotal:
        return None, ("CONTRACT_DISCOUNT", "discount_cents must be between 0 and subtotal_cents")
    if mass <= 0.0:
        return None, ("CONTRACT_MASS", "parcel_mass_kg must be > 0")
    if limit <= 0.0 or limit > 100.0:
        return None, ("CONTRACT_LIMIT", "carrier_limit_kg must be in (0, 100]")
    if mass > limit:
        return None, ("CONTRACT_OVERWEIGHT", f"parcel_mass_kg ({mass} kg) exceeds carrier_limit_kg ({limit} kg)")

    return {
        "subtotal_cents": subtotal,
        "discount_cents": discount,
        "item_count": items,
        "parcel_mass_kg": mass,
        "carrier_limit_kg": limit,
    }, None

def evaluate_with_mirapgl(params, mode="run"):
    verify_policy_integrity()
    with open(POLICY_PATH, "r", encoding="utf-8") as f:
        src = f.read()

    # Replace only pinned numeric constants from validated schema (never raw strings)
    src = (
        src.replace("let subtotal_cents = 6796", f"let subtotal_cents = {params['subtotal_cents']}")
           .replace("let discount_cents = 500", f"let discount_cents = {params['discount_cents']}")
           .replace("let item_count = 4", f"let item_count = {params['item_count']}")
           .replace("let parcel_mass = 1.3 kg", f"let parcel_mass = {params['parcel_mass_kg']} kg")
           .replace("let carrier_limit = 2.0 kg", f"let carrier_limit = {params['carrier_limit_kg']} kg")
    )

    with tempfile.NamedTemporaryFile(mode="w", suffix=".mj", delete=False, encoding="utf-8") as tmp:
        tmp.write(src)
        tmp_path = tmp.name

    t0 = time.perf_counter()
    try:
        chk = subprocess.run([sys.executable, MIRAPGL, "check", tmp_path],
                             capture_output=True, text=True, timeout=15)
        exe = subprocess.run([sys.executable, MIRAPGL, mode, tmp_path],
                             capture_output=True, text=True, timeout=15)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        ok = (chk.returncode == 0 and exe.returncode == 0 and "approved=true" in exe.stdout)
        return {
            "approved": ok,
            "mode": mode,
            "elapsed_ms": elapsed_ms,
            "safety": (chk.stdout + chk.stderr).strip(),
            "output": (exe.stdout + exe.stderr).strip(),
        }
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

class Handler(http.server.BaseHTTPRequestHandler):
    def _send_json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            try:
                sha = verify_policy_integrity()
                self._send_json(200, {
                    "status": "ok",
                    "policy_sha256": sha,
                    "mirapgl_path_exists": os.path.exists(MIRAPGL),
                    "timestamp": int(time.time()),
                })
            except Exception as exc:
                self._send_json(500, {"status": "error", "error": str(exc)})
            return
        self._send_json(404, {"error_code": "NOT_FOUND", "message": "Use GET /health or POST /v1/orders/validate"})

    def do_POST(self):
        if self.path != "/v1/orders/validate":
            self._send_json(404, {"error_code": "NOT_FOUND", "message": "Unknown endpoint"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            payload = json.loads(raw)
        except Exception:
            self._send_json(400, {"approved": False, "error_code": "INVALID_JSON", "message": "Malformed JSON body"})
            return

        params, err = validate_payload(payload)
        if err:
            code, msg = err
            self._send_json(422, {"approved": False, "error_code": code, "stage": "schema_contract", "message": msg})
            return

        try:
            result = evaluate_with_mirapgl(params, mode="vm")
            self._send_json(200 if result["approved"] else 422, result)
        except Exception as exc:
            self._send_json(500, {"approved": False, "error_code": "ENGINE_ERROR", "message": str(exc)})

if __name__ == "__main__":
    sha = verify_policy_integrity()
    port = int(os.environ.get("PORT", "8080"))
    print(f"marketplace-order-guard listening on http://127.0.0.1:{port} (policy sha256={sha[:12]}...)")
    http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()