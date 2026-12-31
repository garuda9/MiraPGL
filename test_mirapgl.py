import unittest
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

from mirapgl import (
    BudgetError,
    ContractError,
    Interpreter,
    RadiationError,
    UnitError,
)


def run_capture(code: str):
    lines = []
    interp = Interpreter(output_fn=lines.append)
    result = interp.run_source(code)
    return result, lines, interp


class TestMiraPGLLanguage(unittest.TestCase):
    def test_physics_units_and_conversion(self):
        _, lines, _ = run_capture("""
let d = 100 km
let t = 2 hr
let v = d / t
print(v.to("kmh"))
let f = 10 kg * 3.72 m/s2
print(f)
""")
        self.assertIn("50 km/h", lines[0])
        self.assertIn("37.2 N", lines[1])

    def test_unit_mismatch_raises(self):
        with self.assertRaises(UnitError):
            run_capture("let x = 10 m + 5 s")

    def test_tmr_cosmic_ray_self_healing(self):
        _, lines, _ = run_capture("""
let x = tmr(420 Wh, "bat")
inject_fault(x, 0, -999 Wh)
print(read(x))
print(x.healed)
""")
        self.assertIn("420 Wh", lines[0])
        self.assertEqual(lines[1], "1")

    def test_tmr_unrecoverable_double_fault(self):
        with self.assertRaises(RadiationError):
            run_capture("""
let x = tmr(100, "nav")
inject_fault(x, 0, 1)
inject_fault(x, 1, 2)
read(x)
""")

    def test_contracts_require_and_ensure(self):
        with self.assertRaises(ContractError):
            run_capture("""
fn check(v):
    require v > 0 m, "must be positive"
check(-5 m)
""")

    def test_energy_budget_enforced(self):
        with self.assertRaises(BudgetError):
            run_capture("""
budget energy=10 Wh, steps=20:
    spend(6 Wh)
    spend(6 Wh)
""")

    def test_step_budget_enforced(self):
        with self.assertRaises(BudgetError):
            run_capture("""
budget steps=5:
    let i = 0
    while i < 10:
        i = i + 1
""")

    def test_dtn_delay_and_priority(self):
        _, lines, _ = run_capture("""
link_delay("mars", 10 min)
send "low" -> "mars" priority=1, ttl=1 hr
send "high" -> "mars" priority=9, ttl=1 hr
print(receive "mars")
advance_clock(10 min)
print(receive "mars")
print(receive "mars")
""")
        self.assertEqual(lines, ["none", "high", "low"])

    def test_dtn_ttl_expiration(self):
        _, lines, interp = run_capture("""
link_delay("probe", 20 min)
send "stale" -> "probe" priority=5, ttl=5 min
advance_clock(25 min)
print(receive "probe")
print(dropped_bundles())
""")
        self.assertEqual(lines, ["none", "1"])
        self.assertEqual(interp.dtn.dropped_expired, 1)

    def test_uncertain_values(self):
        _, lines, _ = run_capture("""
let sensor = 20 m +- 1.5 m
print(sensor.min)
print(sensor.max)
""")
        self.assertIn("18.5 m", lines[0])
        self.assertIn("21.5 m", lines[1])

    def test_mars_rover_demo_runs_cleanly(self):
        demo_path = os.path.join(os.path.dirname(__file__), "examples", "mars_rover.mj")
        with open(demo_path, "r", encoding="utf-8") as f:
            source = f.read()
        _, lines, interp = run_capture(source)
        self.assertIn("OK:ARES-7 Sol 142 Surface Traverse", interp.mission_log)
        self.assertTrue(any("WATER_ICE_DETECTED_ALERT" in line for line in lines))


if __name__ == "__main__":
    unittest.main(verbosity=2)
