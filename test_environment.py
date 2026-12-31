import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))

from myrapgl import EnvironmentManager, MyraPGLError, SandboxRunner


GOOD_V1 = """
let weight = 899 kg * 3.72 m/s2
print("V1 weight:", weight)
"""

GOOD_V2 = """
let speed = 60 km / 2 hr
print("V2 speed:", speed.to("kmh"))
"""

BAD_UNITS = """
let broken = 120 km + 45 s
print(broken)
"""

INFINITE_LOOP = """
let i = 0
while i >= 0:
    i = i + 1
"""


class TestMyraPGLEnvironment(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="myrapgl_env_test_")
        self.env = EnvironmentManager(root_dir=self.tmpdir)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_sandbox_stops_infinite_loop(self):
        report = SandboxRunner(default_steps=100).run(INFINITE_LOOP)
        self.assertFalse(report.passed)
        self.assertEqual(report.error_type, "BudgetError")

    def test_failing_candidate_rejected_before_transport(self):
        bundle = self.env.submit_candidate(BAD_UNITS, source_name="bad.mj", author="ai-bot")
        self.assertEqual(bundle.status, "REJECTED")
        self.assertEqual(self.env.list_bundles(include_archive=False), [])
        with self.assertRaises(MyraPGLError):
            self.env.promote(bundle.bundle_id)

    def test_promote_run_and_rollback_live(self):
        b1 = self.env.submit_candidate(GOOD_V1, source_name="v1.mj", author="dev")
        self.assertEqual(b1.status, "PENDING")
        self.env.promote(b1.bundle_id)

        out1 = self.env.run_live()
        self.assertTrue(any("V1 weight:" in line for line in out1))

        b2 = self.env.submit_candidate(GOOD_V2, source_name="v2.mj", author="ai-bot")
        self.env.promote(b2.bundle_id)
        out2 = self.env.run_live()
        self.assertTrue(any("30 km/h" in line for line in out2))

        status = self.env.live_status()
        self.assertEqual(status["version"], 2)
        self.assertEqual(status["history_count"], 1)

        rolled = self.env.rollback()
        self.assertEqual(rolled["version"], 1)
        out_rb = self.env.run_live()
        self.assertTrue(any("V1 weight:" in line for line in out_rb))

    def test_transport_blocks_tampered_bundle(self):
        bundle = self.env.submit_candidate(GOOD_V1, source_name="v1.mj", author="ai-bot")
        qpath = os.path.join(self.env.transport_queue, f"{bundle.bundle_id}.json")
        with open(qpath, "r", encoding="utf-8") as f:
            data = json.load(f)
        # Tamper with source code after sandbox verification
        data["source_code"] = "print('HACKED')"
        with open(qpath, "w", encoding="utf-8") as f:
            json.dump(data, f)

        with self.assertRaises(MyraPGLError) as ctx:
            self.env.promote(bundle.bundle_id)
        self.assertIn("SHA-256 mismatch", str(ctx.exception))

    def test_background_ai_bot_inbox_pipeline(self):
        good_path = os.path.join(self.env.sandbox_inbox, "01_good.mj")
        bad_path = os.path.join(self.env.sandbox_inbox, "02_bad.mj")
        with open(good_path, "w", encoding="utf-8") as f:
            f.write(GOOD_V2)
        with open(bad_path, "w", encoding="utf-8") as f:
            f.write(BAD_UNITS)

        results = self.env.process_inbox_once(auto_promote=True, author="ai-bot")
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].status, "PROMOTED")
        self.assertEqual(results[1].status, "REJECTED")
        out = self.env.run_live()
        self.assertTrue(any("30 km/h" in line for line in out))


if __name__ == "__main__":
    unittest.main(verbosity=2)
