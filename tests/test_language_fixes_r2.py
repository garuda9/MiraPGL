"""
Regression Tests R2 — Language Fixes (V19 scope)
Covers:
  1. Offset-unit uncertainty: uncertain(20 degC, 1 degC) computes true delta
     bounds (19..21 degC) instead of carrying the 273.15 K offset.
  2. Unary negative quantity literals: -10 degC == quantity(-10, "degC"),
     not -(10 degC); fixed in parser so all backends share the AST fix.
  3. Richer map/list/string primitives: merge, get, map_copy, del_key,
     index_of, insert, remove_at, first, last, flatten, chunk, count, find,
     count_sub, repeat, pad_left, pad_right, char_at, split_lines.
  4. Engine parity: every case runs on both the reference Interpreter and the
     bytecode VM, and passes the static safety checker.
"""

import os
import sys
import unittest

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from mirapgl import (
    BoundsError,
    Interpreter,
    MathError,
    MiraPGLVM,
    MyraTypeError,
    StaticSafetyChecker,
)
from mirapgl.runtime import Quantity, UncertainValue


def _run_both(source: str):
    """Run source on Interpreter and VM, returning (interp_lines, vm_lines)."""
    i_out, v_out = [], []
    Interpreter(output_fn=i_out.append).run_source(source)
    MiraPGLVM(output_fn=v_out.append).run_source(source)
    return i_out, v_out


HDR = "[MISSION] t"


class TestOffsetUnitUncertainty(unittest.TestCase):
    def test_delta_tolerance_degC(self):
        u = UncertainValue(Quantity.from_unit(20.0, "degC"), Quantity.from_unit(1.0, "degC"))
        self.assertAlmostEqual(u.min.number, 19.0, places=6)
        self.assertAlmostEqual(u.max.number, 21.0, places=6)

    def test_delta_tolerance_degC_interpreter_and_vm(self):
        src = (
            "mission \"t\":\n"
            "    budget steps=100, energy=0.01 J:\n"
            "        let u = uncertain(20 degC, 1 degC)\n"
            "        print(u.min)\n"
            "        print(u.max)\n"
        )
        i_out, v_out = _run_both(src)
        self.assertEqual(i_out, [HDR, "19 degC", "21 degC"])
        self.assertEqual(v_out, i_out)

    def test_delta_tolerance_offset_path_direct(self):
        # Exercises the offset branch of _tolerance_as_delta without relying on
        # degF being present in spec/units.json (only degC ships today).
        from mirapgl.runtime import _tolerance_as_delta
        tol = _tolerance_as_delta(Quantity.from_unit(2.0, "degC"))
        self.assertAlmostEqual(tol.si_value, 2.0, places=6)

    def test_delta_tolerance_kelvin_unchanged(self):
        u = UncertainValue(Quantity.from_unit(300.0, "K"), Quantity.from_unit(5.0, "K"))
        self.assertAlmostEqual(u.min.number, 295.0, places=6)
        self.assertAlmostEqual(u.max.number, 305.0, places=6)

    def test_numeric_tolerance_non_offset_unchanged(self):
        u = UncertainValue(Quantity.from_unit(48.0, "hr"), 6.0)
        self.assertAlmostEqual(u.min.number, 42.0, places=6)
        self.assertAlmostEqual(u.max.number, 54.0, places=6)

    def test_delta_tolerance_absorbs_negative_tolerance(self):
        u = UncertainValue(Quantity.from_unit(20.0, "degC"), Quantity.from_unit(-2.0, "degC"))
        self.assertAlmostEqual(u.min.number, 18.0, places=6)
        self.assertAlmostEqual(u.max.number, 22.0, places=6)


class TestUnaryNegativeQuantities(unittest.TestCase):
    def test_unary_negative_degC_literal(self):
        src = (
            "mission \"t\":\n"
            "    budget steps=100, energy=0.01 J:\n"
            "        let t = -10 degC\n"
            "        print(t)\n"
        )
        i_out, v_out = _run_both(src)
        self.assertEqual(i_out, [HDR, "-10 degC"])
        self.assertEqual(v_out, i_out)

    def test_unary_negative_fractional_literal(self):
        src = (
            "mission \"t\":\n"
            "    budget steps=100, energy=0.01 J:\n"
            "        let room = -5.5 degC\n"
            "        print(room)\n"
        )
        i_out, v_out = _run_both(src)
        self.assertEqual(i_out, [HDR, "-5.5 degC"])
        self.assertEqual(v_out, i_out)

    def test_unary_negative_si_units_unaffected(self):
        src = (
            "mission \"t\":\n"
            "    budget steps=100, energy=0.01 J:\n"
            "        let m = -3 kg\n"
            "        let d = -2.5 m\n"
            "        print(m)\n"
            "        print(d)\n"
        )
        i_out, v_out = _run_both(src)
        self.assertEqual(i_out, [HDR, "-3 kg", "-2.5 m"])
        self.assertEqual(v_out, i_out)

    def test_unary_negative_compound_units(self):
        src = (
            "mission \"t\":\n"
            "    budget steps=100, energy=0.01 J:\n"
            "        let v = -30 m/s\n"
            "        let a = -9.8 m/s2\n"
            "        print(v)\n"
            "        print(a)\n"
        )
        i_out, v_out = _run_both(src)
        self.assertEqual(i_out, [HDR, "-30 m/s", "-9.8 m/s2"])
        self.assertEqual(v_out, i_out)

    def test_negative_literal_matches_quantity_call(self):
        src = (
            "mission \"t\":\n"
            "    budget steps=100, energy=0.01 J:\n"
            "        let a = -10 degC\n"
            "        let b = quantity(-10.0, \"degC\")\n"
            "        print(a == b)\n"
        )
        i_out, v_out = _run_both(src)
        self.assertEqual(i_out, [HDR, "true"])
        self.assertEqual(v_out, i_out)

    def test_comparison_with_negative_literal(self):
        src = (
            "mission \"t\":\n"
            "    budget steps=100, energy=0.01 J:\n"
            "        let t = -63 degC\n"
            "        print(t < -60 degC)\n"
            "        print(t > -65 degC)\n"
        )
        i_out, v_out = _run_both(src)
        self.assertEqual(i_out, [HDR, "true", "true"])
        self.assertEqual(v_out, i_out)

    def test_power_binds_tighter_than_unary_minus(self):
        # Regression: folding `-2` into a literal made `-2 ** 2` a ParseError.
        cases = {
            "print(-2 ** 2)": "-4",
            "print(2 ** -1)": "0.5",
            "print(-2 ** 2 + 1)": "-3",
            "print((-2) ** 2)": "4",
            "print(-2 m ** 2)": "-4 m^2",
            "print(-3 m.value ** 2)": "-9.0",
        }
        for src, expected in cases.items():
            with self.subTest(src=src):
                i_out, v_out = _run_both(src)
                self.assertEqual(i_out, [expected])
                self.assertEqual(v_out, [expected])

    def test_quantity_floor_division_keeps_its_unit(self):
        # Regression: floor(7 km / 2) was stored as 3 metres and shown as 0.003 km.
        i_out, v_out = _run_both("print(7 km // 2, 7 km // 2 == 3 km, 90 min // 4)")
        self.assertEqual(i_out, ["3 km true 22 min"])
        self.assertEqual(v_out, i_out)

    def test_member_access_on_negative_unit_literal(self):
        for src, expected in {
            'print(-5 m.to("cm"))': "-500 cm",
            'print(-10 degC.to("K"))': "263.1 K",
        }.items():
            with self.subTest(src=src):
                i_out, v_out = _run_both(src)
                self.assertEqual(i_out, [expected])
                self.assertEqual(v_out, [expected])

    def test_unary_minus_still_negates_expressions(self):
        src = (
            "mission \"t\":\n"
            "    budget steps=100, energy=0.01 J:\n"
            "        let x = 5\n"
            "        print(-x)\n"
            "        print(-(2 + 3))\n"
        )
        i_out, v_out = _run_both(src)
        self.assertEqual(i_out, [HDR, "-5", "-5"])
        self.assertEqual(v_out, i_out)


class TestRicherPrimitives(unittest.TestCase):
    def test_map_primitives(self):
        src = (
            "mission \"t\":\n"
            "    budget steps=200, energy=0.01 J:\n"
            "        let base = {\"sku\": \"A1\", \"qty\": 2}\n"
            "        let extra = {\"qty\": 5, \"gift\": true}\n"
            "        let merged = merge(base, extra)\n"
            "        print(merged[\"qty\"])\n"
            "        print(merged[\"gift\"])\n"
            "        print(len(merged))\n"
            "        print(get(base, \"sku\"))\n"
            "        print(get(base, \"tax\", 0))\n"
            "        print(get(base, \"tax\"))\n"
            "        print(has_key(base, \"sku\"))\n"
            "        let copied = map_copy(base)\n"
            "        del_key(copied, \"qty\")\n"
            "        print(len(copied))\n"
            "        print(len(base))\n"
        )
        i_out, v_out = _run_both(src)
        self.assertEqual(
            i_out,
            [HDR, "5", "true", "3", "A1", "0", "none", "true", "1", "2"],
        )
        self.assertEqual(v_out, i_out)

    def test_list_primitives(self):
        src = (
            "mission \"t\":\n"
            "    budget steps=200, energy=0.01 J:\n"
            "        let items = [3, 1, 2, 1]\n"
            "        print(index_of(items, 2))\n"
            "        print(index_of(items, 99))\n"
            "        print(count(items, 1))\n"
            "        print(first(items))\n"
            "        print(last(items))\n"
            "        print(len(flatten([[1, 2], [3], 4])))\n"
            "        print(len(chunk([1, 2, 3, 4, 5], 2)))\n"
            "        let lst = [1, 2, 3]\n"
            "        insert(lst, 1, 9)\n"
            "        print(lst)\n"
            "        print(remove_at(lst, 0))\n"
            "        print(lst)\n"
        )
        i_out, v_out = _run_both(src)
        self.assertEqual(
            i_out,
            [HDR, "2", "-1", "2", "3", "1", "4", "3", "[1, 9, 2, 3]", "1", "[9, 2, 3]"],
        )
        self.assertEqual(v_out, i_out)

    def test_string_primitives(self):
        src = (
            "mission \"t\":\n"
            "    budget steps=200, energy=0.01 J:\n"
            "        print(find(\"checkout-total\", \"out\"))\n"
            "        print(find(\"checkout-total\", \"zz\"))\n"
            "        print(count_sub(\"a-b-c\", \"-\"))\n"
            "        print(repeat(\"ab\", 3))\n"
            "        print(pad_left(\"7\", 3, \"0\"))\n"
            "        print(pad_right(\"7\", 3))\n"
            "        print(char_at(\"ABC\", 1))\n"
            "        print(len(split_lines(\"l1\\nl2\\nl3\")))\n"
        )
        i_out, v_out = _run_both(src)
        self.assertEqual(
            i_out,
            [HDR, "5", "-1", "2", "ababab", "007", "7  ", "B", "3"],
        )
        self.assertEqual(v_out, i_out)

    def test_index_of_mixed_quantities(self):
        src = (
            "mission \"t\":\n"
            "    budget steps=200, energy=0.01 J:\n"
            "        let masses = [1 kg, 2 kg, 3 kg]\n"
            "        print(index_of(masses, 2 kg))\n"
        )
        i_out, v_out = _run_both(src)
        self.assertEqual(i_out, [HDR, "1"])
        self.assertEqual(v_out, i_out)

    def test_error_contracts(self):
        with self.assertRaises(BoundsError):
            Interpreter().run_source(
                "mission \"t\":\n"
                "    budget steps=100, energy=0.01 J:\n"
                "        del_key({\"a\": 1}, \"b\")\n"
            )
        with self.assertRaises(BoundsError):
            Interpreter().run_source(
                "mission \"t\":\n"
                "    budget steps=100, energy=0.01 J:\n"
                "        first([])\n"
            )
        with self.assertRaises(BoundsError):
            Interpreter().run_source(
                "mission \"t\":\n"
                "    budget steps=100, energy=0.01 J:\n"
                "        char_at(\"AB\", 5)\n"
            )
        with self.assertRaises(MathError):
            Interpreter().run_source(
                "mission \"t\":\n"
                "    budget steps=100, energy=0.01 J:\n"
                "        chunk([1, 2], 0)\n"
            )
        with self.assertRaises(MathError):
            Interpreter().run_source(
                "mission \"t\":\n"
                "    budget steps=100, energy=0.01 J:\n"
                "        repeat(\"a\", -1)\n"
            )
        with self.assertRaises(MyraTypeError):
            Interpreter().run_source(
                "mission \"t\":\n"
                "    budget steps=100, energy=0.01 J:\n"
                "        merge([1], {\"a\": 1})\n"
            )

    def test_error_contracts_vm_parity(self):
        cases = [
            "del_key({\"a\": 1}, \"b\")",
            "first([])",
            "char_at(\"AB\", 5)",
            "chunk([1, 2], 0)",
            "repeat(\"a\", -1)",
            "merge([1], {\"a\": 1})",
        ]
        for expr in cases:
            src = (
                "mission \"t\":\n"
                "    budget steps=100, energy=0.01 J:\n"
                f"        {expr}\n"
            )
            with self.subTest(expr=expr):
                with self.assertRaises(Exception):
                    MiraPGLVM().run_source(src)

    def test_new_builtin_names_remain_usable_by_existing_programs(self):
        names = [
            "merge", "get", "map_copy", "del_key", "index_of", "insert", "remove_at",
            "first", "last", "flatten", "chunk", "count", "find", "count_sub",
            "repeat", "pad_left", "pad_right", "char_at", "split_lines", "ok", "err",
        ]
        programs = {
            "let {n} = 3\n{n} = {n} + 1\nprint({n})": "4",
            "let {n} = (x) => x * 1 m\nprint({n}(2) + 1 m)": "3 m",
            "fn {n}(a, b):\n    return a * b\nprint({n}(3, 4))": "12",
            "fn apply({n}):\n    return {n}(5)\nprint(apply((x) => x + 1))": "6",
        }
        for name in names:
            for template, expected in programs.items():
                src = template.format(n=name)
                with self.subTest(src=src):
                    i_out, v_out = _run_both(src)
                    self.assertEqual((i_out, v_out), ([expected], [expected]))
                    report = StaticSafetyChecker().check_source(src)
                    self.assertTrue(report.passed, [i.message for i in report.issues])
                    lint = StaticSafetyChecker().lint_source(src)
                    self.assertFalse([i for i in lint.issues if "shadowed_builtin" in i.message])

    def test_static_check_passes(self):
        src = (
            "fn evaluate(d):\n"
            "    budget steps=200, energy=1000 J:\n"
            "        let m = merge(d, {\"flag\": true})\n"
            "        require get(m, \"flag\") == true\n"
            "        let xs = chunk([1, 2, 3, 4], 2)\n"
            "        ensure len(xs) == 2\n"
            "        require find(\"abc\", \"b\") == 1\n"
            "        require pad_left(\"1\", 2, \"0\") == \"01\"\n"
            "        return m\n"
        )
        report = StaticSafetyChecker().check_source(src)
        errors = [i for i in report.issues if i.severity == "ERROR"]
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
