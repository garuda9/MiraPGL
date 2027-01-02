"""
Stage 2 Tests (V19 scope)
Covers:
  1. Typed Result values (`ok`/`err`) with is_ok/is_err/value/error/unwrap_or
     on both engines; BudgetError remains a non-catchable exception.
  2. Local .mj library packages pinned into mirapgl.lock.json with per-file
     SHA-256 digests, plus verify_lockfile tamper detection.
  3. Observability primitives: histogram percentiles contract, Prometheus
     exposition, and I23 allowlisted audit lines.
"""

import io
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

sys.path.insert(0, os.path.join(ROOT_DIR, "blueprints"))

from mirapgl import BudgetError, Interpreter, MiraPGLVM
from mirapgl.pkg import add_local_package, verify_lockfile
from mirapgl.runtime import ResultValue
from blueprints._shared.observability import Histogram, MetricsRegistry, emit_audit_line


def _run_both(source: str):
    i_out, v_out = [], []
    Interpreter(output_fn=i_out.append).run_source(source)
    MiraPGLVM(output_fn=v_out.append).run_source(source)
    return i_out, v_out


HDR = "[MISSION] t"


class TestResultValues(unittest.TestCase):
    def test_ok_and_err_construction(self):
        self.assertTrue(ResultValue(True, payload=5).is_ok)
        self.assertFalse(ResultValue(True, payload=5).is_err)
        self.assertTrue(ResultValue(False, error="declined").is_err)
        self.assertEqual(ResultValue(False, error="declined").error, "declined")
        self.assertEqual(ResultValue(True, payload=5).unwrap_or(0), 5)
        self.assertEqual(ResultValue(False, error="declined").unwrap_or(0), 0)

    def test_result_builtins_both_engines(self):
        src = (
            "mission \"t\":\n"
            "    budget steps=200, energy=0.01 J:\n"
            "        let r = err(\"card_declined\")\n"
            "        print(r.is_err)\n"
            "        print(r.error)\n"
            "        let good = ok(42)\n"
            "        print(good.is_ok)\n"
            "        print(good.value)\n"
            "        print(good.unwrap_or(-1))\n"
            "        print(r.unwrap_or(-1))\n"
            "        print(good == ok(42))\n"
            "        print(json_encode(r))\n"
        )
        i_out, v_out = _run_both(src)
        expected = [
            HDR,
            "true",
            "card_declined",
            "true",
            "42",
            "42",
            "-1",
            "true",
            '{"ok": false, "error": "card_declined"}',
        ]
        self.assertEqual(i_out, expected)
        self.assertEqual(v_out, expected)

    def test_result_in_policy_style_flow(self):
        src = (
            "fn charge(cents):\n"
            "    budget steps=200, energy=0.01 J:\n"
            "        require cents >= 0\n"
            "        if cents > 100000:\n"
            "            return err(\"amount_exceeds_ceiling\")\n"
            "        return ok(cents)\n"
            "mission \"t\":\n"
            "    let declined = charge(500000)\n"
            "    let approved = charge(2500)\n"
            "    print(declined.is_err)\n"
            "    print(approved.is_ok)\n"
            "    print(approved.value)\n"
            "    print(declined.unwrap_or(0))\n"
        )
        i_out, v_out = _run_both(src)
        self.assertEqual(i_out, [HDR, "true", "true", "2500", "0"])
        self.assertEqual(v_out, i_out)

    def test_budget_error_stays_non_catchable(self):
        src = (
            "mission \"t\":\n"
            "    try:\n"
            "        budget steps=1, energy=0.0000001 J:\n"
            "            let total = 0\n"
            "            for i in range(10000):\n"
            "                total = total + i\n"
            "    catch err:\n"
            "        print(\"caught\")\n"
        )
        with self.assertRaises(BudgetError):
            Interpreter(output_fn=lambda _line: None).run_source(src)


class TestLocalPackageLockfile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mirapgl_pkg_")
        self.project = os.path.join(self.tmp, "app")
        self.lib = os.path.join(self.tmp, "libs", "checkout-math")
        os.makedirs(self.project)
        os.makedirs(self.lib)
        with open(os.path.join(self.lib, "totals.mj"), "w", encoding="utf-8", newline="\n") as f:
            f.write('fn total(cents, promo_percent):\n    return cents - math_floor(cents * promo_percent / 100.0)\n')
        with open(os.path.join(self.lib, "mass.mj"), "w", encoding="utf-8", newline="\n") as f:
            f.write('fn parcel_mass(unit_g, qty):\n    return quantity(unit_g, "g") * qty\n')
        with open(os.path.join(self.lib, "mirapgl.toml"), "w", encoding="utf-8", newline="\n") as f:
            f.write('[package]\nname = "checkout-math"\nversion = "0.2.0"\n')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_add_local_package_pins_sha256(self):
        entry = add_local_package(self.project, "checkout-math", self.lib)
        self.assertEqual(entry["version"], "0.2.0")
        self.assertEqual(entry["kind"], "local")
        self.assertEqual(len(entry["files"]), 2)
        self.assertTrue(all(len(d) == 64 for d in entry["files"].values()))
        report = verify_lockfile(self.project)
        self.assertTrue(report["all_ok"])
        self.assertTrue(report["packages"]["checkout-math"]["ok"])

    def test_tampered_library_fails_verification(self):
        add_local_package(self.project, "checkout-math", self.lib)
        with open(os.path.join(self.lib, "totals.mj"), "a", encoding="utf-8", newline="\n") as f:
            f.write("# tampered\n")
        report = verify_lockfile(self.project)
        self.assertFalse(report["all_ok"])
        self.assertEqual(report["packages"]["checkout-math"]["modified_files"], ["totals.mj"])

    def test_missing_library_fails_verification(self):
        add_local_package(self.project, "checkout-math", self.lib)
        os.remove(os.path.join(self.lib, "mass.mj"))
        report = verify_lockfile(self.project)
        self.assertFalse(report["all_ok"])
        self.assertEqual(report["packages"]["checkout-math"]["missing_files"], ["mass.mj"])

    def test_builtin_package_identity_verification(self):
        from mirapgl.pkg import add_package
        add_package(self.project, "crypto")
        report = verify_lockfile(self.project)
        self.assertTrue(report["all_ok"])
        self.assertTrue(report["packages"]["crypto"]["ok"])

    def test_library_without_mj_files_rejected(self):
        empty = os.path.join(self.tmp, "libs", "empty")
        os.makedirs(empty)
        with self.assertRaises(ValueError):
            add_local_package(self.project, "empty-lib", empty)


class TestObservabilityPrimitives(unittest.TestCase):
    def test_histogram_buckets_are_cumulative_and_overflow(self):
        hist = Histogram(buckets=(0.001, 0.002, 0.005))
        for value in (0.0005, 0.0015, 0.004, 0.02):
            hist.observe(value)
        snapshot = hist.snapshot()
        self.assertEqual(snapshot[0], (0.001, 1))
        self.assertEqual(snapshot[1], (0.002, 2))
        self.assertEqual(snapshot[2], (0.005, 3))
        self.assertEqual(snapshot[3], (float("inf"), 4))
        self.assertEqual(hist.count, 4)
        self.assertAlmostEqual(hist.sum, 0.026, places=6)

    def test_registry_prometheus_exposition(self):
        reg = MetricsRegistry("unit-test")
        reg.inc("http_requests_total", ("unit-test", "/v1/x", "200"))
        reg.inc("http_requests_total", ("unit-test", "/v1/x", "200"))
        reg.inc("http_requests_total", ("unit-test", "/v1/x", "422"))
        reg.observe_latency("policy_evaluation_latency_seconds", 0.001)
        text = reg.render_prometheus()
        self.assertIn('http_requests_total{service="unit-test",path="/v1/x",status="200"} 2', text)
        self.assertIn('http_requests_total{service="unit-test",path="/v1/x",status="422"} 1', text)
        self.assertIn('policy_evaluation_latency_seconds_bucket{le="0.001"} 1', text)
        self.assertIn('policy_evaluation_latency_seconds_bucket{le="+Inf"} 1', text)
        self.assertIn("policy_evaluation_latency_seconds_count 1", text)

    def test_audit_line_allowlist_blocks_personal_data(self):
        stream = io.StringIO()
        line = emit_audit_line(
            "policy_evaluation",
            {"service": "s", "elapsed_ms": 1.25, "email": "user@example.com", "token": "secret"},
            stream=stream,
        )
        self.assertIn('"service":"s"', line)
        self.assertIn('"elapsed_ms":1.25', line)
        self.assertNotIn("user@example.com", line)
        self.assertNotIn("secret", line)
        parsed = json.loads(line)
        self.assertEqual(parsed["event"], "policy_evaluation")
        self.assertIn("ts", parsed)


if __name__ == "__main__":
    unittest.main()
