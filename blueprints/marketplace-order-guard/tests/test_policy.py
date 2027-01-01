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
from _shared.policy_runtime import PolicyIntegrityError, PolicyRuntime, verify_policy_integrity
from mirapgl.runtime import ContractError


def _policy_request(**overrides):
    req = {
        "subtotal_cents": 6796,
        "discount_cents": 500,
        "item_count": 4,
        "refund_cents": 0,
        "refund_cap_cents": 6796,
        "min_net_total_cents": 0,
        "parcel_mass_kg": 1.3,
        "carrier_limit_kg": 2.0,
        "eta_hours": 48.0,
        "eta_uncertainty_hours": 6.0,
    }
    req.update(overrides)
    return req


class TestMarketplaceOrderGuard(unittest.TestCase):
    def test_policy_integrity_passes(self):
        sha = server.verify_policy_integrity()
        self.assertEqual(len(sha), 64)

    def test_policy_integrity_tamper_is_rejected(self):
        with open(server.POLICY_PATH, "r", encoding="utf-8") as f:
            source = f.read()
        with tempfile.TemporaryDirectory() as tmp:
            tampered = os.path.join(tmp, "policy.mj")
            hash_file = os.path.join(tmp, "policy.sha256")
            with open(tampered, "w", encoding="utf-8") as f:
                f.write(source + "\n# tampered\n")
            with open(hash_file, "w", encoding="utf-8") as f:
                f.write(f"{server.POLICY.sha256}  policy.mj\n")
            with self.assertRaises(PolicyIntegrityError):
                verify_policy_integrity(tampered, hash_file)
            with self.assertRaises(PolicyIntegrityError):
                PolicyRuntime(tampered, hash_file)

    def test_happy_path_approved(self):
        params, err = server.validate_payload({
            "subtotal_cents": 6796,
            "discount_cents": 500,
            "item_count": 4,
            "parcel_mass_kg": 1.3,
            "carrier_limit_kg": 2.0,
        })
        self.assertIsNone(err)
        res = server.evaluate_with_mirapgl(params, mode="vm")
        self.assertTrue(res["approved"])
        self.assertIn("[SAFETY] PASS", res["safety"])
        self.assertIn("net_cents=6296", res["output"])
        self.assertEqual(res["result"]["net_total_cents"], 6296)
        self.assertEqual(res["result"]["eta_min_hr"], 42.0)
        self.assertEqual(res["result"]["eta_max_hr"], 54.0)

    def test_policy_rejects_zero_items_negative_subtotal_discount_and_overweight(self):
        for payload in (
            {
                "subtotal_cents": 1000, "discount_cents": 0, "item_count": 0,
                "parcel_mass_kg": 0.5, "carrier_limit_kg": 2.0,
            },
            {
                "subtotal_cents": -500, "discount_cents": 0, "item_count": 1,
                "parcel_mass_kg": 0.5, "carrier_limit_kg": 2.0,
            },
            {
                "subtotal_cents": 1000, "discount_cents": 1200, "item_count": 1,
                "parcel_mass_kg": 0.5, "carrier_limit_kg": 2.0,
            },
            {
                "subtotal_cents": 1000, "discount_cents": 0, "item_count": 2,
                "parcel_mass_kg": 3.5, "carrier_limit_kg": 2.0,
            },
        ):
            params, err = server.validate_payload(payload)
            self.assertIsNone(err)
            res = server.evaluate_with_mirapgl(params, mode="vm")
            self.assertFalse(res["approved"])
            self.assertEqual(res["error_code"], "CONTRACT_VIOLATION")

    def test_reject_nan_and_string_injection(self):
        _, err1 = server.validate_payload({
            "subtotal_cents": 1000, "discount_cents": 0, "item_count": 1,
            "parcel_mass_kg": float("nan"), "carrier_limit_kg": 2.0,
        })
        self.assertEqual(err1[0], "NON_FINITE")
        _, err2 = server.validate_payload({
            "subtotal_cents": "1000; drop table orders", "discount_cents": 0, "item_count": 1,
            "parcel_mass_kg": 0.5, "carrier_limit_kg": 2.0,
        })
        self.assertEqual(err2[0], "INVALID_TYPE")

    def test_reject_boolean_as_int(self):
        _, err = server.validate_payload({
            "subtotal_cents": 1000, "discount_cents": 0, "item_count": True,
            "parcel_mass_kg": 0.5, "carrier_limit_kg": 2.0,
        })
        self.assertEqual(err[0], "INVALID_TYPE")

    def test_schema_contracts_refund_net_floor_eta_and_unknown(self):
        base = {
            "subtotal_cents": 1000, "discount_cents": 100, "item_count": 1,
            "parcel_mass_kg": 0.5, "carrier_limit_kg": 2.0,
        }
        contract_cases = [
            {**base, "refund_cents": 1000, "refund_cap_cents": 500},
            {**base, "refund_cents": -1},
            {**base, "refund_cap_cents": 2000},
            {**base, "min_net_total_cents": 1000},
            {**base, "eta_hours": 2.0, "eta_uncertainty_hours": 2.0},
            {**base, "eta_hours": 239.0, "eta_uncertainty_hours": 2.0},
            {**base, "eta_uncertainty_hours": -1.0},
        ]
        for payload in contract_cases:
            with self.subTest(payload=payload):
                params, err = server.validate_payload(payload)
                self.assertIsNone(err)
                res = server.evaluate_with_mirapgl(params, mode="vm")
                self.assertFalse(res["approved"])
                self.assertEqual(res["error_code"], "CONTRACT_VIOLATION")
        _, err = server.validate_payload({**base, "surprise": 1})
        self.assertEqual(err[0], "UNKNOWN_FIELD")

    def test_refund_within_cap_is_approved(self):
        params, err = server.validate_payload({
            "subtotal_cents": 6796,
            "discount_cents": 500,
            "item_count": 4,
            "parcel_mass_kg": 1.3,
            "carrier_limit_kg": 2.0,
            "refund_cents": 500,
            "refund_cap_cents": 1000,
        })
        self.assertIsNone(err)
        res = server.evaluate_with_mirapgl(params, mode="vm")
        self.assertTrue(res["approved"])
        self.assertEqual(res["result"]["refund_cents"], 500)
        self.assertEqual(res["result"]["net_total_cents"], 6296)

    def test_policy_engine_is_authoritative_for_both_engines(self):
        valid = _policy_request()
        expected = server.POLICY.evaluate(valid, engine="interpreter")[0]
        for engine in ("interpreter", "vm"):
            result, elapsed_ms = server.POLICY.evaluate(valid, engine=engine)
            self.assertGreaterEqual(elapsed_ms, 0.0)
            self.assertEqual(result, expected)
            self.assertEqual(result["net_total_cents"], 6296)
            self.assertEqual(result["parcel_mass_kg"], 1.3)
            self.assertEqual(result["eta_min_hr"], 42.0)
            self.assertEqual(result["eta_max_hr"], 54.0)

    def test_policy_engine_blocks_adversarial_requests_directly(self):
        adversarial = [
            _policy_request(item_count=0),
            _policy_request(subtotal_cents=0),
            _policy_request(discount_cents=-1),
            _policy_request(discount_cents=7000),
            _policy_request(min_net_total_cents=6297),
            _policy_request(refund_cents=-1),
            _policy_request(refund_cents=6300),
            _policy_request(refund_cap_cents=7000),
            _policy_request(parcel_mass_kg=2.01),
            _policy_request(carrier_limit_kg=101.0, parcel_mass_kg=1.0),
            _policy_request(eta_hours=2.0, eta_uncertainty_hours=2.0),
            _policy_request(eta_hours=200.0, eta_uncertainty_hours=50.0),
            _policy_request(eta_uncertainty_hours=-1.0),
        ]
        for engine in ("interpreter", "vm"):
            for req in adversarial:
                with self.subTest(engine=engine, req=req):
                    with self.assertRaises(ContractError):
                        server.POLICY.evaluate(req, engine=engine)

    def test_policy_engine_accepts_boundary_mass_and_zero_net(self):
        req = _policy_request(
            subtotal_cents=1000,
            discount_cents=1000,
            refund_cents=0,
            refund_cap_cents=1000,
            min_net_total_cents=0,
            parcel_mass_kg=2.0,
            carrier_limit_kg=2.0,
        )
        for engine in ("interpreter", "vm"):
            result, _ = server.POLICY.evaluate(req, engine=engine)
            self.assertEqual(result["net_total_cents"], 0)


class TestMarketplaceOrderGuardHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ReusableThreadingHTTPServer(("127.0.0.1", 0), server.HANDLER)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)

    def _request(self, method, path, body=None, headers=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
        if body is not None and "Content-Type" not in (headers or {}):
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.loads(exc.read().decode("utf-8"))
            finally:
                exc.close()

    def test_health_endpoint(self):
        status, body = self._request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["policy_sha256"], server.POLICY.sha256)
        self.assertIn("[SAFETY] PASS", body["safety"])

    def test_valid_order_endpoint(self):
        status, body = self._request("POST", "/v1/orders/validate", {
            "subtotal_cents": 6796, "discount_cents": 500, "item_count": 4,
            "parcel_mass_kg": 1.3, "carrier_limit_kg": 2.0,
        })
        self.assertEqual(status, 200)
        self.assertTrue(body["approved"])
        self.assertEqual(body["result"]["net_total_cents"], 6296)
        self.assertEqual(body["policy_sha256"], server.POLICY.sha256)

    def test_structured_errors_over_http(self):
        status, body = self._request("POST", "/v1/orders/validate", b"{not-json")
        self.assertEqual(status, 400)
        self.assertEqual(body["error_code"], "INVALID_JSON")

        status, body = self._request("POST", "/v1/orders/validate", {"item_count": 1})
        self.assertEqual(status, 422)
        self.assertEqual(body["error_code"], "MISSING_FIELD")
        self.assertEqual(body["stage"], "schema_contract")

        status, body = self._request("POST", "/v1/orders/validate", {
            "subtotal_cents": 1000, "discount_cents": 0, "item_count": 1,
            "parcel_mass_kg": 5.0, "carrier_limit_kg": 2.0,
        })
        self.assertEqual(status, 422)
        self.assertEqual(body["error_code"], "CONTRACT_VIOLATION")
        self.assertEqual(body["stage"], "mirapgl_policy")
        self.assertFalse(body["approved"])

        status, body = self._request("POST", "/v1/orders/validate", {
            "subtotal_cents": 1000, "discount_cents": 0, "item_count": 1,
            "parcel_mass_kg": 0.5, "carrier_limit_kg": 2.0, "unknown": 1,
        })
        self.assertEqual(status, 422)
        self.assertEqual(body["error_code"], "UNKNOWN_FIELD")

        status, body = self._request("GET", "/unknown")
        self.assertEqual(status, 404)
        self.assertEqual(body["error_code"], "NOT_FOUND")

    def test_oversized_body_rejected(self):
        status, body = self._request("POST", "/v1/orders/validate", b" " * (64 * 1024 + 1))
        self.assertEqual(status, 413)
        self.assertEqual(body["error_code"], "PAYLOAD_TOO_LARGE")


if __name__ == "__main__":
    unittest.main()
