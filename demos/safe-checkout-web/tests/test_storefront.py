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
from mirapgl.runtime import ContractError


def _item(**overrides):
    item = {"sku": "sensor", "qty": 1}
    item.update(overrides)
    return item


def _valid_payload(**overrides):
    payload = {
        "items": [_item(qty=1), _item(sku="mount", qty=2), _item(sku="cable", qty=1)],
        "limit_kg": 2.0,
    }
    payload.update(overrides)
    return payload


def _legacy_payload(**overrides):
    payload = {"sensor": 1, "mount": 2, "cable": 1, "limit_kg": 2.0}
    payload.update(overrides)
    return payload


class TestSafeCheckoutStorefront(unittest.TestCase):
    def test_policy_integrity_and_safety(self):
        self.assertEqual(len(server.POLICY.sha256), 64)
        self.assertEqual(server.POLICY.verify_integrity_now(), server.POLICY.sha256)
        self.assertIn("[SAFETY] PASS", server.POLICY.safety_text)
        self.assertIn("zero_gc_compatible=True", server.POLICY.safety_text)

    def test_valid_multi_item_checkout(self):
        params, err = server.validate_payload(_valid_payload())
        self.assertIsNone(err)
        res = server.evaluate_checkout(params)
        self.assertTrue(res["ok"])
        self.assertEqual(res["result"]["line_items"], 3)
        self.assertEqual(res["result"]["piece_count"], 4)
        self.assertEqual(res["result"]["subtotal_cents"], 6796)
        self.assertEqual(res["result"]["promo_cents"], 0)
        self.assertEqual(res["result"]["net_total_cents"], 6796)
        self.assertAlmostEqual(res["result"]["parcel_mass_kg"], 1.3, places=6)
        self.assertTrue(res["result"]["within_limit"])
        self.assertFalse(res["result"]["cancellation_eligible"])
        self.assertEqual(res["result"]["refund_cents"], 0)
        self.assertEqual(res["result"]["fraud_score"], 0)
        self.assertEqual(res["result"]["eta_min_hr"], 42.0)
        self.assertEqual(res["result"]["eta_max_hr"], 54.0)
        self.assertIn("net_total_cents=6796", res["run_output"])
        self.assertIn("policy_mj", res)

    def test_legacy_flat_form_maps_into_cart_pipeline(self):
        params, err = server.validate_payload(_legacy_payload())
        self.assertIsNone(err)
        self.assertEqual(params, _legacy_payload())
        res = server.evaluate_checkout(params)
        self.assertTrue(res["ok"])
        self.assertEqual(res["result"]["line_items"], 3)
        self.assertEqual(res["result"]["piece_count"], 4)
        self.assertEqual(res["result"]["subtotal_cents"], 6796)
        self.assertAlmostEqual(res["result"]["parcel_mass_kg"], 1.3, places=6)

    def _evaluate(self, payload):
        params, err = server.validate_payload(payload)
        self.assertIsNone(err)
        return server.evaluate_checkout(params)

    def test_catalog_sku_attributes_may_be_repeated_but_not_changed(self):
        catalog = {"sku": "sensor", "qty": 2, "price_cents": 2999, "mass_g": 450.0, "len_cm": 12.0, "wid_cm": 8.0, "hei_cm": 6.0}
        res = self._evaluate(_valid_payload(items=[catalog]))
        self.assertTrue(res["ok"])
        self.assertEqual(res["result"]["subtotal_cents"], 5998)
        for change in ({"price_cents": 1}, {"price_cents": -1}, {"mass_g": 1.0}, {"mass_g": -5.0}, {"len_cm": 1.0}):
            with self.subTest(change=change):
                res = self._evaluate(_valid_payload(items=[dict(catalog, **change)]))
                self.assertFalse(res["ok"])
                self.assertEqual(res["error_code"], "CONTRACT_VIOLATION")

    def test_legacy_form_keeps_v1_2_0_answers(self):
        res = self._evaluate(_legacy_payload())
        expected = {
            "subtotal_cents": 6796, "item_count": 4,
            "parcel_mass_kg": 1 * 0.45 + 2 * 0.35 + 1 * 0.15,
            "within_limit": True, "eta_min_hr": 42.0, "eta_max_hr": 54.0,
        }
        for key, value in expected.items():
            self.assertEqual(res["result"][key], value, key)
        self.assertIn("items=4", res["run_output"].splitlines())
        for counts, ok in (
            ({"sensor": 0, "mount": 0, "cable": 50, "limit_kg": 7.5}, True),
            ({"sensor": 0, "mount": 2, "cable": 19, "limit_kg": 3.55}, True),
            ({"sensor": 0, "mount": 0, "cable": 51, "limit_kg": 25.0}, False),
            ({"sensor": -5, "mount": 0, "cable": 1, "limit_kg": 2.0}, False),
        ):
            with self.subTest(counts=counts):
                self.assertEqual(self._evaluate(counts)["ok"], ok)

    def test_items_and_legacy_counts_cannot_be_mixed(self):
        res = self._evaluate(_valid_payload(sensor=5, limit_kg=25.0))
        self.assertFalse(res["ok"])
        self.assertIn("not both", res["message"])

    def test_boundary_mass_equal_to_limit(self):
        payload = _legacy_payload(sensor=10, mount=0, cable=0, limit_kg=4.5)
        params, err = server.validate_payload(payload)
        self.assertIsNone(err)
        res = server.evaluate_checkout(params)
        self.assertTrue(res["ok"])
        self.assertTrue(res["result"]["within_limit"])

    def test_overweight_empty_cart_and_boundary_blocked_by_policy(self):
        for payload in (
            _legacy_payload(sensor=10, mount=0, cable=0, limit_kg=4.4),
            _legacy_payload(sensor=0, mount=0, cable=0, limit_kg=2.0),
            _valid_payload(items=[], limit_kg=2.0),
            _valid_payload(promo_percent=60.0),
            _valid_payload(failed_payments_last_hour=6),
            _valid_payload(refunds_last_hour=4),
            _valid_payload(orders_last_hour=31),
            _valid_payload(cancel_request=True, minutes_since_order=61.0),
            _valid_payload(items=[{"sku": "mystery-box", "qty": 1}]),
            _valid_payload(items=[{"sku": "sensor", "qty": 1, "len_cm": 400.0}]),
            _valid_payload(items=[{"sku": "sensor", "qty": 1, "mass_g": 40000.0}]),
            _valid_payload(account_age_days=0, items=[_item(sku="sensor", qty=6)]),
        ):
            params, err = server.validate_payload(payload)
            self.assertIsNone(err)
            res = server.evaluate_checkout(params)
            self.assertFalse(res["ok"])
            self.assertEqual(res["error_code"], "CONTRACT_VIOLATION")
            self.assertIn("[BLOCKED]", res["run_output"])

    def test_promo_discount_caps_and_net_total(self):
        params, err = server.validate_payload(_valid_payload(promo_percent=10.0))
        self.assertIsNone(err)
        res = server.evaluate_checkout(params)
        self.assertTrue(res["ok"])
        self.assertEqual(res["result"]["promo_cents"], 679)
        self.assertEqual(res["result"]["net_total_cents"], 6117)

    def test_cancellation_refund_within_window(self):
        params, err = server.validate_payload(_valid_payload(cancel_request=True, minutes_since_order=30.0))
        self.assertIsNone(err)
        res = server.evaluate_checkout(params)
        self.assertTrue(res["ok"])
        self.assertTrue(res["result"]["cancellation_eligible"])
        self.assertEqual(res["result"]["refund_cents"], 6796)

    def test_schema_only_validation_and_policy_enforces_bounds(self):
        self.assertIsNone(server.validate_payload(_valid_payload())[1])
        self.assertEqual(server.validate_payload("not-an-object")[1][0], "INVALID_SCHEMA")
        self.assertEqual(server.validate_payload({"extra": 1})[1][0], "UNKNOWN_FIELD")
        self.assertEqual(server.validate_payload({"sensor": "1"})[1][0], "INVALID_TYPE")
        self.assertEqual(server.validate_payload({"sensor": True})[1][0], "INVALID_TYPE")
        self.assertEqual(server.validate_payload({"sensor": 1.9})[1][0], "INVALID_TYPE")
        self.assertEqual(server.validate_payload({"limit_kg": float("nan")})[1][0], "NON_FINITE")
        self.assertEqual(server.validate_payload({"cancel_request": 1})[1][0], "INVALID_TYPE")
        self.assertEqual(server.validate_payload({"items": "nope"})[1][0], "INVALID_TYPE")
        self.assertEqual(server.validate_payload({"items": [{"nope": 1}]})[1][0], "UNKNOWN_FIELD")
        self.assertEqual(server.validate_payload({"items": [{"sku": ""}]})[1][0], "INVALID_TYPE")
        self.assertEqual(server.validate_payload({"items": [{"sku": "sensor", "qty": "two"}]})[1][0], "INVALID_TYPE")
        self.assertEqual(server.validate_payload({"items": [{"sku": "sensor", "mass_g": float("inf")}]})[1][0], "NON_FINITE")
        self.assertEqual(
            server.validate_payload({"items": [_item() for _ in range(11)]})[1][0],
            "INVALID_TYPE",
        )
        params, err = server.validate_payload({"items": [{"sku": "sensor", "qty": True}]})
        self.assertEqual(err[0], "INVALID_TYPE")

    def test_both_engines_agree_on_authoritative_result(self):
        params, _ = server.validate_payload(_valid_payload())
        expected, _ = server.POLICY.evaluate(params, engine="interpreter")
        for engine in ("interpreter", "vm"):
            result, _ = server.POLICY.evaluate(params, engine=engine)
            self.assertEqual(result, expected)
            self.assertEqual(result["net_total_cents"], 6796)

    def test_policy_engine_raises_contract_errors_for_adversarial_carts(self):
        adversarial = [
            _valid_payload(items=[]),
            _valid_payload(items=[{"sku": "sensor", "qty": 0}]),
            _valid_payload(items=[{"sku": "sensor", "qty": 11}]),
            _valid_payload(items=[{"sku": "sensor", "qty": 1, "price_cents": 0}]),
            _valid_payload(promo_percent=-1.0),
            _valid_payload(promo_percent=50.5),
            _valid_payload(orders_last_hour=100),
            _valid_payload(refunds_last_hour=10),
            _valid_payload(minutes_since_order=-5.0),
            _valid_payload(limit_kg=30.0),
        ]
        for engine in ("interpreter", "vm"):
            for payload in adversarial:
                params, err = server.validate_payload(payload)
                self.assertIsNone(err)
                with self.subTest(engine=engine, payload=payload):
                    with self.assertRaises(ContractError):
                        server.POLICY.evaluate(params, engine=engine)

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

    def test_metrics_endpoint_exposes_prometheus_text(self):
        self._request("POST", "/api/validate", _valid_payload())
        status, content_type, text = self._request("GET", "/metrics")
        self.assertEqual(status, 200)
        self.assertIn("text/plain", content_type)
        self.assertIn('policy_evaluations_total{service="safe-checkout-web"', text)
        self.assertIn("policy_evaluation_latency_seconds_bucket", text)
        self.assertIn('le="+Inf"', text)

    def test_post_valid_and_blocked_json(self):
        status, content_type, raw = self._request("POST", "/api/validate", _valid_payload())
        self.assertEqual(status, 200)
        self.assertIn("application/json", content_type)
        body = json.loads(raw)
        self.assertTrue(body["ok"])
        self.assertEqual(body["result"]["net_total_cents"], 6796)
        self.assertEqual(body["policy_sha256"], server.POLICY.sha256)

        status, _, raw = self._request("POST", "/api/validate", _valid_payload(promo_percent=60.0))
        self.assertEqual(status, 200)
        body = json.loads(raw)
        self.assertFalse(body["ok"])
        self.assertEqual(body["error_code"], "CONTRACT_VIOLATION")

    def test_post_legacy_flat_form_still_works(self):
        status, _, raw = self._request("POST", "/api/validate", _legacy_payload())
        self.assertEqual(status, 200)
        body = json.loads(raw)
        self.assertTrue(body["ok"])
        self.assertEqual(body["result"]["piece_count"], 4)

    def test_rejected_body_is_not_parsed_as_the_next_request(self):
        import socket

        smuggled = b"GET /metrics HTTP/1.1\r\nHost: x\r\n\r\n"
        for path, size in (("/missing", len(smuggled)), ("/api/validate", server.MAX_BODY_BYTES + 1)):
            body = smuggled + b" " * (size - len(smuggled))
            head = f"POST {path} HTTP/1.1\r\nHost: x\r\nContent-Length: {size}\r\n\r\n".encode()
            with self.subTest(path=path), socket.create_connection(("127.0.0.1", self.port), timeout=10) as conn:
                conn.sendall(head + body)
                reply = b""
                while chunk := conn.recv(65536):
                    reply += chunk
                self.assertEqual(reply.count(b"HTTP/1.1 "), 1)
                self.assertIn(b"Connection: close", reply)

    def test_post_errors(self):
        status, _, raw = self._request("POST", "/api/validate", b"{broken")
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(raw)["error_code"], "INVALID_JSON")

        status, _, raw = self._request("POST", "/api/validate", {"extra": 1})
        self.assertEqual(status, 422)
        self.assertEqual(json.loads(raw)["error_code"], "UNKNOWN_FIELD")

        status, _, raw = self._request("POST", "/api/validate", {"items": [{"sku": 5}]})
        self.assertEqual(status, 422)
        self.assertEqual(json.loads(raw)["error_code"], "INVALID_TYPE")

        status, _, raw = self._request("POST", "/api/validate", b"x" * (server.MAX_BODY_BYTES + 1))
        self.assertEqual(status, 413)
        self.assertEqual(json.loads(raw)["error_code"], "PAYLOAD_TOO_LARGE")

        self.assertEqual(self._request("POST", "/missing", {})[0], 404)


if __name__ == "__main__":
    unittest.main()
