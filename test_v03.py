import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))

from mirapgl import (
    BudgetError,
    Interpreter,
    MiraPGLVM,
    RustCodegen,
    StaticSafetyChecker,
    UnitError,
    add_package,
    init_project,
    list_packages,
)


class TestMiraPGLV03(unittest.TestCase):
    def test_bytecode_vm_sum_loop(self):
        out = []
        MiraPGLVM(output_fn=out.append).run_source("""
let total = 0
let i = 0
while i < 2000:
    total = total + i
    i = i + 1
print(total)
""")
        self.assertEqual(out, ["1999000"])

    def test_bytecode_vm_unit_mismatch(self):
        with self.assertRaises(UnitError):
            MiraPGLVM(output_fn=lambda _: None).run_source("let bad = 10 m + 5 s")

    def test_bytecode_vm_step_budget(self):
        with self.assertRaises(BudgetError):
            MiraPGLVM(output_fn=lambda _: None, step_limit=100).run_source("""
let i = 0
while i >= 0:
    i = i + 1
""")

    def test_static_checker_catches_unit_mismatch(self):
        rep = StaticSafetyChecker().check_source("let bad = 120 km + 45 s")
        self.assertFalse(rep.passed)
        self.assertEqual(rep.issues[0].category, "UNIT")

    def test_static_checker_catches_use_after_move(self):
        rep = StaticSafetyChecker().check_source("""
let buf = 42 kg
let owned = move(buf)
print(buf)
""")
        self.assertFalse(rep.passed)
        self.assertEqual(rep.issues[0].category, "OWNERSHIP")

    def test_static_checker_passes_clean_program(self):
        rep = StaticSafetyChecker().check_source("""
const G = 3.72 m/s2
let m = 100 kg
let f = m * G
print(f)
""")
        self.assertTrue(rep.passed)
        self.assertTrue(rep.zero_gc_compatible)

    def test_rust_codegen_emits_valid_crate(self):
        tmp = tempfile.mkdtemp(prefix="mirapgl_rs_")
        try:
            rs_path = RustCodegen().write_crate(
                """
let total = 0
let i = 0
while i < 10:
    total = total + i
    i = i + 1
print(total)
""",
                tmp,
                crate_name="rover_core",
            )
            self.assertTrue(os.path.exists(os.path.join(tmp, "Cargo.toml")))
            with open(rs_path, "r", encoding="utf-8") as f:
                code = f.read()
            self.assertIn("struct Tmr<T", code)
            self.assertIn("fn main()", code)
            self.assertIn("while (i < 10_i64)", code)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_stdlib_functions(self):
        out = []
        Interpreter(output_fn=out.append).run_source("""
print(vec_dot([1, 2, 3], [4, 5, 6]))
print(clamp(150, 0, 100))
print(len(sha256_hash("mars")))
""")
        self.assertEqual(out, ["32", "100", "64"])

    def test_package_manager_manifest_and_lock(self):
        tmp = tempfile.mkdtemp(prefix="mirapgl_pkg_")
        try:
            init_project(tmp, name="mars_app")
            add_package(tmp, "astro")
            add_package(tmp, "dtn-bpv7")
            pkgs = list_packages(tmp)
            self.assertEqual([p["name"] for p in pkgs], ["astro", "dtn-bpv7"])
            self.assertTrue(os.path.exists(os.path.join(tmp, "mirapgl.toml")))
            self.assertTrue(os.path.exists(os.path.join(tmp, "mirapgl.lock.json")))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
