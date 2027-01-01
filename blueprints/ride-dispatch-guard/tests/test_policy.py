import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import server

from _shared.http_service import ReusableThreadingHTTPServer
from mirapgl.runtime import ContractError


def _valid_payload(**overrides):
    payload = {
        "pickup_eta_min": 5.0,
        "pickup_eta_uncertainty_min": 1.5,
        "surge_multiplier": 1.4,
        "driver_battery_pct": 80.0,
        "fare_cents": 12000,
        "cancellation_fee_cents": 500,
        "pickup_distance_km": 3.2,
    }
    payload.update(overrides)
    return payload


class TestRideDispatchGuard(unittest.TestCase):
    def test_policy_integrity_passes(self):
        self.assertEqual(len(server.verify_policy_integrity()), 64)

    def test_valid_dispatch_approved_both_engines(self):
        params, err = server.validate_payload(_valid_payload())
        self.assertIsNone(err)
        for mode in ("interpreter", "vm"):
            res = server.evaluate_with_mirapgl(params, mode=mode)
            self.assertTrue(res["approved"])
            self.assertIn("[SAFETY] PASS", res["safety"])
            result = res["result"]
            self.assertAlmostEqual(result["eta_min_min"], 3.5)
            self.assertAlmostEqual(result["eta_max_min"], 6.5)
            self.assertAlmostEqual(result["surge_multiplier"], 1.4)
            self.assertAlmostEqual(result["driver_battery_pct"], 80.0)
            self.assertAlmostEqual(result["effective_fare_cents"], 16800.0)
            self.assertEqual(result["cancellation_fee_cents"], 500)
            self.assertEqual(result["cancel_fee_cap_cents"], 12000)
            self.assertAlmostEqual(result["dispatch_score"], 42.8)

    def test_boundary_values_accepted(self):
        params, err = server.validate_payload(_valid_payload(
            pickup_eta_min=28.0,
            pickup_eta_uncertainty_min=2.0,
            surge_multiplier=2.0,
            driver_battery_pct=20.0,
            fare_cents=1000,
            cancellation_fee_cents=1000,
            pickup_distance_km=30.0,
        ))
        self.assertIsNone(err)
        res = server.evaluate_with_mirapgl(params, mode="vm")
        self.assertTrue(res["approved"])
        self.assertAlmostEqual(res["result"]["eta_max_min"], 30.0)
        self.assertAlmostEqual(res["result"]["dispatch_score"], 151.0)

    def test_schema_errors(self):
        _, err = server.validate_payload("not-an-object")
        self.assertEqual(err[0], "INVALID_SCHEMA")
        payload = _valid_payload()
        del payload["surge_multiplier"]
        _, err = server.validate_payload(payload)
        self.assertEqual(err[0], "MISSING_FIELD")
        _, err = server.validate_payload(_valid_payload(surge_multiplier="2.0"))
        self.assertEqual(err[0], "INVALID_TYPE")
        _, err = server.validate_payload(_valid_payload(fare_cents=100.5))
        self.assertEqual(err[0], "INVALID_TYPE")
        _, err = server.validate_payload(_valid_payload(driver_battery_pct=float("nan")))
        self.assertEqual(err[0], "NON_FINITE")
        _, err = server.validate_payload(_valid_payload(bonus=1))
        self.assertEqual(err[0], "UNKNOWN_FIELD")
        _, err = server.validate_payload(_valid_payload(surge_multiplier=True))
        self.assertEqual(err[0], "INVALID_TYPE")

    def test_policy_enforces_domain_contracts(self):
        cases = [
            _valid_payload(surge_multiplier=2.01),
            _valid_payload(surge_multiplier=0.99),
            _valid_payload(driver_battery_pct=19.99),
            _valid_payload(driver_battery_pct=100.1),
            _valid_payload(pickup_eta_min=29.0, pickup_eta_uncertainty_min=2.0),
            _valid_payload(pickup_eta_min=1.0, pickup_eta_uncertainty_min=2.0),
            _valid_payload(pickup_eta_uncertainty_min=-0.1),
            _valid_payload(fare_cents=0),
            _valid_payload(cancellation_fee_cents=-1),
            _valid_payload(cancellation_fee_cents=12001),
            _valid_payload(pickup_distance_km=-0.1),
            _valid_payload(pickup_distance_km=30.1),
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                params, err = server.validate_payload(payload)
                self.assertIsNone(err)
                res = server.evaluate_with_mirapgl(params, mode="vm")
                self.assertFalse(res["approved"])
                self.assertEqual(res["error_code"], "CONTRACT_VIOLATION")

    def test_policy_engine_blocks_adversarial_bypassing_schema(self):
        adversarial = [
            _valid_payload(surge_multiplier=2.01),
            _valid_payload(surge_multiplier=0.99),
            _valid_payload(driver_battery_pct=19.9),
            _valid_payload(driver_battery_pct=100.1),
            _valid_payload(pickup_eta_min=1.0, pickup_eta_uncertainty_min=2.0),
            _valid_payload(pickup_eta_min=29.0, pickup_eta_uncertainty_min=2.0),
            _valid_payload(fare_cents=0),
            _valid_payload(cancellation_fee_cents=-1),
            _valid_payload(cancellation_fee_cents=12001),
            _valid_payload(pickup_distance_km=-0.1),
            _valid_payload(pickup_distance_km=30.1),
        ]
        for engine in ("interpreter", "vm"):
            for payload in adversarial:
                with self.subTest(engine=engine, payload=payload):
                    with self.assertRaises(ContractError):
                        server.POLICY.evaluate(payload, engine=engine)


class TestRideDispatchGuardHTTP(unittest.TestCase):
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
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, json.loads(exc.read().decode("utf-8"))
            finally:
                exc.close()

    def test_health(self):
        status, body = self._request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["service"], "ride-dispatch-guard")
        self.assertEqual(body["policy_sha256"], server.POLICY.sha256)

    def test_valid_dispatch_http(self):
        status, body = self._request("POST", "/v1/rides/dispatch", _valid_payload())
        self.assertEqual(status, 200)
        self.assertTrue(body["approved"])
        self.assertAlmostEqual(body["result"]["dispatch_score"], 42.8)

    def test_structured_errors_http(self):
        status, body = self._request("POST", "/v1/rides/dispatch", b"{bad")
        self.assertEqual(status, 400)
        self.assertEqual(body["error_code"], "INVALID_JSON")

        status, body = self._request("POST", "/v1/rides/dispatch", {"pickup_eta_min": 5.0})
        self.assertEqual(status, 422)
        self.assertEqual(body["error_code"], "MISSING_FIELD")

        status, body = self._request("POST", "/v1/rides/dispatch", _valid_payload(surge_multiplier=3.0))
        self.assertEqual(status, 422)
        self.assertEqual(body["error_code"], "CONTRACT_VIOLATION")
        self.assertEqual(body["stage"], "mirapgl_policy")

        status, body = self._request("GET", "/nope")
        self.assertEqual(status, 404)
        self.assertEqual(body["error_code"], "NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
