import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import server

from _shared.http_service import ReusableThreadingHTTPServer
from _shared.policy_runtime import PolicyIntegrityError, PolicyRuntime


def _valid_payload(**overrides):
    payload = {"sensor": 1, "mount": 2, "cable": 1, "limit_kg": 2.0}
    payload.update(overrides)
    return payload


class TestSafeCheckoutStorefront(unittest.TestCase):
    def test_policy_integrity_and_safety(self):
        self.assertEqual(len(server.POLICY.sha256), 64)
        self.assertEqual(server.POLICY.verify_integrity_now(), server.POLICY.sha256)
        self.assertIn("[SAFETY] PASS", server.POLICY.safety_text)
        self.assertIn("zero_gc_compatible=True", server.POLICY.safety_text)

    def test_valid_checkout(self):
        params, err = server.validate_payload(_valid_payload())
        self.assertIsNone(err)
        res = server.evaluate_checkout(params)
        self.assertTrue(res["ok"])
        self.assertEqual(res["result"]["subtotal_cents"], 6796)
        self.assertEqual(res["result"]["item_count"], 4)
        self.assertAlmostEqual(res["result"]["parcel_mass_kg"], 1.3, places=6)
        self.assertTrue(res["result"]["within_limit"])
        self.assertEqual(res["result"]["eta_min_hr"], 42.0)
        self.assertEqual(res["result"]["eta_max_hr"], 54.0)
        self.assertIn("subtotal_cents=6796", res["run_output"])
        self.assertIn("policy_mj", res)

    def test_boundary_mass_equal_to_limit(self):
        params, err = server.validate_payload(_valid_payload(sensor=10, mount=0, cable=0, limit_kg=4.5))
        self.assertIsNone(err)
        res = server.evaluate_checkout(params)
        self.assertTrue(res["ok"])
        self.assertTrue(res["result"]["within_limit"])

    def test_overweight_and_empty_cart_blocked_by_static_policy(self):
        for payload in (
            _valid_payload(sensor=10, mount=0, cable=0, limit_kg=4.4),
            _valid_payload(sensor=0, mount=0, cable=0, limit_kg=2.0),
        ):
            params, err = server.validate_payload(payload)
            self.assertIsNone(err)
            res = server.evaluate_checkout(params)
            self.assertFalse(res["ok"])
            self.assertEqual(res["error_code"], "CONTRACT_VIOLATION")
            self.assertIn("[BLOCKED]", res["run_output"])

    def test_schema_only_validation_and_policy_enforces_bounds(self):
        params, err = server.validate_payload({"sensor": 1, "mount": 2, "cable": 1, "limit_kg": 2.0})
        self.assertIsNone(err)
        self.assertEqual(params, {"sensor": 1, "mount": 2, "cable": 1, "limit_kg": 2.0})
        for payload in (
            {"sensor": 51, "mount": 0, "cable": 0, "limit_kg": 2.0},
            {"sensor": -1, "mount": 0, "cable": 0, "limit_kg": 2.0},
            {"sensor": 1, "mount": 1, "cable": 1, "limit_kg": 26.0},
            {"sensor": 1, "mount": 1, "cable": 1, "limit_kg": 0.4},
        ):
            params, err = server.validate_payload(payload)
            self.assertIsNone(err)
            res = server.evaluate_checkout(params)
            self.assertFalse(res["ok"])
            self.assertEqual(res["error_code"], "CONTRACT_VIOLATION")
        self.assertEqual(server.validate_payload("not-an-object")[1][0], "INVALID_SCHEMA")
        self.assertEqual(server.validate_payload({"extra": 1})[1][0], "UNKNOWN_FIELD")
        self.assertEqual(server.validate_payload({"sensor": "1"})[1][0], "INVALID_TYPE")
        self.assertEqual(server.validate_payload({"sensor": True})[1][0], "INVALID_TYPE")
        self.assertEqual(server.validate_payload({"sensor": 1.9})[1][0], "INVALID_TYPE")
        self.assertEqual(server.validate_payload({"limit_kg": float("nan")})[1][0], "NON_FINITE")

    def test_tampered_policy_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            policy = os.path.join(tmp, "policy.mj")
            pin = os.path.join(tmp, "policy.sha256")
            with open(server.POLICY_PATH, "r", encoding="utf-8") as f:
                source = f.read()
            with open(server.HASH_PATH, "r", encoding="utf-8") as f:
                digest = f.read().strip().split()[0]
            with open(policy, "w", encoding="utf-8") as f:
                f.write(source + "\n# tampered\n")
            with open(pin, "w", encoding="utf-8") as f:
                f.write(digest + "\n")
            with self.assertRaises(PolicyIntegrityError):
                PolicyRuntime(policy, pin, entry="evaluate")


class TestSafeCheckoutStorefrontHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)

    def _request(self, method, path, body=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method)
        if body is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.headers.get("Content-Type", ""), resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, exc.headers.get("Content-Type", ""), exc.read().decode("utf-8")
            finally:
                exc.close()

    def test_get_index(self):
        status, content_type, text = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", content_type)
        self.assertIn("Validate Checkout with MiraPGL", text)
        self.assertEqual(self._request("GET", "/missing")[0], 404)

    def test_post_valid_and_blocked_json(self):
        status, content_type, raw = self._request("POST", "/api/validate", _valid_payload())
        self.assertEqual(status, 200)
        self.assertIn("application/json", content_type)
        body = json.loads(raw)
        self.assertTrue(body["ok"])
        self.assertEqual(body["result"]["subtotal_cents"], 6796)
        self.assertEqual(body["policy_sha256"], server.POLICY.sha256)

        status, _, raw = self._request("POST", "/api/validate", _valid_payload(sensor=50, mount=0, cable=0, limit_kg=2.0))
        self.assertEqual(status, 200)
        body = json.loads(raw)
        self.assertFalse(body["ok"])
        self.assertEqual(body["error_code"], "CONTRACT_VIOLATION")

    def test_post_errors(self):
        status, _, raw = self._request("POST", "/api/validate", b"{broken")
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw)["error_code"], "INVALID_JSON")

        status, _, raw = self._request("POST", "/api/validate", {"extra": 1})
        self.assertEqual(status, 422)
        self.assertEqual(json.loads(raw)["error_code"], "UNKNOWN_FIELD")

        status, _, raw = self._request("POST", "/api/validate", b"x" * (server.MAX_BODY_BYTES + 1))
        self.assertEqual(status, 413)
        self.assertEqual(json.loads(raw)["error_code"], "PAYLOAD_TOO_LARGE")

        self.assertEqual(self._request("POST", "/missing", {})[0], 404)


if __name__ == "__main__":
    unittest.main()
