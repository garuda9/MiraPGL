"""
MiraPGL Commercial v1.0 Acceptance & Regression Test Suite (R1)
Tests 5D physics/electrical/pressure units, uncertainty, language/stdlib,
VM parity & safety/linter/formatter/fixer, CLI/debugger/test-runner/LSP,
EnvironmentManager concurrency & ledger isolation, hardened HTTP Studio server,
VS Code extension & packaging, offline Rust verification gate, and 100% ID registry.
"""

import concurrent.futures
import glob
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from benchmarks.ai_first_shot_eval import validate_emitted_rust
from benchmarks.top20_programs import PROGRAMS as TOP20_PROGRAMS
from mirapgl import (
    BudgetError,
    DebugSession,
    EnvironmentManager,
    Interpreter,
    LSPServer,
    Lexer,
    MiraIOError,
    MiraPGLVM,
    RustCodegen,
    StaticSafetyChecker,
    UncertainValue,
    UnitError,
    VMUnsupported,
    fix_source,
    format_source,
    lint_source,
    run_tests,
)
from mirapgl.dry_check import run_dry_check
from mirapgl.id_mint import load_ledger
from mirapgl.spec_loader import clear_spec_cache, load_spec, spec_path
from mirapgl.step1_id_loader import load_step1_ids
from mirapgl.tokens import SYMBOL_TO_ID
import server.mirapgl_server as srv


def _run_both(code: str, *, sandbox_mode: bool = False, base_dir: str = "."):
    """Execute on both Interpreter and MiraPGLVM and assert identical output."""
    i_out = []
    Interpreter(output_fn=i_out.append, sandbox_mode=sandbox_mode, base_dir=base_dir).run_source(code)
    v_out = []
    MiraPGLVM(output_fn=v_out.append, sandbox_mode=sandbox_mode, base_dir=base_dir).run_source(code)
    assert i_out == v_out, f"Parity mismatch:\n  Interp: {i_out}\n  VM:     {v_out}"
    return i_out


def _run_cli(*args: str, cwd: str = ROOT_DIR) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, os.path.join(ROOT_DIR, "mirapgl.py"), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )


def _lsp_frame(msg: dict) -> bytes:
    body = json.dumps(msg).encode("utf-8")
    return f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body


def _lsp_decode_stream(raw: bytes) -> list:
    msgs = []
    pos = 0
    while pos < len(raw):
        hdr_end = raw.find(b"\r\n\r\n", pos)
        if hdr_end == -1:
            break
        hdr = raw[pos:hdr_end].decode("ascii")
        m = re.search(r"Content-Length:\s*(\d+)", hdr, re.I)
        if not m:
            break
        length = int(m.group(1))
        start = hdr_end + 4
        msgs.append(json.loads(raw[start : start + length].decode("utf-8")))
        pos = start + length
    return msgs


class TestCommercialUnitsAndUncertainty(unittest.TestCase):
    def test_5d_electrical_and_pressure_units(self):
        out = _run_both("""
let p = (24 V * 2.5 A).to("W")
let v = (2 A * 12 ohm).to("V")
let kpa = (1 bar).to("kPa")
let psi_pa = (14.696 psi).to("kPa")
let pa = (2 kPa).to("Pa")
print(p)
print(v)
print(round(kpa.value, 1))
print(round(psi_pa.value, 1))
print(round(pa.value, 0))
""")
        self.assertEqual(out, ["60 W", "24 V", "100.0", "101.3", "2000"])

    def test_define_unit_round_and_quantity_dict_hashability(self):
        out = _run_both("""
define_unit("league", 4828.032 m)
let d = quantity(2, "league")
print(round(d.to("km"), 2))
let r = round(10.567 m, 1)
print(r)
let table = {1 km: "one_k", 500 m: "half_k"}
print(table[1000 m])
print(table[0.5 km])
""")
        self.assertEqual(out, ["9.66 km", "10.6 m", "one_k", "half_k"])

    def test_uncertain_arithmetic_and_within(self):
        out = _run_both("""
let a = 10.0 m +- 0.5 m
let b = 5.0 m +- 0.25 m
let s = a + b
let d = a - b
let scaled = a * 2
let halved = a / 2
print(round(s.min, 2), round(s.max, 2))
print(round(d.min, 2), round(d.max, 2))
print(scaled.value, scaled.tol)
print(halved.value, halved.tol)
print(s.within(14 m, 16 m))
print(s.within(14.5 m, 15.5 m))
""")
        self.assertEqual(
            out,
            ["14.25 m 15.75 m", "4.25 m 5.75 m", "20 m 1 m", "5 m 0.25 m", "true", "false"],
        )
        u = UncertainValue(10.0, 2.0)
        self.assertTrue(u.within(8.0, 12.0))
        self.assertTrue(u.within(12.0))
        self.assertFalse(u.within(11.0))


class TestCommercialLanguageAndStdlib(unittest.TestCase):
    def test_contextual_keywords_valid_as_identifiers(self):
        out = _run_both("""
let test = 1
let use = 2
let struct = 3
let catch = 4
let finally = 5
print(test + use + struct + catch + finally)
""")
        self.assertEqual(out, ["15"])

    def test_structs_lambdas_fstrings_slicing(self):
        out = _run_both("""
struct Payload:
    name: str
    mass: kg = 100 kg

let p = Payload(name="Rover")
p.mass += 25 kg
let f1 = fn(x): x * 2
let f2 = (x, y) => x + y
let d = {"k": 42}
let nums = [10, 20, 30, 40, 50]
let x = 3.14159
print(p.name, p.mass)
print(f1(6), f2(3, 4))
print(f"{x:.2f} {{ok}} {d['k']}")
print(nums[1:4], nums[-2:], nums[-1])
""")
        self.assertEqual(
            out,
            ["Rover 125 kg", "12 7", "3.14 {ok} 42", "[20, 30, 40] [40, 50] 50"],
        )

    def test_try_catch_finally_and_budget_error_not_caught(self):
        out = _run_both("""
let log = []
try:
    let x = 1 / 0
catch err:
    append(log, err.category)
finally:
    append(log, "DONE")
print(log)
""")
        self.assertEqual(out, ["['MATH', 'DONE']"])

        budget_code = """
try:
    budget steps=5:
        let i = 0
        while i < 50:
            i += 1
catch err:
    print("MUST_NOT_CATCH")
"""
        with self.assertRaises(BudgetError):
            Interpreter(output_fn=lambda _: None).run_source(budget_code)
        with self.assertRaises(BudgetError):
            MiraPGLVM(output_fn=lambda _: None).run_source(budget_code)

    def test_builtin_packages_and_deterministic_rng(self):
        out = _run_both("""
use astro
use dtn-bpv7 as dtn
use tensor
use web
use crypto
set_seed(12345)
let r1 = rand()
let b = dtn.create_bundle({"ok": true}, "earth", 10, 1 hr)
let resp = web.ok({"dot": tensor.dot([1, 2], [3, 4])})
let env = crypto.sign_envelope({"r": r1}, "k")
print(astro.MARS_G)
print(dtn.validate_bundle(b))
print(resp["status"], resp["body"]["dot"])
print(crypto.verify_envelope(env, "k"))
""")
        self.assertEqual(out, ["3.72 m/s2", "true", "200 11", "true"])

    def test_file_io_allowed_normally_and_blocked_in_sandbox(self):
        tmp = tempfile.mkdtemp(prefix="mirapgl_io_")
        try:
            code = """
write_file("hello.txt", "mars-142")
print(file_exists("hello.txt"))
print(read_file("hello.txt"))
"""
            out = _run_both(code, sandbox_mode=False, base_dir=tmp)
            self.assertEqual(out, ["true", "mars-142"])

            with self.assertRaises(MiraIOError):
                Interpreter(output_fn=lambda _: None, sandbox_mode=True, base_dir=tmp).run_source(code)
            with self.assertRaises(MiraIOError):
                MiraPGLVM(output_fn=lambda _: None, sandbox_mode=True, base_dir=tmp).run_source(code)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestCommercialVMVerifierFormatterFixer(unittest.TestCase):
    def test_top20_all_20_pass_safety_interp_vm(self):
        self.assertEqual(len(TOP20_PROGRAMS), 20)
        for name, code in TOP20_PROGRAMS:
            with self.subTest(program=name):
                srep = StaticSafetyChecker(check_ram=False).check_source(code)
                self.assertTrue(srep.passed, f"{name} safety failed: {srep.issues}")
                i_out = []
                Interpreter(output_fn=i_out.append).run_source(code)
                v_out = []
                try:
                    MiraPGLVM(output_fn=v_out.append).run_source(code)
                except VMUnsupported as exc:
                    self.fail(f"{name} fell back to VMUnsupported: {exc}")
                self.assertEqual(i_out, v_out, f"{name} VM vs Interp mismatch")

    def test_vm_return_inside_for_and_const_enforcement(self):
        out = _run_both("""
fn find_first_gt(items, thresh):
    for x in items:
        if x > thresh:
            return x
    return -1

print(find_first_gt([1, 5, 9, 12], 6) + find_first_gt([1, 2], 9))
""")
        self.assertEqual(out, ["8"])

        const_code = """
const LIMIT = 10
let LIMIT = 20
"""
        for engine_cls in (Interpreter, MiraPGLVM):
            with self.assertRaises(Exception):
                engine_cls(output_fn=lambda _: None).run_source(const_code)

    def test_flow_sensitive_typed_annotations_and_flight_mode(self):
        bad_typed = """
fn vel(d: m, t: s) -> m/s:
    return d / t

let bad = vel(10 s, 2 s)
"""
        rep = StaticSafetyChecker(check_ram=False).check_source(bad_typed)
        self.assertFalse(rep.passed)

        nested = """
for i in range(3):
    for j in range(3):
        print(i + j)
"""
        rep_ok = StaticSafetyChecker(check_ram=False, allow_nested_loops=True).check_source(nested)
        self.assertTrue(rep_ok.passed)
        rep_flight = StaticSafetyChecker(check_ram=False, allow_nested_loops=False).check_source(nested)
        self.assertFalse(rep_flight.passed)
        self.assertTrue(any(i.code == "PYR-ERR-0006" for i in rep_flight.issues))

    def test_linter_formatter_and_fixer(self):
        lint_rep = lint_source("""
let unused_var = 10
let x = 1.5
if x == 1.5:
    print(x)
fn f():
    return 1
    print("dead")
""")
        msgs = "\n".join(i.message for i in lint_rep.issues)
        self.assertIn("unused_var", msgs)
        self.assertIn("float_equality", msgs)
        self.assertIn("unreachable_code", msgs)

        raw = "let   x=1+2\nlet y = 10 m / 2 s\nbudget energy=10 Wh, steps=5:\n    spend(1 Wh)\n"
        f1 = format_source(raw)
        f2 = format_source(f1)
        self.assertEqual(f1, f2)
        self.assertIn("let x = 1 + 2", f1)
        self.assertIn("energy=10 Wh", f1)

        ex_files = sorted(glob.glob(os.path.join(ROOT_DIR, "examples", "*.mj")))
        self.assertGreaterEqual(len(ex_files), 10)
        for path in ex_files:
            with self.subTest(example=os.path.basename(path)):
                p = _run_cli("fmt", "--check", path)
                self.assertEqual(p.returncode, 0, f"fmt --check failed for {path}: {p.stdout}{p.stderr}")

        fixed = fix_source("def add(a, b):\n    if a === 1 && True:\n        return None;\n")
        self.assertIn("fn add(a, b):", fixed)
        self.assertIn("a == 1 and true:", fixed)
        self.assertIn("return none", fixed)


class TestCommercialToolingPlatformAndIDs(unittest.TestCase):
    def test_cli_help_json_lint_fix_test_debug_aispec(self):
        tmp = tempfile.mkdtemp(prefix="mirapgl_cli_")
        try:
            self.assertEqual(_run_cli("--help").returncode, 0)
            p_ver = _run_cli("version", "--json")
            self.assertEqual(p_ver.returncode, 0)
            self.assertIn("mirapgl-lang", json.loads(p_ver.stdout))

            p_spec = _run_cli("ai-spec", "--json")
            self.assertEqual(p_spec.returncode, 0)
            self.assertIn("generation_rules", json.loads(p_spec.stdout))

            sample = os.path.join(tmp, "sample_test.mj")
            with open(sample, "w", encoding="utf-8") as f:
                f.write('let unused = 1\nlet x = 2 + 3\nprint(x)\ntest "adds":\n    require x == 5, "ok"\n')

            p_lint = _run_cli("lint", sample, "--json")
            self.assertEqual(p_lint.returncode, 0)
            self.assertTrue(json.loads(p_lint.stdout)["passed"])

            p_test = _run_cli("test", sample, "--json")
            self.assertEqual(p_test.returncode, 0)
            self.assertEqual(json.loads(p_test.stdout)["passed_count"], 1)

            slip = os.path.join(tmp, "slip.mj")
            with open(slip, "w", encoding="utf-8") as f:
                f.write("def ok():\n    return True;\n")
            p_fix = _run_cli("fix", slip, "--write", "--json")
            self.assertEqual(p_fix.returncode, 0)
            self.assertTrue(json.loads(p_fix.stdout)["written"])

            for eng in ("interpreter", "vm"):
                p_dbg = _run_cli("debug", sample, "--trace", "--break", "2", "--engine", eng, "--json")
                self.assertEqual(p_dbg.returncode, 0)
                d = json.loads(p_dbg.stdout)
                self.assertTrue(d["passed"])
                self.assertGreater(d["steps"], 0)
                self.assertGreaterEqual(len(d["breakpoint_hits"]), 1)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_debugger_api_and_test_runner_api(self):
        src = "let a = 2\nlet b = a + 3\nprint(b)\n"
        for eng in ("interpreter", "vm"):
            rep = DebugSession(src, breakpoints=[2], engine=eng, interactive=False).run()
            self.assertTrue(rep.passed)
            self.assertEqual(rep.output, ["5"])
            self.assertTrue(any(h.line == 2 for h in rep.breakpoint_hits))

        tmp = tempfile.mkdtemp(prefix="mirapgl_tr_")
        try:
            tf = os.path.join(tmp, "unit_test.mj")
            with open(tf, "w", encoding="utf-8") as f:
                f.write('test "pass_case":\n    require 2 + 2 == 4, "math"\n')
            trep = run_tests(tf)
            self.assertTrue(trep.passed)
            self.assertEqual(trep.passed_count, 1)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_lsp_jsonrpc_roundtrip(self):
        uri = "file:///test_rover.mj"
        bad_doc = "let x = 10 m + 5 s\n"
        good_doc = "let   x=10 m\nprint(read(tmr(x, \"b\")))\n"
        payload = b"".join([
            _lsp_frame({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            _lsp_frame({"jsonrpc": "2.0", "method": "initialized", "params": {}}),
            _lsp_frame({
                "jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {"textDocument": {"uri": uri, "languageId": "mirapgl", "version": 1, "text": bad_doc}},
            }),
            _lsp_frame({
                "jsonrpc": "2.0",
                "method": "textDocument/didChange",
                "params": {"textDocument": {"uri": uri, "version": 2}, "contentChanges": [{"text": good_doc}]},
            }),
            _lsp_frame({
                "jsonrpc": "2.0",
                "id": 2,
                "method": "textDocument/hover",
                "params": {"textDocument": {"uri": uri}, "position": {"line": 1, "character": 6}},
            }),
            _lsp_frame({"jsonrpc": "2.0", "id": 3, "method": "textDocument/completion", "params": {}}),
            _lsp_frame({
                "jsonrpc": "2.0",
                "id": 4,
                "method": "textDocument/formatting",
                "params": {"textDocument": {"uri": uri}},
            }),
            _lsp_frame({"jsonrpc": "2.0", "id": 5, "method": "shutdown", "params": None}),
            _lsp_frame({"jsonrpc": "2.0", "method": "exit", "params": None}),
        ])
        out_buf = io.BytesIO()
        srv_lsp = LSPServer(in_stream=io.BytesIO(payload), out_stream=out_buf)
        ec = srv_lsp.serve()
        self.assertEqual(ec, 0)
        msgs = _lsp_decode_stream(out_buf.getvalue())
        by_id = {m["id"]: m for m in msgs if "id" in m}
        diags = [m for m in msgs if m.get("method") == "textDocument/publishDiagnostics"]
        self.assertIn("capabilities", by_id[1]["result"])
        self.assertGreaterEqual(len(diags), 2)
        self.assertGreater(len(diags[0]["params"]["diagnostics"]), 0)
        self.assertIsNotNone(by_id[2]["result"])
        self.assertGreater(len(by_id[3]["result"]["items"]), 50)
        self.assertGreater(len(by_id[4]["result"]), 0)

    def test_environment_ledger_isolation_concurrency_and_sandbox(self):
        ledger_path = os.path.join(ROOT_DIR, "spec", "id_ledger.jsonl")
        with open(ledger_path, "rb") as f:
            before_sha = hashlib.sha256(f.read()).hexdigest()

        tmp = tempfile.mkdtemp(prefix="mirapgl_env_r1_")
        try:
            env = EnvironmentManager(root_dir=tmp)
            bad = env.submit_candidate("let x = (", source_name="bad.mj")
            self.assertEqual(bad.status, "REJECTED")

            io_cand = env.submit_candidate('write_file("x.txt", "1")', source_name="io.mj")
            self.assertEqual(io_cand.status, "REJECTED")

            def _submit(i: int):
                return env.submit_candidate(f'print("v{i}")', source_name=f"c{i}.mj", author="worker")

            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                bundles = list(pool.map(_submit, range(4)))
            self.assertEqual(len({b.version for b in bundles}), 4)
            for b in sorted(bundles, key=lambda x: x.version):
                env.promote(b.bundle_id)
            rb = env.rollback()
            self.assertLess(rb["version"], 4)
            b5 = env.submit_candidate('print("v5")', source_name="c5.mj", author="worker")
            env.promote(b5.bundle_id)
            self.assertEqual(env.run_live(), ["v5"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

        with open(ledger_path, "rb") as f:
            after_sha = hashlib.sha256(f.read()).hexdigest()
        self.assertEqual(before_sha, after_sha, "Temp EnvironmentManager mutated repo spec/id_ledger.jsonl!")

    def test_http_studio_server_endpoints_and_ui_ids(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.MiraPGLServerHandler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ai-spec", timeout=5) as r:
                self.assertEqual(r.status, 200)
                self.assertIn("generation_rules", json.loads(r.read().decode("utf-8")))

            for path, payload in [
                ("/api/lint", {"code": "let unused = 1\nprint(2)"}),
                ("/api/test", {"code": 'test "t":\n    require 1 + 1 == 2, "ok"'}),
                ("/api/trace", {"code": "let x = 2\nprint(x * 3)"}),
                ("/api/vm", {"code": "let x = 4\nprint(x ** 2)"}),
                ("/api/check", {"code": "let x = 10 m\nprint(x)"}),
                ("/api/simulate", {"code": "let x = 10 m\nprint(x)", "steps": 500}),
            ]:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}{path}",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    body = json.loads(r.read().decode("utf-8"))
                    self.assertTrue(body.get("passed"), f"{path} failed: {body}")
        finally:
            httpd.shutdown()
            httpd.server_close()

        reg = load_spec("registry.json")
        self.assertGreaterEqual(len(reg.get("ui_toolbar", {})), 26)
        self.assertGreaterEqual(len(reg.get("api", {})), 19)

    def test_vscode_extension_spec_loader_and_pyproject(self):
        node = shutil.which("node")
        if node:
            ext_js = os.path.join(ROOT_DIR, "editors", "vscode", "extension.js")
            proc = subprocess.run([node, "--check", ext_js], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)

        clear_spec_cache()
        self.assertTrue(os.path.isfile(spec_path("units.json")))
        self.assertIn("units", load_spec("units.json"))

        with open(os.path.join(ROOT_DIR, "pyproject.toml"), "r", encoding="utf-8") as f:
            pyproj = f.read()
        self.assertIn('mirapgl = "mirapgl.cli:main"', pyproj)

    def test_offline_rust_verification_gate(self):
        for name, code in TOP20_PROGRAMS:
            with self.subTest(rust_top20=name):
                rs = RustCodegen().emit_program(code)
                validate_emitted_rust(rs, name)

        # Simulate native/mirapgl-rs/build.rs parsing against 5D spec/units.json & spec/versions.json
        units_data = load_spec("units.json")
        versions_data = load_spec("versions.json")
        self.assertIn("mirapgl-lang", versions_data)
        self.assertIn("native-bin", versions_data)
        for uname, uval in units_data["units"].items():
            self.assertEqual(len(uval), 3, f"Unit {uname} invalid format")
            self.assertEqual(len(uval[1]), 5, f"Unit {uname} must have 5D vector")
        for alias, target in units_data["aliases"].items():
            self.assertIn(target, units_data["units"], f"Alias {alias} -> unknown {target}")

        main_rs_path = os.path.join(ROOT_DIR, "native", "mirapgl-rs", "src", "main.rs")
        with open(main_rs_path, "r", encoding="utf-8") as f:
            main_rs = f.read()
        self.assertIn("generated_spec.rs", main_rs)
        self.assertNotIn('"kilometers" => "km"', main_rs)
        # Validate balanced delimiters in main.rs as well
        from benchmarks.ai_first_shot_eval import _strip_rust_strings_and_comments

        stripped = _strip_rust_strings_and_comments(main_rs)
        self.assertEqual(stripped.count("{"), stripped.count("}"))
        self.assertEqual(stripped.count("("), stripped.count(")"))
        self.assertEqual(stripped.count("["), stripped.count("]"))

    def test_100_percent_id_registry_and_dry_check(self):
        issues = run_dry_check(ROOT_DIR)
        self.assertEqual(issues, [], f"dry_check reported issues: {issues}")

        required_toks = (
            "break", "continue", "try", "catch", "finally", "use", "struct",
            "test", "**", "//", "+=", "-=", "*=", "/=", "=>", "->", "+-",
        )
        for sym in required_toks:
            self.assertIn(sym, SYMBOL_TO_ID, f"Missing SYMBOL_TO_ID for {sym!r}")
            self.assertIsNotNone(SYMBOL_TO_ID[sym])

        toks = Lexer("break\ncontinue\ntry:\n    let x = 1\n    x += 2 ** 3 // 2\n").tokenize()
        tagged = {t.value: t.registry_id for t in toks if isinstance(t.value, str)}
        for sym in ("break", "continue", "try", "let", "+=", "**", "//"):
            self.assertIsNotNone(tagged.get(sym), f"Token {sym!r} missing registry_id")

        stream = load_step1_ids("try:\n    x += 2 ** 3 // 2\n")
        self.assertGreater(stream.id_hits, 0)
        joined = "\n".join(line for _, line in stream.id_lines)
        self.assertIn("PYR-KW-", joined)
        self.assertIn("PYR-OP-", joined)

        reg = load_spec("registry.json")
        ledger = load_ledger(ROOT_DIR)
        for cat, mapping in reg.items():
            if not isinstance(mapping, dict):
                continue
            for short_id, label in mapping.items():
                key = f"{cat}::{short_id}::{label}"
                self.assertIn(key, ledger, f"Missing from id_ledger.jsonl: {key}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
