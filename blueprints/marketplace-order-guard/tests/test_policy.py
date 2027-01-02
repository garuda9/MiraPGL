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

SKU_A = {"sku": "sku-A", "qty": 2, "price_cents": 2999, "mass_g": 450.0, "len_cm": 12.0, "wid_cm": 8.0, "hei_cm": 6.0}
SKU_B = {"sku": "sku-B", "qty": 2, "price_cents": 399, "mass_g": 200.0, "len_cm": 20.0, "wid_cm": 12.0, "hei_cm": 4.0}


def _policy_request(**overrides):
    req = {
        "items": [dict(SKU_A), dict(SKU_B)],
        "carrier_limit_kg": 2.0,
    }
    req.update(overrides)
    return req


def _decode_body(resp):
    """Parse JSON bodies; return raw text for Prometheus text exposition."""
    text = resp.read().decode("utf-8")
    content_type = resp.headers.get("Content-Type", "")
    if "application/json" in content_type:
        return json.loads(text)
    return text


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
        params, err = server.validate_payload(_policy_request())
        self.assertIsNone(err)
        res = server.evaluate_with_mirapgl(params, mode="vm")
        self.assertTrue(res["approved"])
        self.assertIn("[SAFETY] PASS", res["safety"])
        self.assertIn("net_cents=6796", res["output"])
        self.assertEqual(res["result"]["item_count"], 4)
        self.assertEqual(res["result"]["subtotal_cents"], 6796)
        self.assertEqual(res["result"]["net_total_cents"], 6796)
        self.assertAlmostEqual(res["result"]["parcel_mass_kg"], 1.3, places=6)
        self.assertEqual(res["result"]["eta_min_hr"], 42.0)
        self.assertEqual(res["result"]["eta_max_hr"], 54.0)

    def test_policy_rejects_empty_invoice_and_overweight(self):
        for payload in (
            _policy_request(items=[]),
            _policy_request(carrier_limit_kg=1.0),
            _policy_request(items=[dict(SKU_A, qty=6)], carrier_limit_kg=2.0),
        ):
            params, err = server.validate_payload(payload)
            self.assertIsNone(err)
            res = server.evaluate_with_mirapgl(params, mode="vm")
            self.assertFalse(res["approved"])
            self.assertEqual(res["error_code"], "CONTRACT_VIOLATION")

    def test_reject_nan_and_string_injection(self):
        _, err1 = server.validate_payload(_policy_request(items=[dict(SKU_A, mass_g=float("nan"))]))
        self.assertEqual(err1[0], "NON_FINITE")
        _, err2 = server.validate_payload(_policy_request(items=[dict(SKU_A, sku="1; drop table orders")]))
        self.assertIsNone(err2)
        _, err3 = server.validate_payload(_policy_request(items=[dict(SKU_A, sku=123)]))
        self.assertEqual(err3[0], "INVALID_TYPE")

    def test_reject_boolean_as_int(self):
        _, err = server.validate_payload(_policy_request(items=[dict(SKU_A, qty=True)]))
        self.assertEqual(err[0], "INVALID_TYPE")

    def test_schema_contracts_promo_velocity_eta_cancellation_and_unknown(self):
        contract_cases = [
            _policy_request(promo_percent=60.0),
            _policy_request(promo_percent=-1.0),
            _policy_request(min_net_total_cents=7000),
            _policy_request(orders_last_hour=31),
            _policy_request(failed_payments_last_hour=6),
            _policy_request(refunds_last_hour=4),
            _policy_request(cancel_request=True, minutes_since_order=61.0),
            _policy_request(minutes_since_order=-1.0),
            _policy_request(account_age_days=0, items=[dict(SKU_A, qty=6)]),
            _policy_request(eta_hours=2.0, eta_uncertainty_hours=2.0),
            _policy_request(eta_hours=239.0, eta_uncertainty_hours=2.0),
            _policy_request(eta_uncertainty_hours=-1.0),
            _policy_request(items=[dict(SKU_A, len_cm=400.0)]),
            _policy_request(items=[dict(SKU_A, price_cents=0)]),
            _policy_request(items=[dict(SKU_A, qty=0)]),
        ]
        for payload in contract_cases:
            with self.subTest(payload=payload):
                params, err = server.validate_payload(payload)
                self.assertIsNone(err)
                res = server.evaluate_with_mirapgl(params, mode="vm")
                self.assertFalse(res["approved"])
                self.assertEqual(res["error_code"], "CONTRACT_VIOLATION")
        _, err = server.validate_payload({**_policy_request(), "surprise": 1})
        self.assertEqual(err[0], "UNKNOWN_FIELD")
        _, err = server.validate_payload(_policy_request(items=[{"sku": "x", "qty": 1}]))
        self.assertEqual(err[0], "MISSING_FIELD")
        _, err = server.validate_payload({"carrier_limit_kg": 2.0})
        self.assertEqual(err[0], "MISSING_FIELD")

    def test_promo_caps_and_net_total(self):
        params, err = server.validate_payload(_policy_request(promo_percent=10.0))
        self.assertIsNone(err)
        res = server.evaluate_with_mirapgl(params, mode="vm")
        self.assertTrue(res["approved"])
        self.assertEqual(res["result"]["discount_cents"], 679)
        self.assertEqual(res["result"]["net_total_cents"], 6117)

    def test_cancellation_refund_within_window(self):
        params, err = server.validate_payload(_policy_request(cancel_request=True, minutes_since_order=45.0))
        self.assertIsNone(err)
        res = server.evaluate_with_mirapgl(params, mode="vm")
        self.assertTrue(res["approved"])
        self.assertTrue(res["result"]["cancellation_eligible"])
        self.assertEqual(res["result"]["refund_cents"], 6796)

    def test_policy_engine_is_authoritative_for_both_engines(self):
        valid = _policy_request()
        expected = server.POLICY.evaluate(valid, engine="interpreter")[0]
        for engine in ("interpreter", "vm"):
            result, elapsed_ms = server.POLICY.evaluate(valid, engine=engine)
            self.assertGreaterEqual(elapsed_ms, 0.0)
            self.assertEqual(result, expected)
            self.assertEqual(result["net_total_cents"], 6796)
            self.assertAlmostEqual(result["parcel_mass_kg"], 1.3, places=6)
            self.assertEqual(result["eta_min_hr"], 42.0)
            self.assertEqual(result["eta_max_hr"], 54.0)

    def test_policy_engine_blocks_adversarial_requests_directly(self):
        adversarial = [
            _policy_request(items=[]),
            _policy_request(items=[dict(SKU_A, qty=0)]),
            _policy_request(items=[dict(SKU_A, qty=11)]),
            _policy_request(items=[dict(SKU_A, price_cents=-5)]),
            _policy_request(items=[dict(SKU_A, mass_g=0.5)]),
            _policy_request(promo_percent=51.0),
            _policy_request(min_net_total_cents=6797),
            _policy_request(orders_last_hour=100),
            _policy_request(refunds_last_hour=10),
            _policy_request(minutes_since_order=-5.0),
            _policy_request(carrier_limit_kg=101.0),
            _policy_request(eta_hours=200.0, eta_uncertainty_hours=50.0),
            _policy_request(eta_uncertainty_hours=-1.0),
        ]
        for engine in ("interpreter", "vm"):
            for req in adversarial:
                with self.subTest(engine=engine, req=req):
                    with self.assertRaises(ContractError):
                        server.POLICY.evaluate(req, engine=engine)

    def test_policy_engine_accepts_boundary_mass_and_promo_cap(self):
        req = _policy_request(
            items=[{"sku": "sku-A", "qty": 4, "price_cents": 1000, "mass_g": 500.0, "len_cm": 10.0, "wid_cm": 10.0, "hei_cm": 10.0}],
            carrier_limit_kg=2.0,
            promo_percent=50.0,
        )
        for engine in ("interpreter", "vm"):
            result, _ = server.POLICY.evaluate(req, engine=engine)
            self.assertEqual(result["net_total_cents"], 2000)
            self.assertTrue(result["within_limit"])


def _summary_request(**overrides):
    """The v1.2.0 request form: precomputed totals, no itemized invoice."""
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


class TestSummaryFormCompatibility(unittest.TestCase):
    """Requests written for v1.2.0 must keep their v1.2.0 answer."""

    def _evaluate(self, payload):
        params, err = server.validate_payload(payload)
        self.assertIsNone(err)
        return server.evaluate_request(params)

    def test_response_is_unchanged(self):
        status, body = self._evaluate(_summary_request())
        self.assertEqual(status, 200)
        self.assertEqual(
            body["result"],
            {
                "subtotal_cents": 6796,
                "discount_cents": 500,
                "net_total_cents": 6296,
                "item_count": 4,
                "refund_cents": 0,
                "parcel_mass_kg": 1.3,
                "eta_min_hr": 42.0,
                "eta_max_hr": 54.0,
            },
        )
        self.assertEqual(
            body["output"],
            "net_cents=6296\nparcel_mass=1.3 kg\neta_min=42 hr\neta_max=54 hr\napproved=true",
        )

    def test_defaults_are_unchanged(self):
        status, body = self._evaluate(
            {"subtotal_cents": 1000, "discount_cents": 0, "item_count": 1, "parcel_mass_kg": 2.0, "carrier_limit_kg": 2.0}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["result"]["eta_min_hr"], 42.0)

    def test_contracts_are_unchanged(self):
        for change in (
            {"item_count": 0},
            {"subtotal_cents": 0},
            {"discount_cents": 6797},
            {"refund_cents": 6297},
            {"refund_cap_cents": 6797},
            {"min_net_total_cents": 6297},
            {"parcel_mass_kg": 2.1},
            {"carrier_limit_kg": 100.5},
            {"eta_hours": 239.0},
        ):
            with self.subTest(change=change):
                status, body = self._evaluate(_summary_request(**change))
                self.assertEqual(status, 422)
                self.assertEqual(body["error_code"], "CONTRACT_VIOLATION")

    def test_schema_errors_and_mixed_forms(self):
        self.assertEqual(server.validate_payload(_summary_request(item_count=True))[1][0], "INVALID_TYPE")
        self.assertEqual(server.validate_payload(_summary_request(parcel_mass_kg=float("nan")))[1][0], "NON_FINITE")
        self.assertEqual(server.validate_payload(_summary_request(promo_percent=5.0))[1][0], "UNKNOWN_FIELD")
        self.assertEqual(server.validate_payload(_policy_request(subtotal_cents=1))[1][0], "UNKNOWN_FIELD")
        missing = _summary_request()
        del missing["carrier_limit_kg"]
        self.assertEqual(server.validate_payload(missing)[1][0], "MISSING_FIELD")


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
                return resp.status, _decode_body(resp)
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, _decode_body(exc)
            finally:
                exc.close()

    def test_health_endpoint(self):
        status, body = self._request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["policy_sha256"], server.POLICY.sha256)
        self.assertIn("[SAFETY] PASS", body["safety"])

    def test_metrics_endpoint_exposes_prometheus_text(self):
        # Generate traffic so counters/histograms are populated.
        self._request("POST", "/v1/orders/validate", _policy_request())
        self._request("POST", "/v1/orders/validate", _policy_request(carrier_limit_kg=1.0))
        status, body = self._request("GET", "/metrics")
        self.assertEqual(status, 200)
        self.assertIn('http_requests_total{service="marketplace-order-guard"', body)
        self.assertIn("policy_evaluation_latency_seconds_bucket", body)
        self.assertIn('le="+Inf"', body)
        self.assertIn("# TYPE", body)
        self.assertIn("policy_evaluations_total", body)

    def test_unknown_paths_do_not_become_metric_labels(self):
        for suffix in ("a", "b", 'x"}%0Aevil_metric'):
            self._request("GET", f"/scan-{suffix}")
        _, body = self._request("GET", "/metrics")
        self.assertNotIn("scan-", body)
        self.assertIn('path="other",status="404"', body)

    def test_audit_log_lines_carry_no_payload_content(self):
        import io
        from _shared.observability import emit_audit_line
        stream = io.StringIO()
        line = emit_audit_line(
            "policy_evaluation",
            {
                "service": server.SERVICE_NAME,
                "stage": "mirapgl_policy",
                "status": 200,
                "approved": True,
                "elapsed_ms": 1.5,
                # Attempted payload leak must be dropped by the allowlist:
                "sku": "sku-A",
                "email": "attacker@example.com",
            },
            stream=stream,
        )
        text = stream.getvalue()
        self.assertIn("policy_evaluation", text)
        self.assertIn(server.SERVICE_NAME, line)
        self.assertNotIn("sku-A", text)
        self.assertNotIn("attacker@example.com", text)
        self.assertNotIn("email", text)

    def test_summary_form_endpoint(self):
        status, body = self._request("POST", "/v1/orders/validate", _summary_request())
        self.assertEqual(status, 200)
        self.assertEqual(body["result"]["net_total_cents"], 6296)

    def test_valid_order_endpoint(self):
        status, body = self._request("POST", "/v1/orders/validate", _policy_request())
        self.assertEqual(status, 200)
        self.assertTrue(body["approved"])
        self.assertEqual(body["result"]["net_total_cents"], 6796)
        self.assertEqual(body["policy_sha256"], server.POLICY.sha256)

    def test_structured_errors_over_http(self):
        status, body = self._request("POST", "/v1/orders/validate", b"{not-json")
        self.assertEqual(status, 400)
        self.assertEqual(body["error_code"], "INVALID_JSON")

        status, body = self._request("POST", "/v1/orders/validate", {"items": []})
        self.assertEqual(status, 422)
        self.assertEqual(body["error_code"], "MISSING_FIELD")
        self.assertEqual(body["stage"], "schema_contract")

        status, body = self._request("POST", "/v1/orders/validate", _policy_request(carrier_limit_kg=1.0))
        self.assertEqual(status, 422)
        self.assertEqual(body["error_code"], "CONTRACT_VIOLATION")
        self.assertEqual(body["stage"], "mirapgl_policy")
        self.assertFalse(body["approved"])

        status, body = self._request("POST", "/v1/orders/validate", {**_policy_request(), "unknown": 1})
        self.assertEqual(status, 422)
        self.assertEqual(body["error_code"], "UNKNOWN_FIELD")

        status, body = self._request("POST", "/v1/orders/validate", _policy_request(items=[{"sku": "x", "qty": 1}]))
        self.assertEqual(status, 422)
        self.assertEqual(body["error_code"], "MISSING_FIELD")

        status, body = self._request("GET", "/unknown")
        self.assertEqual(status, 404)
        self.assertEqual(body["error_code"], "NOT_FOUND")

    def test_rejected_body_is_not_parsed_as_the_next_request(self):
        import socket

        smuggled = b"GET /metrics HTTP/1.1\r\nHost: x\r\n\r\n"
        for path, size in (("/missing", len(smuggled)), ("/v1/orders/validate", 64 * 1024 + 1)):
            body = smuggled + b" " * (size - len(smuggled))
            head = f"POST {path} HTTP/1.1\r\nHost: x\r\nContent-Length: {size}\r\n\r\n".encode()
            with self.subTest(path=path), socket.create_connection(("127.0.0.1", self.port), timeout=10) as conn:
                conn.sendall(head + body)
                reply = b""
                while chunk := conn.recv(65536):
                    reply += chunk
                self.assertEqual(reply.count(b"HTTP/1.1 "), 1)
                self.assertIn(b"Connection: close", reply)

    def test_oversized_body_rejected(self):
        status, body = self._request("POST", "/v1/orders/validate", b" " * (64 * 1024 + 1))
        self.assertEqual(status, 413)
        self.assertEqual(body["error_code"], "PAYLOAD_TOO_LARGE")


if __name__ == "__main__":
    unittest.main()
