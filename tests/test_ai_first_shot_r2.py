"""
MiraPGL First-Shot Zero-Error AI & Zero-Traceback Acceptance Suite (R2)
Verifies:
  1. 28/28 AI first-shot engineering tasks (benchmarks/ai_first_shot_eval.py)
  2. LLM-Idiom Compatibility Suite across Safety, Interpreter, VM, and RustCodegen
  3. Exhaustive Invalid-Input & Zero-Traceback Matrix across CLI, HTTP Server,
     Interpreter, VM, and EnvironmentManager.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from benchmarks.ai_first_shot_eval import run_eval, validate_emitted_rust
from mirapgl import (
    EnvironmentManager,
    Interpreter,
    MiraPGLError,
    MiraPGLVM,
    RustCodegen,
    StaticSafetyChecker,
    VMUnsupported,
)
import server.mirapgl_server as srv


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


def _raw_http_post(host: str, port: int, path: str, headers: dict, body: bytes) -> tuple:
    lines = [f"POST {path} HTTP/1.1", f"Host: {host}:{port}", "Connection: close"]
    for k, v in headers.items():
        lines.append(f"{k}: {v}")
    raw_req = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii") + body
    with socket.create_connection((host, port), timeout=5) as sock:
        sock.sendall(raw_req)
        chunks = []
        while True:
            data = sock.recv(4096)
            if not data:
                break
            chunks.append(data)
    resp = b"".join(chunks)
    hdr_end = resp.find(b"\r\n\r\n")
    status_line = resp[: resp.find(b"\r\n")].decode("ascii", errors="replace")
    status_code = int(status_line.split()[1])
    resp_body = resp[hdr_end + 4 :].decode("utf-8", errors="replace") if hdr_end != -1 else ""
    return status_code, resp_body


class TestAIFirstShotR2(unittest.TestCase):
    def test_28_task_eval_suite_passes_100_percent(self):
        self.assertEqual(run_eval(), 0)

    def test_llm_idiom_compatibility_across_all_4_engines(self):
        idioms = [
            (
                "else_if_and_not_in_and_compound",
                """
let xs = [1, 3, 5,]
let acc = 10
acc += 4
acc -= 2
acc *= 3
acc /= 2
let tag = ""
if 2 in xs:
    tag = "found"
else if 4 not in xs:
    tag = "missing"
else:
    tag = "other"
print(acc, tag)
""",
                ["18.0 missing"],
            ),
            (
                "pow_floordiv_break_continue",
                """
let sum_odd = 0
for i in range(1, 10,):
    if i % 2 == 0:
        continue
    if i > 7:
        break
    sum_odd += i
print(2 ** 3 ** 2, 17 // 5, sum_odd)
""",
                ["512 3 16"],
            ),
            (
                "fstring_neg_slice_trailing_commas_typed_fn",
                """
fn scale_sum(
    vals: list,
    factor: int,
) -> float:
    let tail = vals[-2:]
    let total = 0.0
    for v in tail:
        total += v * factor
    return total

let res = scale_sum([1, 2, 3, 4,], 2,)
let cfg = {"mode": "flight",}
print(f"{cfg['mode']}:{res:.2f}")
""",
                ["flight:14.00"],
            ),
            (
                "nested_loops_try_catch_finally_use_struct_lambda",
                """
use tensor

struct Acc:
    total: int = 0

let state = Acc()
let grid = [[1, 2], [3, 4]]
for row in grid:
    for cell in row:
        state.total += cell

let bump = (x) => x + 1
let err_msg = ""
try:
    fail "recovered_fault"
catch e:
    err_msg = e.category
finally:
    state.total = bump(state.total)

print(state.total, tensor.dot([1, 2], [3, 4]), err_msg)
""",
                ["11 11 MISSION"],
            ),
        ]

        for name, code, expected in idioms:
            with self.subTest(idiom=name):
                srep = StaticSafetyChecker(check_ram=False).check_source(code)
                self.assertTrue(srep.passed, f"{name} safety failed: {srep.issues}")

                i_out = []
                Interpreter(output_fn=i_out.append).run_source(code)
                self.assertEqual(i_out, expected)

                v_out = []
                try:
                    MiraPGLVM(output_fn=v_out.append).run_source(code)
                except VMUnsupported as exc:
                    self.fail(f"{name} VM fallback: {exc}")
                self.assertEqual(v_out, expected)

                rs = RustCodegen().emit_program(code)
                validate_emitted_rust(rs, name)


class TestZeroTracebackMatrix(unittest.TestCase):
    def test_cli_invalid_inputs_never_emit_traceback(self):
        tmp = tempfile.mkdtemp(prefix="mirapgl_cli_bad_")
        try:
            bad_syntax = os.path.join(tmp, "bad_syntax.mj")
            with open(bad_syntax, "w", encoding="utf-8") as f:
                f.write("let x = (\n")
            div_zero = os.path.join(tmp, "div_zero.mj")
            with open(div_zero, "w", encoding="utf-8") as f:
                f.write("print(10 / 0)\n")

            cases = [
                ("run", os.path.join(tmp, "nonexistent.mj")),
                ("--bad-flag",),
                ("check", "--skip-ram-check"),
                ("fmt", "--check"),
                ("sandbox", div_zero, "--steps", "abc"),
                ("check", bad_syntax),
                ("run", bad_syntax),
                ("run", div_zero),
                ("vm", div_zero),
            ]
            for argv in cases:
                with self.subTest(argv=argv):
                    proc = _run_cli(*argv)
                    self.assertNotEqual(proc.returncode, 0)
                    combined = proc.stdout + "\n" + proc.stderr
                    self.assertNotIn("Traceback (most recent call last)", combined)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_http_server_invalid_inputs_no_500_no_tracebacks(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.MiraPGLServerHandler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            # 1. Missing Content-Length -> 400
            sc, body = _raw_http_post("127.0.0.1", port, "/api/check", {"Content-Type": "application/json"}, b"{}")
            self.assertEqual(sc, 400)
            self.assertNotIn("Traceback", body)

            # 2. Negative Content-Length -> 400
            sc, body = _raw_http_post("127.0.0.1", port, "/api/check", {"Content-Length": "-5"}, b"")
            self.assertEqual(sc, 400)
            self.assertNotIn("Traceback", body)

            # 3. > 2MB Content-Length -> 413
            sc, body = _raw_http_post(
                "127.0.0.1",
                port,
                "/api/check",
                {"Content-Length": str(3 * 1024 * 1024)},
                b"{}",
            )
            self.assertEqual(sc, 413)
            self.assertNotIn("Traceback", body)

            # 4. Bad JSON, bad steps, LexerError, sandboxed ffi_call/read_file/import "../x"
            post_cases = [
                ("/api/check", b"{bad json", (400,)),
                ("/api/simulate", json.dumps({"code": "print(1)", "steps": "abc"}).encode(), (400,)),
                ("/api/simulate", json.dumps({"code": "print(1)", "steps": -5}).encode(), (400,)),
                ("/api/check", json.dumps({"code": "let x = @@@"}).encode(), (200,)),
                ("/api/vm", json.dumps({"code": "let x = @@@"}).encode(), (200,)),
                ("/api/simulate", json.dumps({"code": 'ffi_call("os", "getcwd")'}).encode(), (200,)),
                ("/api/simulate", json.dumps({"code": 'read_file("mirapgl.py")'}).encode(), (200,)),
                ("/api/simulate", json.dumps({"code": 'import "../secret.mj" as s'}).encode(), (200,)),
                ("/api/vm", json.dumps({"code": 'read_file("mirapgl.py")'}).encode(), (200,)),
            ]
            for path, raw_body, allowed_statuses in post_cases:
                with self.subTest(path=path, body=raw_body[:40]):
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}{path}",
                        data=raw_body,
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    try:
                        with urllib.request.urlopen(req, timeout=5) as r:
                            sc = r.status
                            txt = r.read().decode("utf-8")
                    except urllib.error.HTTPError as he:
                        sc = he.code
                        txt = he.read().decode("utf-8")
                        he.close()
                    self.assertNotEqual(sc, 500, f"HTTP 500 on {path}: {txt}")
                    self.assertIn(sc, allowed_statuses)
                    self.assertNotIn("Traceback (most recent call last)", txt)
                    if sc == 200:
                        data = json.loads(txt)
                        self.assertFalse(data.get("passed", True), f"Expected passed=False for {raw_body!r}")
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_runtime_invalid_inputs_raise_structured_mirapgl_error_only(self):
        bad_programs = [
            ("div_zero", "print(10 / 0)"),
            ("mod_zero", "print(10 % 0)"),
            ("floordiv_zero", "print(10 // 0)"),
            ("qty_div_zero", "print(10 m / 0)"),
            ("uncertain_div_zero_straddle", "let u = -1 +- 2\nprint(10 / u)"),
            ("oob_index", "let a = [1]\nprint(a[9])"),
            ("missing_dict_key", 'let d = {}\nprint(d["k"])'),
            ("unhashable_list_key", 'let d = {[1, 2]: "x"}\nprint(d)'),
            ("bad_json_decode", 'print(json_decode("{bad"))'),
            ("sqrt_negative", "print(math_sqrt(-1))"),
            ("const_reassign", "const X = 1\nX = 2"),
        ]
        for label, code in bad_programs:
            for engine_cls in (Interpreter, MiraPGLVM):
                with self.subTest(label=label, engine=engine_cls.__name__):
                    with self.assertRaises(MiraPGLError):
                        engine_cls(output_fn=lambda _: None).run_source(code)

    def test_environment_inbox_rejects_bad_utf8_and_syntax_cleanly(self):
        tmp = tempfile.mkdtemp(prefix="mirapgl_env_bad_")
        try:
            env = EnvironmentManager(root_dir=tmp)
            bad_utf8 = os.path.join(env.sandbox_inbox, "01_bad_utf8.mj")
            bad_syn = os.path.join(env.sandbox_inbox, "02_bad_syntax.mj")
            with open(bad_utf8, "wb") as f:
                f.write(b"\xff\xfe\x00invalid")
            with open(bad_syn, "w", encoding="utf-8") as f:
                f.write("let x = (\n")

            results = env.process_inbox_once(auto_promote=True, author="bad-bot")
            self.assertEqual(len(results), 2)
            self.assertTrue(all(b.status == "REJECTED" for b in results))
            self.assertIsNone(env.live_status())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
