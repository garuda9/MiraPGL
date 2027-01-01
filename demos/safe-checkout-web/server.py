import http.server
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
MIRAPGL = os.path.join(ROOT, "mirapgl.py")
HERE = os.path.dirname(os.path.abspath(__file__))

PRICES_CENTS = {"sensor": 2999, "mount": 1499, "cable": 799}
MASS_KG = {"sensor": 0.45, "mount": 0.35, "cable": 0.15}

def build_mj(q_sensor, q_mount, q_cable, limit_kg):
    subtotal = (
        q_sensor * PRICES_CENTS["sensor"]
        + q_mount * PRICES_CENTS["mount"]
        + q_cable * PRICES_CENTS["cable"]
    )
    total_mass = round(
        q_sensor * MASS_KG["sensor"]
        + q_mount * MASS_KG["mount"]
        + q_cable * MASS_KG["cable"],
        2,
    )
    total_items = q_sensor + q_mount + q_cable
    return f"""print("[MISSION] MiraPGL Storefront Checkout")

budget steps=200, energy=5000 J:
    let subtotal_cents = {subtotal}
    let item_count = {total_items}
    let parcel_mass = {total_mass} kg
    let max_limit = {limit_kg} kg
    let eta = 48 hr +- 6 hr

    fn verify_order(items, mass, limit):
        require items > 0
        require mass <= limit
        ensure mass >= 0 kg
        return mass <= limit

    let ok = verify_order(item_count, parcel_mass, max_limit)
    print("subtotal_cents=" + str(subtotal_cents))
    print("items=" + str(item_count))
    print("parcel_mass=" + str(parcel_mass))
    print("within_limit=" + str(ok))
    print("eta_min=" + str(eta.min))
    print("eta_max=" + str(eta.max))
"""

class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != "/api/validate":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        q_sensor = max(0, min(50, int(payload.get("sensor", 0))))
        q_mount = max(0, min(50, int(payload.get("mount", 0))))
        q_cable = max(0, min(50, int(payload.get("cable", 0))))
        limit_kg = max(0.5, min(25.0, float(payload.get("limit_kg", 2.0))))

        mj_code = build_mj(q_sensor, q_mount, q_cable, limit_kg)
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".mj", delete=False, encoding="utf-8"
        ) as tmp:
            tmp.write(mj_code)
            tmp_path = tmp.name

        try:
            chk = subprocess.run(
                [sys.executable, MIRAPGL, "check", tmp_path],
                capture_output=True, text=True, timeout=15
            )
            run = subprocess.run(
                [sys.executable, MIRAPGL, "run", tmp_path],
                capture_output=True, text=True, timeout=15
            )
            body = json.dumps({
                "ok": chk.returncode == 0 and run.returncode == 0,
                "safety_output": (chk.stdout + chk.stderr).strip(),
                "run_output": (run.stdout + run.stderr).strip(),
                "generated_mj": mj_code,
            }).encode("utf-8")
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

if __name__ == "__main__":
    port = 8765
    print(f"MiraPGL Storefront running at http://127.0.0.1:{port}")
    http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()