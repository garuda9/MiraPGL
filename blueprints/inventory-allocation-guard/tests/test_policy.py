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
        "requested_units": 3,
        "on_hand_units": 10,
        "reserved_units": 2,
        "reorder_point_units": 5,
        "unit_price_cents": 5000,
        "unit_cost_cents": 3000,
        "markdown_pct": 20.0,
        "warehouse_lead_time_hr": 48.0,
        "lead_time_uncertainty_hr": 6.0,
    }
    payload.update(overrides)
    return payload


class TestInventoryAllocationGuard(unittest.TestCase):
    def test_policy_integrity_passes(self):
        self.assertEqual(len(server.verify_policy_integrity()), 64)

    def test_valid_allocation_both_engines(self):
        params, err = server.validate_payload(_valid_payload())
        self.assertIsNone(err)
        for mode in ("interpreter", "vm"):
            res = server.evaluate_with_mirapgl(params, mode=mode)
            self.assertTrue(res["approved"])
            self.assertIn("[SAFETY] PASS", res["safety"])
            result = res["result"]
            self.assertEqual(result["allocated_units"], 3)
            self.assertEqual(result["available_units"], 8)
            self.assertEqual(result["remaining_units"], 5)
            self.assertTrue(result["restock_required"])
            self.assertAlmostEqual(result["net_unit_price_cents"], 4000.0)
            self.assertAlmostEqual(result["warehouse_lead_time_min_hr"], 42.0)
            self.assertAlmostEqual(result["warehouse_lead_time_max_hr"], 54.0)

    def test_restock_does_not_trigger_above_threshold(self):
        params, err = server.validate_payload(_valid_payload(reorder_point_units=4))
        self.assertIsNone(err)
        res = server.evaluate_with_mirapgl(params, mode="vm")
        self.assertFalse(res["result"]["restock_required"])

    def test_boundary_values_accepted(self):
        params, err = server.validate_payload(_valid_payload(
            requested_units=8,
            reorder_point_units=0,
            markdown_pct=40.0,
            warehouse_lead_time_hr=160.0,
            lead_time_uncertainty_hr=8.0,
        ))
        self.assertIsNone(err)
        res = server.evaluate_with_mirapgl(params, mode="vm")
        self.assertTrue(res["approved"])
        self.assertEqual(res["result"]["remaining_units"], 0)
        self.assertTrue(res["result"]["restock_required"])
        self.assertAlmostEqual(res["result"]["net_unit_price_cents"], 3000.0)
        self.assertAlmostEqual(res["result"]["warehouse_lead_time_max_hr"], 168.0)

    def test_schema_errors(self):
        _, err = server.validate_payload([])
        self.assertEqual(err[0], "INVALID_SCHEMA")
        payload = _valid_payload()
        del payload["markdown_pct"]
        _, err = server.validate_payload(payload)
        self.assertEqual(err[0], "MISSING_FIELD")
        _, err = server.validate_payload(_valid_payload(requested_units="3"))
        self.assertEqual(err[0], "INVALID_TYPE")
        _, err = server.validate_payload(_valid_payload(requested_units=3.5))
        self.assertEqual(err[0], "INVALID_TYPE")
        _, err = server.validate_payload(_valid_payload(markdown_pct=float("nan")))
        self.assertEqual(err[0], "NON_FINITE")
        _, err = server.validate_payload(_valid_payload(extra=1))
        self.assertEqual(err[0], "UNKNOWN_FIELD")
        _, err = server.validate_payload(_valid_payload(on_hand_units=True))
        self.assertEqual(err[0], "INVALID_TYPE")

    def test_policy_enforces_domain_contracts(self):
        cases = [
            _valid_payload(requested_units=0),
            _valid_payload(on_hand_units=-1),
            _valid_payload(reserved_units=11),
            _valid_payload(reserved_units=-1),
            _valid_payload(requested_units=9),
            _valid_payload(reorder_point_units=-1),
            _valid_payload(unit_price_cents=0),
            _valid_payload(unit_cost_cents=0),
            _valid_payload(markdown_pct=-0.1),
            _valid_payload(markdown_pct=90.1),
            _valid_payload(markdown_pct=40.1),
            _valid_payload(warehouse_lead_time_hr=1.0, lead_time_uncertainty_hr=2.0),
            _valid_payload(warehouse_lead_time_hr=160.0, lead_time_uncertainty_hr=9.0),
            _valid_payload(lead_time_uncertainty_hr=-0.1),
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
            _valid_payload(requested_units=0),
            _valid_payload(on_hand_units=-1),
            _valid_payload(reserved_units=11),
            _valid_payload(reserved_units=-1),
            _valid_payload(requested_units=9),
            _valid_payload(reorder_point_units=-1),
            _valid_payload(unit_price_cents=0),
            _valid_payload(unit_cost_cents=0),
            _valid_payload(markdown_pct=-0.1),
            _valid_payload(markdown_pct=90.1),
            _valid_payload(markdown_pct=40.1),
            _valid_payload(warehouse_lead_time_hr=1.0, lead_time_uncertainty_hr=2.0),
            _valid_payload(warehouse_lead_time_hr=160.0, lead_time_uncertainty_hr=9.0),
        ]
        for engine in ("interpreter", "vm"):
            for payload in adversarial:
                with self.subTest(engine=engine, payload=payload):
                    with self.assertRaises(ContractError):
                        server.POLICY.evaluate(payload, engine=engine)


class TestInventoryAllocationGuardHTTP(unittest.TestCase):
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
        self.assertEqual(body["service"], "inventory-allocation-guard")
        self.assertEqual(body["policy_sha256"], server.POLICY.sha256)

    def test_valid_allocation_http(self):
        status, body = self._request("POST", "/v1/inventory/allocate", _valid_payload())
        self.assertEqual(status, 200)
        self.assertTrue(body["approved"])
        self.assertEqual(body["result"]["remaining_units"], 5)
        self.assertTrue(body["result"]["restock_required"])

    def test_structured_errors_http(self):
        status, body = self._request("POST", "/v1/inventory/allocate", b"[broken")
        self.assertEqual(status, 400)
        self.assertEqual(body["error_code"], "INVALID_JSON")

        status, body = self._request("POST", "/v1/inventory/allocate", {"requested_units": 1})
        self.assertEqual(status, 422)
        self.assertEqual(body["error_code"], "MISSING_FIELD")

        status, body = self._request("POST", "/v1/inventory/allocate", _valid_payload(requested_units=99))
        self.assertEqual(status, 422)
        self.assertEqual(body["error_code"], "CONTRACT_VIOLATION")
        self.assertEqual(body["stage"], "mirapgl_policy")

        status, body = self._request("GET", "/missing")
        self.assertEqual(status, 404)
        self.assertEqual(body["error_code"], "NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
