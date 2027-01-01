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

MANIFEST = "ota-firmware-v2.4.1"
MANIFEST_SHA = "a9522dedc8e24059998ff99b28b92879343127b6e2336aed88db3b8e3f3d06ed"


def _valid_payload(**overrides):
    payload = {
        "firmware_manifest": MANIFEST,
        "staged_sha256": MANIFEST_SHA,
        "battery_energy_wh": 60.0,
        "charger_power_w": 10.0,
        "ota_load_w": 7.5,
        "voltage_v": 3.8,
        "voltage_uncertainty_v": 0.2,
        "temperature_c": 30.0,
        "temperature_uncertainty_c": 5.0,
    }
    payload.update(overrides)
    return payload


class TestDeviceOtaGate(unittest.TestCase):
    def test_policy_integrity_passes(self):
        self.assertEqual(len(server.verify_policy_integrity()), 64)

    def test_valid_ota_both_engines(self):
        params, err = server.validate_payload(_valid_payload())
        self.assertIsNone(err)
        for mode in ("interpreter", "vm"):
            res = server.evaluate_with_mirapgl(params, mode=mode)
            self.assertTrue(res["approved"])
            self.assertIn("[SAFETY] PASS", res["safety"])
            result = res["result"]
            self.assertTrue(result["allowed"])
            self.assertEqual(result["staged_sha256"], MANIFEST_SHA)
            self.assertAlmostEqual(result["battery_energy_wh"], 60.0)
            self.assertAlmostEqual(result["charger_power_w"], 10.0)
            self.assertAlmostEqual(result["ota_load_w"], 7.5)
            self.assertAlmostEqual(result["power_margin_w"], 2.5)
            self.assertAlmostEqual(result["voltage_min_v"], 3.6, places=6)
            self.assertAlmostEqual(result["voltage_max_v"], 4.0, places=6)
            self.assertAlmostEqual(result["temperature_min_c"], 25.0)
            self.assertAlmostEqual(result["temperature_max_c"], 35.0)

    def test_uppercase_staged_hash_is_normalized(self):
        params, err = server.validate_payload(_valid_payload(staged_sha256=MANIFEST_SHA.upper()))
        self.assertIsNone(err)
        res = server.evaluate_with_mirapgl(params, mode="vm")
        self.assertTrue(res["approved"])
        self.assertEqual(res["result"]["staged_sha256"], MANIFEST_SHA)

    def test_boundary_envelope_and_battery_accepted(self):
        params, err = server.validate_payload(_valid_payload(
            battery_energy_wh=20.0,
            charger_power_w=15.0,
            ota_load_w=15.0,
            voltage_v=3.2,
            voltage_uncertainty_v=0.2,
            temperature_c=-5.0,
            temperature_uncertainty_c=5.0,
        ))
        self.assertIsNone(err)
        res = server.evaluate_with_mirapgl(params, mode="vm")
        self.assertTrue(res["approved"])
        self.assertAlmostEqual(res["result"]["power_margin_w"], 0.0)
        self.assertAlmostEqual(res["result"]["voltage_min_v"], 3.0, places=6)
        self.assertAlmostEqual(res["result"]["temperature_min_c"], -10.0)

    def test_schema_errors(self):
        _, err = server.validate_payload("not-an-object")
        self.assertEqual(err[0], "INVALID_SCHEMA")
        payload = _valid_payload()
        del payload["ota_load_w"]
        _, err = server.validate_payload(payload)
        self.assertEqual(err[0], "MISSING_FIELD")
        _, err = server.validate_payload(_valid_payload(firmware_manifest=123))
        self.assertEqual(err[0], "INVALID_TYPE")
        _, err = server.validate_payload(_valid_payload(staged_sha256=123))
        self.assertEqual(err[0], "INVALID_TYPE")
        _, err = server.validate_payload(_valid_payload(battery_energy_wh="60"))
        self.assertEqual(err[0], "INVALID_TYPE")
        _, err = server.validate_payload(_valid_payload(charger_power_w=True))
        self.assertEqual(err[0], "INVALID_TYPE")
        _, err = server.validate_payload(_valid_payload(temperature_c=float("nan")))
        self.assertEqual(err[0], "NON_FINITE")
        _, err = server.validate_payload(_valid_payload(voltage_uncertainty_v=float("inf")))
        self.assertEqual(err[0], "NON_FINITE")
        _, err = server.validate_payload(_valid_payload(extra=1))
        self.assertEqual(err[0], "UNKNOWN_FIELD")

    def test_policy_enforces_domain_contracts(self):
        cases = [
            _valid_payload(firmware_manifest=""),
            _valid_payload(firmware_manifest="x" * 513),
            _valid_payload(staged_sha256="abc123"),
            _valid_payload(staged_sha256="z" * 64),
            _valid_payload(battery_energy_wh=19.99),
            _valid_payload(charger_power_w=0.0),
            _valid_payload(charger_power_w=15.1),
            _valid_payload(ota_load_w=0.0),
            _valid_payload(ota_load_w=10.1),
            _valid_payload(voltage_uncertainty_v=-0.1),
            _valid_payload(voltage_v=3.1, voltage_uncertainty_v=0.2),
            _valid_payload(voltage_v=4.2, voltage_uncertainty_v=0.2),
            _valid_payload(temperature_uncertainty_c=-0.1),
            _valid_payload(temperature_c=-6.0, temperature_uncertainty_c=5.0),
            _valid_payload(temperature_c=41.0, temperature_uncertainty_c=5.0),
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                params, err = server.validate_payload(payload)
                self.assertIsNone(err)
                res = server.evaluate_with_mirapgl(params, mode="vm")
                self.assertFalse(res["approved"])
                self.assertEqual(res["error_code"], "CONTRACT_VIOLATION")

    def test_mismatched_manifest_hash_is_rejected_by_policy_engine(self):
        params, err = server.validate_payload(_valid_payload(firmware_manifest="ota-firmware-tampered"))
        self.assertIsNone(err)
        for engine in ("interpreter", "vm"):
            res = server.evaluate_with_mirapgl(params, mode=engine)
            self.assertFalse(res["approved"])
            self.assertEqual(res["error_code"], "CONTRACT_VIOLATION")

    def test_policy_engine_blocks_adversarial_bypassing_schema(self):
        adversarial = [
            _valid_payload(firmware_manifest=""),
            _valid_payload(firmware_manifest="x" * 513),
            _valid_payload(firmware_manifest="ota-firmware-tampered"),
            _valid_payload(staged_sha256="0" * 64),
            _valid_payload(battery_energy_wh=19.9),
            _valid_payload(charger_power_w=0.0),
            _valid_payload(charger_power_w=15.1),
            _valid_payload(ota_load_w=0.0),
            _valid_payload(ota_load_w=10.1),
            _valid_payload(voltage_v=3.1, voltage_uncertainty_v=0.2),
            _valid_payload(voltage_v=4.2, voltage_uncertainty_v=0.2),
            _valid_payload(temperature_c=-6.0, temperature_uncertainty_c=5.0),
            _valid_payload(temperature_c=41.0, temperature_uncertainty_c=5.0),
        ]
        for engine in ("interpreter", "vm"):
            for payload in adversarial:
                with self.subTest(engine=engine, payload=payload):
                    with self.assertRaises(ContractError):
                        server.POLICY.evaluate(payload, engine=engine)

    def test_thermal_interval_is_not_affected_by_degc_offset(self):
        params, err = server.validate_payload(_valid_payload(temperature_c=41.0, temperature_uncertainty_c=5.0))
        self.assertIsNone(err)
        res = server.evaluate_with_mirapgl(params, mode="vm")
        self.assertFalse(res["approved"])
        self.assertEqual(res["error_code"], "CONTRACT_VIOLATION")
        for engine in ("interpreter", "vm"):
            with self.assertRaises(ContractError):
                server.POLICY.evaluate(_valid_payload(temperature_c=41.0, temperature_uncertainty_c=5.0), engine=engine)
            with self.assertRaises(ContractError):
                server.POLICY.evaluate(_valid_payload(temperature_c=-6.0, temperature_uncertainty_c=5.0), engine=engine)
            result, _ = server.POLICY.evaluate(_valid_payload(temperature_c=40.0, temperature_uncertainty_c=5.0), engine=engine)
            self.assertAlmostEqual(result["temperature_max_c"], 45.0)
            result, _ = server.POLICY.evaluate(_valid_payload(temperature_c=-5.0, temperature_uncertainty_c=5.0), engine=engine)
            self.assertAlmostEqual(result["temperature_min_c"], -10.0)


class TestDeviceOtaGateHTTP(unittest.TestCase):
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
        self.assertEqual(body["service"], "device-ota-gate")
        self.assertEqual(body["policy_sha256"], server.POLICY.sha256)

    def test_valid_ota_http(self):
        status, body = self._request("POST", "/v1/devices/ota/evaluate", _valid_payload())
        self.assertEqual(status, 200)
        self.assertTrue(body["approved"])
        self.assertTrue(body["result"]["allowed"])
        self.assertAlmostEqual(body["result"]["power_margin_w"], 2.5)

    def test_structured_errors_http(self):
        status, body = self._request("POST", "/v1/devices/ota/evaluate", b"{broken")
        self.assertEqual(status, 400)
        self.assertEqual(body["error_code"], "INVALID_JSON")

        status, body = self._request("POST", "/v1/devices/ota/evaluate", {"firmware_manifest": MANIFEST})
        self.assertEqual(status, 422)
        self.assertEqual(body["error_code"], "MISSING_FIELD")

        status, body = self._request("POST", "/v1/devices/ota/evaluate", _valid_payload(battery_energy_wh=5.0))
        self.assertEqual(status, 422)
        self.assertEqual(body["error_code"], "CONTRACT_VIOLATION")
        self.assertEqual(body["stage"], "mirapgl_policy")

        status, body = self._request("POST", "/v1/devices/ota/evaluate", _valid_payload(firmware_manifest="tampered"))
        self.assertEqual(status, 422)
        self.assertEqual(body["error_code"], "CONTRACT_VIOLATION")
        self.assertEqual(body["stage"], "mirapgl_policy")

        status, body = self._request("GET", "/missing")
        self.assertEqual(status, 404)
        self.assertEqual(body["error_code"], "NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
