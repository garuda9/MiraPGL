"""
Gate 2 Regression Tests for Reproducible Edge-Case Bugs
Covers:
  1. MiraPGLVM RecursionError on return/break inside try/finally
  2. Parser RecursionError on deeply nested parentheses
  3. Unhandled ValueError / MemoryError on huge int pow / range / str mul
  4. Lexer silent truncation on NUL byte (\x00)
  5. Token missing registry_id for true/false/none literals
  6. Step-1 ID loader corrupting scientific notation numbers (1.5e-4)
  7. RustCodegen main() passing owned `_rt` instead of `&mut _rt`
  8. const collection mutation bypass via append()/pop()/extend()
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from mirapgl import (
    ContractError,
    Interpreter,
    Lexer,
    LexerError,
    MathError,
    MissionFault,
    MiraPGLError,
    MiraPGLVM,
    ParseError,
    Parser,
    RustCodegen,
    StaticSafetyChecker,
    UnitError,
    fix_source,
)
from mirapgl.step1_id_loader import load_step1_ids
from mirapgl.tokens import TokenType


class TestGate2Regressions(unittest.TestCase):
    def test_vm_try_finally_return_and_break_parity(self):
        src_ret = (
            "fn f():\n"
            "    try:\n"
            "        return 1\n"
            "    finally:\n"
            "        return 2\n"
            "print(f())\n"
        )
        i_out, v_out = [], []
        Interpreter(output_fn=i_out.append).run_source(src_ret)
        MiraPGLVM(output_fn=v_out.append).run_source(src_ret)
        self.assertEqual(i_out, ["2"])
        self.assertEqual(v_out, ["2"])

        src_brk = (
            "for i in range(3):\n"
            "    try:\n"
            "        break\n"
            "    finally:\n"
            "        break\n"
            "print(99)\n"
        )
        i_out2, v_out2 = [], []
        Interpreter(output_fn=i_out2.append).run_source(src_brk)
        MiraPGLVM(output_fn=v_out2.append).run_source(src_brk)
        self.assertEqual(i_out2, ["99"])
        self.assertEqual(v_out2, ["99"])

    def test_parser_deep_parens_raises_parse_error_not_recursion_error(self):
        src = "(" * 150 + "1" + ")" * 150
        with self.assertRaises(MiraPGLError):
            Parser(Lexer(src).tokenize(), source=src).parse()

    def test_zero_traceback_on_huge_pow_range_and_str_mul(self):
        for bad_src in (
            "print(2 ** 10000000)",
            "print(range(0, 1000000000))",
            'print("a" * 1000000000)',
        ):
            with self.subTest(src=bad_src):
                with self.assertRaises(MiraPGLError):
                    Interpreter().run_source(bad_src)
                with self.assertRaises(MiraPGLError):
                    MiraPGLVM().run_source(bad_src)

    def test_lexer_rejects_nul_byte_without_silent_truncation(self):
        with self.assertRaises(LexerError):
            Lexer("let x = 1\x00 + 2").tokenize()

    def test_tokens_bool_and_none_carry_registry_ids(self):
        toks = Lexer("true false none").tokenize()
        for tok in toks[:3]:
            self.assertIsNotNone(tok.registry_id, f"Missing registry_id on {tok!r}")

    def test_step1_id_loader_preserves_scientific_notation(self):
        stream = load_step1_ids("let x = 1.5e-4\nlet y = 1.5e+4\n")
        self.assertIn("1.5e-4", stream.id_lines[0][1])
        self.assertIn("1.5e+4", stream.id_lines[1][1])

    def test_rust_codegen_main_passes_mut_ref_rt(self):
        src = "fn f():\n    return 1\nprint(f())\n"
        rs = RustCodegen().emit_program(src)
        main_part = rs[rs.rfind("fn main()"):]
        self.assertNotIn("f(_rt)", main_part)

    def test_const_list_cannot_be_mutated_via_append(self):
        src = "const a = [1, 2]\nappend(a, 3)\n"
        rep = StaticSafetyChecker(check_ram=False).check_source(src)
        self.assertFalse(rep.passed)
        with self.assertRaises(ContractError):
            Interpreter().run_source(src)
        with self.assertRaises(ContractError):
            MiraPGLVM().run_source(src)

    def test_prompt_guide_fenced_blocks_pass_safety_and_parity(self):
        guide_path = os.path.join(ROOT_DIR, "PROMPT_GUIDE.md")
        with open(guide_path, "r", encoding="utf-8") as f:
            guide_text = f.read()
        blocks = re.findall(r"```mirapgl\r?\n(.*?)```", guide_text, re.DOTALL)
        self.assertEqual(len(blocks), 5, "Expected 5 fenced mirapgl code blocks in PROMPT_GUIDE.md")
        for idx, block in enumerate(blocks, start=1):
            with self.subTest(block=idx):
                rep = StaticSafetyChecker(check_ram=False).check_source(block)
                self.assertTrue(rep.passed, f"PROMPT_GUIDE.md block {idx} safety failed: {rep.issues}")
                i_out, v_out = [], []
                Interpreter(output_fn=i_out.append).run_source(block)
                MiraPGLVM(output_fn=v_out.append).run_source(block)
                self.assertEqual(i_out, v_out)

    def test_static_checker_gate2_findings(self):
        rep_bool = StaticSafetyChecker(check_ram=False).check_source("print(bool(1))\n")
        self.assertFalse(rep_bool.passed)
        self.assertTrue(any(i.code == "PYR-ERR-0004" for i in rep_bool.issues), rep_bool.issues)

        rep_append = StaticSafetyChecker(check_ram=False).check_source(
            "let arr = [1, 2]\nappend(arr, 3)\nprint(arr[2])\n"
        )
        self.assertTrue(rep_append.passed, rep_append.issues)

        rep_vel = StaticSafetyChecker(check_ram=False).check_source(
            "fn vel(d: m, t: s) -> m/s:\n    return d / t\nlet bad = vel(d=10 s, t=2 s)\n"
        )
        self.assertFalse(rep_vel.passed)

        rep_try = StaticSafetyChecker(check_ram=False).check_source(
            "try:\n    let bad = 10 / 0\ncatch err:\n    print(err.category)\n"
        )
        self.assertTrue(rep_try.passed, rep_try.issues)

    def test_vm_try_catch_finally_executes_finally_once(self):
        src = (
            "try:\n"
            "    let x = 1 / 0\n"
            "catch e:\n"
            "    let y = 1\n"
            "finally:\n"
            '    print("FIN")\n'
            "try:\n"
            "    let z = 1 / 0\n"
            "catch e:\n"
            '    print("OK2")\n'
        )
        i_out, v_out = [], []
        Interpreter(output_fn=i_out.append).run_source(src)
        MiraPGLVM(output_fn=v_out.append).run_source(src)
        self.assertEqual(i_out, ["FIN", "OK2"])
        self.assertEqual(v_out, ["FIN", "OK2"])

    def test_step1_id_loader_delimiters_fstring_and_sci_notation(self):
        src = '@ : . , ( ) [ ] { }\nprint(f"{d[\'k\']}")\nlet x = 1.5e-4\n'
        stream = load_step1_ids(src)
        line1 = stream.id_lines[0][1]
        self.assertEqual(len(re.findall(r"PYR-OP-\d+", line1)), 10, line1)
        self.assertIn("f\"{d['k']}\"", stream.id_lines[1][1])
        self.assertIn("1.5e-4", stream.id_lines[2][1])

    def test_token_registry_id_literals(self):
        src = 'let a = "let"\nlet b = "+"\nlet c = f"x={1}"\nlet d = true\nlet e = false\nlet f = none\n'
        toks = Lexer(src).tokenize()
        strings = [t for t in toks if t.type == TokenType.STRING]
        self.assertEqual(len(strings), 2)
        for t in strings:
            self.assertIsNone(t.registry_id, f"STRING token should have registry_id=None: {t!r}")

        tagged = [t for t in toks if t.type in (TokenType.FSTRING, TokenType.BOOL, TokenType.NONE)]
        self.assertEqual(len(tagged), 4)
        for t in tagged:
            self.assertIsNotNone(t.registry_id, f"Expected non-None registry_id on {t!r}")

    def test_rust_codegen_round_unit_and_reused_var_clone(self):
        src = "print(round(10.567 km, 1))\nlet i = 5\nprint(i, i)\n"
        rs = RustCodegen().emit_program(src)
        main_part = rs[rs.rfind("fn main()"):]
        self.assertRegex(main_part, r'rt_round\([^;\n]*"km"')
        self.assertIn("i.clone()", main_part)

    def test_fix_source_logical_and_spacing(self):
        self.assertEqual(fix_source("if a&&b:"), "if a and b:\n")

    def test_rust_codegen_non_loop_try_catch_no_break_continue_arms(self):
        from benchmarks.ai_first_shot_eval import validate_emitted_rust

        for label, src in [
            (
                "top_level_try",
                "try:\n    let x = 1 / 0\ncatch err:\n    print(err.category)\n",
            ),
            (
                "fn_non_loop_try",
                "fn f():\n    try:\n        let x = 1 / 0\n    catch err:\n        print(err.category)\nf()\n",
            ),
        ]:
            with self.subTest(label=label):
                rs = RustCodegen().emit_program(src)
                self.assertNotIn("_CtrlFlow::Break => break", rs)
                self.assertNotIn("_CtrlFlow::Continue => continue", rs)
                validate_emitted_rust(rs, label)

    def test_builtin_shadowing_parity_and_const_errors(self):
        from benchmarks.ai_first_shot_eval import validate_emitted_rust

        with open(os.path.join(ROOT_DIR, "selfhost", "m1_test.mj"), "r", encoding="utf-8") as f:
            m1_src = f.read()

        shadow_cases = [
            ("let_sum", "let sum = 10 + 5\nprint(sum)\n", ["15"]),
            ("let_items", "let items = [1, 2, 3]\nprint(len(items), items[1])\n", ["3 2"]),
            ("fn_trim", 'fn trim(s):\n    return "custom:" + s\nprint(trim("ok"))\n', ["custom:ok"]),
            (
                "m1_test",
                m1_src,
                [
                    "=== MiraPGL Selfhost v0.2.0 (Raw x86-64 Machine Code) ===",
                    "12 + 30 =",
                    "42",
                    "42 - 7 =",
                    "35",
                    "35 * 3 =",
                    "105",
                    "105 / 5 =",
                    "21.0",
                    "10 - 25 =",
                    "-15",
                ],
            ),
        ]
        for label, src, expected_out in shadow_cases:
            with self.subTest(case=label):
                rep = StaticSafetyChecker(check_ram=False).check_source(src)
                self.assertTrue(rep.passed, f"{label} safety failed: {rep.issues}")
                i_out, v_out = [], []
                Interpreter(output_fn=i_out.append).run_source(src)
                MiraPGLVM(output_fn=v_out.append).run_source(src)
                self.assertEqual(i_out, expected_out)
                self.assertEqual(v_out, expected_out)
                rs = RustCodegen().emit_program(src)
                validate_emitted_rust(rs, label)

        for label, bad_src in [
            ("bare_assign_sum", "sum = 10\n"),
            ("redeclare_const", "const x = 1\nlet x = 2\n"),
        ]:
            for eng_name, engine_cls in (("Interpreter", Interpreter), ("MiraPGLVM", MiraPGLVM)):
                with self.subTest(case=label, engine=eng_name):
                    with self.assertRaises(ContractError) as ctx:
                        engine_cls().run_source(bad_src)
                    self.assertEqual(ctx.exception.code, "PYR-ERR-0003")

    def test_server_wheel_safe_loaders_with_empty_root_dir(self):
        from server import mirapgl_server

        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch.object(mirapgl_server, "ROOT_DIR", tmpdir):
                for sample_name in ("dog_playing.mj", "calculator.mj", "mars_descent_visual.mj"):
                    text = mirapgl_server._load_example(sample_name)
                    self.assertIsInstance(text, str)
                    self.assertGreater(len(text.strip()), 0, f"Empty fallback for {sample_name}")
                self.assertEqual(mirapgl_server._load_example("nonexistent_example.mj"), "")

                reg_count = mirapgl_server._registry_id_count()
                self.assertIsInstance(reg_count, int)
                self.assertGreater(reg_count, 0)

                ai_spec = mirapgl_server._load_ai_spec()
                self.assertIsInstance(ai_spec, dict)

    def test_rust_codegen_custom_unit_display_and_scale_offset(self):
        from benchmarks.ai_first_shot_eval import validate_emitted_rust

        src = (
            'define_unit("martian_mile", 1609.344 m)\n'
            'let leg = quantity(2, "martian_mile")\n'
            "print(leg)\n"
        )
        rs = RustCodegen().emit_program(src)
        self.assertIn("scale: f64,", rs)
        self.assertIn("offset: f64,", rs)
        self.assertIn("impl fmt::Display for Val", rs)
        self.assertIn("q.display_number()", rs)
        self.assertIn('"martian_mile"', rs)
        validate_emitted_rust(rs, "custom_unit_display")

    def test_cli_unknown_flag_json_error_code_pyr_err_0023(self):
        proc = subprocess.run(
            [sys.executable, os.path.join(ROOT_DIR, "mirapgl.py"), "check", "--unknown-flag", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(proc.returncode, 0)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["passed"])
        diags = payload.get("diagnostics", [])
        self.assertTrue(diags, f"Expected diagnostics in CLI JSON: {payload}")
        self.assertEqual(diags[0]["code"], "PYR-ERR-0023")
        self.assertEqual(diags[0]["category"], "CLI")

    def test_native_rust_runtime_builtins_coverage_and_delimiters(self):
        from benchmarks.ai_first_shot_eval import _strip_rust_strings_and_comments
        from mirapgl.stdlib import BUILTIN_NAMES

        main_rs_path = os.path.join(ROOT_DIR, "native", "mirapgl-rs", "src", "main.rs")
        with open(main_rs_path, "r", encoding="utf-8") as f:
            main_rs = f.read()

        self.assertEqual(len(BUILTIN_NAMES), 115)
        missing = [name for name in sorted(BUILTIN_NAMES) if f'"{name}"' not in main_rs]
        self.assertEqual(missing, [], f"Missing builtins in native/mirapgl-rs/src/main.rs: {missing}")

        stripped = _strip_rust_strings_and_comments(main_rs)
        pairs = {"(": ")", "[": "]", "{": "}"}
        closing = {v: k for k, v in pairs.items()}
        stack = []
        for idx, ch in enumerate(stripped):
            if ch in pairs:
                stack.append(ch)
            elif ch in closing:
                self.assertTrue(stack, f"Unmatched closing {ch!r} at stripped offset {idx}")
                self.assertEqual(stack.pop(), closing[ch], f"Mismatched {ch!r} at stripped offset {idx}")
        self.assertEqual(stack, [], f"Unclosed delimiters in main.rs: {stack}")

    def test_vm_mission_propagates_exceptions_and_aborts(self):
        cases = [
            ("fail", 'mission "M":\n    fail 1\n', MissionFault),
            ("require", 'mission "M":\n    require false, "bad"\n', ContractError),
            ("div_zero", 'mission "M":\n    let x = 1 / 0\n', MathError),
            ("unit_mismatch", 'mission "M":\n    let x = 1 m + 1 s\n', UnitError),
        ]
        for label, src, exc_cls in cases:
            for eng_name, engine_cls in (("Interpreter", Interpreter), ("MiraPGLVM", MiraPGLVM)):
                with self.subTest(case=label, engine=eng_name):
                    eng = engine_cls(output_fn=[].append)
                    with self.assertRaises(exc_cls):
                        eng.run_source(src)
                    self.assertEqual(eng.mission_log, ["START:M", "ABORT:M"])

        catch_src = (
            "try:\n"
            '    mission "M":\n'
            "        fail 1\n"
            "catch err:\n"
            "    print(err.category)\n"
        )
        i_out, v_out = [], []
        i_eng = Interpreter(output_fn=i_out.append)
        v_eng = MiraPGLVM(output_fn=v_out.append)
        i_eng.run_source(catch_src)
        v_eng.run_source(catch_src)
        self.assertEqual(i_out, ["[MISSION] M", "MISSION"])
        self.assertEqual(v_out, ["[MISSION] M", "MISSION"])
        self.assertEqual(i_eng.mission_log, ["START:M", "ABORT:M"])
        self.assertEqual(v_eng.mission_log, ["START:M", "ABORT:M"])

    def test_safety_rejects_bare_builtin_assignment_but_allows_shadowed(self):
        for label, bad_src in [
            ("bare_sum", "sum = 10\n"),
            ("aug_sum", "sum += 1\n"),
            ("fn_bare_sum", "fn f():\n    sum = 10\n"),
        ]:
            with self.subTest(bad=label):
                rep = StaticSafetyChecker(check_ram=False).check_source(bad_src)
                self.assertFalse(rep.passed)
                self.assertTrue(
                    any(i.code == "PYR-ERR-0003" and i.category == "CONST" for i in rep.issues),
                    f"Expected PYR-ERR-0003/CONST for {label}, got {rep.issues}",
                )

        good_cases = [
            ("top_shadow_sum", "let sum = 10\nsum = 20\nsum += 5\nprint(sum)\n", ["25"]),
            ("fn_shadow_len", "fn f():\n    let len = 1\n    len = 2\n    return len\nprint(f())\n", ["2"]),
        ]
        for label, good_src, expected in good_cases:
            with self.subTest(good=label):
                rep = StaticSafetyChecker(check_ram=False).check_source(good_src)
                self.assertTrue(rep.passed, f"{label} safety failed: {rep.issues}")
                i_out, v_out = [], []
                Interpreter(output_fn=i_out.append).run_source(good_src)
                MiraPGLVM(output_fn=v_out.append).run_source(good_src)
                self.assertEqual(i_out, expected)
                self.assertEqual(v_out, expected)


if __name__ == "__main__":
    unittest.main()
