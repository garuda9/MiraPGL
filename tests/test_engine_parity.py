#!/usr/bin/env python3
"""
Differential engine parity test suite for MiraPGL.

Executes a shared corpus of valid and adversarial programs across:
  - Reference Interpreter (mirapgl.Interpreter)
  - Bytecode Stack VM (mirapgl.MiraPGLVM)
  - Native Rust binary (when built locally or in CI)

Verifies identical stdout on valid programs and matching error categories on rejected programs.
"""

from __future__ import annotations

import os
import platform
import subprocess
import tempfile
import unittest
from pathlib import Path

from mirapgl import BudgetError, Interpreter, MathError, MiraPGLError, MiraPGLVM, UnitError

ROOT = Path(__file__).resolve().parents[1]


def _native_binary() -> Path | None:
    exe = "mirapgl.exe" if platform.system() == "Windows" else "mirapgl"
    cand = ROOT / "native" / "mirapgl-rs" / "target" / "release" / exe
    return cand if cand.exists() else None


VALID_CORPUS: list[tuple[str, str]] = [
    (
        "arithmetic_and_loops",
        """
fn sum_to(n):
    let total = 0
    let i = 0
    while i < n:
        total = total + i
        i = i + 1
    return total

print(sum_to(100))
print(2 ** 10)
""",
    ),
    (
        "string_repetition",
        """
print("ab" * 3)
print(2 * "xy")
print("z" * 0)
""",
    ),
    (
        "dimensional_units_and_contracts",
        """
fn travel(dist, speed):
    require speed > 0 m/s, "speed must be positive"
    let out = dist + speed * 4 s
    ensure out >= 0 m, "distance non-negative"
    return out

print(travel(10 m, 5 m/s))
""",
    ),
    (
        "interval_uncertainty",
        """
let wind = 100 Wh +- 30 Wh
print(wind.min)
print(wind.max)
""",
    ),
    (
        "tmr_self_healing",
        """
let bat = tmr(420 Wh, "pack")
inject_fault(bat, 1, -999 Wh)
print(read(bat))
print(bat.healed)
""",
    ),
    (
        "try_catch_recovery",
        """
let status = "init"
try:
    let x = 1 / 0
catch e:
    status = "recovered"
print(status)
""",
    ),
]

ERROR_CORPUS: list[tuple[str, str, type[MiraPGLError]]] = [
    ("unit_mismatch", "let bad = 120 km + 45 s\n", UnitError),
    ("division_by_zero", "let bad = 10 / 0\n", MathError),
    ("huge_exponent_cap", "let bad = 2 ** 1000000\n", MathError),
    ("huge_string_repetition", 'let bad = "a" * 100000000\n', BudgetError),
    (
        "non_catchable_step_budget",
        """
budget steps=50:
    try:
        let i = 0
        while i >= 0:
            i = i + 1
    catch e:
        print("should_not_catch")
""",
        BudgetError,
    ),
]


class TestEngineParity(unittest.TestCase):
    def test_valid_corpus_interpreter_vs_vm(self) -> None:
        for name, src in VALID_CORPUS:
            with self.subTest(case=name):
                interp_out: list[str] = []
                vm_out: list[str] = []
                Interpreter(output_fn=interp_out.append).run_source(src)
                MiraPGLVM(output_fn=vm_out.append).run_source(src)
                self.assertEqual(interp_out, vm_out, f"Output mismatch on {name}")

    def test_error_corpus_interpreter_vs_vm(self) -> None:
        for name, src, expected_exc in ERROR_CORPUS:
            with self.subTest(case=name):
                with self.assertRaises(expected_exc, msg=f"Interpreter did not raise {expected_exc.__name__} on {name}"):
                    Interpreter(output_fn=lambda _: None).run_source(src)
                with self.assertRaises(expected_exc, msg=f"VM did not raise {expected_exc.__name__} on {name}"):
                    MiraPGLVM(output_fn=lambda _: None).run_source(src)

    def test_native_binary_parity_when_present(self) -> None:
        native = _native_binary()
        if native is None:
            self.skipTest("Native Rust binary not built in this environment")

        with tempfile.TemporaryDirectory(prefix="mirapgl_parity_") as td:
            # Verify string repetition & integer arithmetic match native exit 0 and stdout
            p_ok = Path(td) / "ok.mj"
            p_ok.write_text('print("ab" * 3)\nprint(2 ** 10)\n', encoding="utf-8")
            proc = subprocess.run([str(native), str(p_ok)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout.strip().splitlines(), ["ababab", "1024"])

            # Verify native rejects 2 ** 63 overflow (no silent wraparound) and unit mismatch
            for label, code in [
                ("overflow_pow", "print(2 ** 63)\n"),
                ("unit_mismatch", "let bad = 120 km + 45 s\n"),
            ]:
                p_err = Path(td) / f"{label}.mj"
                p_err.write_text(code, encoding="utf-8")
                res = subprocess.run([str(native), str(p_err)], capture_output=True, text=True)
                self.assertNotEqual(res.returncode, 0, f"Native binary should reject {label}")


if __name__ == "__main__":
    unittest.main()
