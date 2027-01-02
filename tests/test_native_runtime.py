"""
Native runtime tests: CLI semantics, sandbox limits, JSON daemon, C-ABI client
and the experimental network builtins, run against a real built binary.

Skipped when `cargo build --release --manifest-path native/mirapgl-rs/Cargo.toml`
has not been run. CI runs this file again after the native build step.
"""

import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "native" / "clients" / "python"))

from mirapgl import Interpreter, MiraPGLVM  # noqa: E402

RELEASE = ROOT / "native" / "mirapgl-rs" / "target" / "release"
BINARY = RELEASE / ("mirapgl.exe" if os.name == "nt" else "mirapgl")
LIBRARY = RELEASE / {"win32": "mirapgl_native.dll", "darwin": "libmirapgl_native.dylib"}.get(
    sys.platform, "libmirapgl_native.so"
)


def run_native(source, env=None):
    """Run source with the native CLI; returns (exit_code, stdout_lines, stderr)."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "program.mj"
        path.write_text(source, encoding="utf-8", newline="\n")
        proc = subprocess.run(
            [str(BINARY), str(path)], capture_output=True, timeout=60, env={**os.environ, **(env or {})}
        )
    return proc.returncode, proc.stdout.decode("utf-8").splitlines(), proc.stderr.decode("utf-8")


@unittest.skipUnless(BINARY.exists(), "native binary not built")
class TestNativeSemantics(unittest.TestCase):
    def assert_all_engines(self, source, expected):
        for engine in (Interpreter, MiraPGLVM):
            out = []
            engine(output_fn=out.append).run_source(source)
            self.assertEqual(out, expected, f"{engine.__name__}: {source}")
        code, lines, err = run_native(source)
        self.assertEqual((code, lines), (0, expected), f"native: {source}\n{err}")

    def test_integer_floor_division_and_modulo(self):
        for a in (7, -7, 6, -6, 0):
            for b in (2, -2, 3, -3):
                self.assert_all_engines(f"print({a} // ({b}), {a} % ({b}))", [f"{a // b} {a % b}"])

    def test_float_modulo_and_floor(self):
        self.assert_all_engines(
            "print(-7.5 // 2, -7.5 % 2, 7.5 % -2, -7 % 2.0)", ["-4.0 0.5 -0.5 1.0"]
        )

    def test_zero_modulo_takes_the_divisor_sign(self):
        self.assert_all_engines(
            "print(0 % -2.5, 2.5 % -2.5, -2.5 % 2.5, 0.0 % 2.5)", ["-0.0 -0.0 0.0 0.0"]
        )

    def test_float_power_keeps_full_precision(self):
        # Evaluation runs on its own thread, which must not lower `pow` precision.
        self.assert_all_engines("print(2.5 ** 2.5, 2.5 ** -2.5)", [f"{2.5 ** 2.5} {2.5 ** -2.5}"])

    def test_quantity_floor_division_keeps_its_unit(self):
        self.assert_all_engines("print(7 km // 2, 7.5 km // 2.0, 7 km // 2 km)", ["3 km 3 km 3"])

    def test_unary_minus(self):
        for source, expected in {
            "print(-2 ** 2)": "-4",
            "print(2 ** -1)": "0.5",
            "print(-10 degC)": "-10 degC",
            "print(-10 degC < 0 degC)": "true",
            'print(-5 m.to("cm"))': "-500 cm",
            "print(3 - -4)": "7",
        }.items():
            self.assert_all_engines(source, [expected])

    def test_offset_unit_tolerance(self):
        self.assert_all_engines("let t = uncertain(20 degC, 1 degC)\nprint(t.min, t.max)", ["19 degC 21 degC"])

    def test_result_values(self):
        self.assert_all_engines(
            'let good = ok(5)\nlet bad = err("no")\n'
            "print(good.is_ok, good.is_err, good.value, good.error, good.unwrap_or(0))\n"
            "print(bad.is_ok, bad.is_err, bad.value, bad.error, bad.unwrap_or(0))\n"
            "print(good)\nprint(bad)\nprint(good == ok(5), good == bad)\n"
            "print(json_encode(good))\nprint(json_encode(bad))",
            [
                "true false 5 none 5", "false true none no 0", "ok(5)", "err('no')", "true false",
                '{"ok": true, "value": 5}', '{"ok": false, "error": "no"}',
            ],
        )

    def test_collection_and_string_builtins(self):
        self.assert_all_engines(
            'let d = {"a": 1}\nprint(len(merge(d, {"b": 2})), get(d, "a"), get(d, "z"), get(d, "z", 9))\n'
            "let xs = [3, 1, 2]\ninsert(xs, 1, 7)\nprint(xs)\nprint(remove_at(xs, 0))\nprint(xs)\n"
            'print(index_of(xs, 2), index_of(xs, 99), first(xs), last("héy"))\n'
            "print(flatten([[1], [2, 3], 4]), chunk([1, 2, 3], 2))\n"
            'print(count([1, 1, 2], 1), find("héllo", "l"), count_sub("aaaa", "aa"))\n'
            'print(repeat("ab", 3), pad_left("7", 3, "0"), pad_left("abc", 2), char_at("héy", 1))',
            [
                "2 1 none 9", "[3, 7, 1, 2]", "3", "[7, 1, 2]", "2 -1 7 y",
                "[1, 2, 3, 4] [[1, 2], [3]]", "2 2 2", "ababab 007 abc é",
            ],
        )

    def test_json_decode_unicode(self):
        source = 'let d = json_decode(read_file("in.json"))\nprint(d.a)\n'
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "in.json").write_bytes('{"a": "café \\u00e9 \\ud83d\\ude00 \\/"}'.encode("utf-8"))
            Path(tmp, "p.mj").write_text(source, encoding="utf-8")
            proc = subprocess.run([str(BINARY), "p.mj"], cwd=tmp, capture_output=True, timeout=60)
        self.assertEqual(proc.stdout.decode("utf-8").strip(), "café é 😀 /")

    def test_hostile_nesting_is_an_error_not_a_crash(self):
        for source in (
            "print(" + "(" * 50_000 + "1" + ")" * 50_000 + ")",
            "print(" + "-" * 50_000 + "x)",
            "print(" + "not " * 50_000 + "true)",
        ):
            code, _, err = run_native(source)
            self.assertEqual(code, 1)
            self.assertIn("nesting exceeds", err)

    def test_long_operator_chain(self):
        code, lines, _ = run_native("print(" + "+".join(["1"] * 20_000) + ")")
        self.assertEqual((code, lines), (0, ["20000"]))

    def test_huge_range_is_rejected(self):
        code, _, err = run_native("let xs = range(1000000000000)")
        self.assertEqual(code, 1)
        self.assertIn("BudgetError", err)


@unittest.skipUnless(BINARY.exists(), "native binary not built")
class TestNativeDaemon(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proc = subprocess.Popen(
            [str(BINARY), "serve", "--host", "127.0.0.1", "--port", "0"], stdout=subprocess.PIPE
        )
        cls.addr = json.loads(cls.proc.stdout.readline())["addr"]
        cls.audit = []
        cls.reader = threading.Thread(target=lambda: cls.audit.extend(cls.proc.stdout), daemon=True)
        cls.reader.start()

    @classmethod
    def tearDownClass(cls):
        cls.proc.kill()
        cls.proc.wait()
        cls.reader.join(5)
        cls.proc.stdout.close()

    def request(self, path, data=None, method=None):
        req = urllib.request.Request(f"http://{self.addr}{path}", data=data, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                return res.status, res.read().decode("utf-8")
        except urllib.error.HTTPError as err:
            with err:
                return err.code, err.read().decode("utf-8")

    def evaluate(self, **body):
        status, text = self.request("/v1/evaluate", json.dumps(body).encode("utf-8"))
        return status, json.loads(text)

    def test_health_and_metrics(self):
        self.evaluate(source="print(1)")
        status, text = self.request("/health")
        self.assertEqual((status, json.loads(text)["status"]), (200, "ok"))
        status, text = self.request("/metrics")
        self.assertEqual(status, 200)
        self.assertIn('mirapgl_evaluate_latency_ms_bucket{le="+Inf"}', text)

    def test_evaluate_with_unicode_source(self):
        status, body = self.evaluate(source='print("₹ café")\nprint(6 * 7)')
        self.assertEqual((status, body["passed"], body["output"]), (200, True, ["₹ café", "42"]))

    def test_request_is_bound_as_data_not_code(self):
        hostile = {"qty": 3, "name": '"); print("injected'}
        status, body = self.evaluate(source="print(__req.qty * 2)\nprint(__req.name)", req=hostile)
        self.assertEqual((status, body["output"]), (200, ["6", hostile["name"]]))

    def test_rejects_bad_requests(self):
        for data, expected in (
            (b"{not json", 400),
            (b"\xff\xfe", 400),
            (b"[1]", 422),
            (b"{}", 422),
            (b'{"source": 5}', 422),
            (b"[" * 60_000, 400),
            (b'{"source": "' + b"x" * 70_000 + b'"}', 413),
        ):
            with self.subTest(data=data[:20]):
                self.assertEqual(self.request("/v1/evaluate", data)[0], expected)
        self.assertEqual(self.request("/nope")[0], 404)
        self.assertEqual(self.request("/v1/evaluate")[0], 405)

    def test_hostile_programs_are_bounded(self):
        deep_call = "fn f(n):\n    return f(n + 1)\nprint(f(0))"
        for source in (
            "while true:\n    let x = 1",
            "budget steps=999999999:\n    while true:\n        let x = 1",
            "let xs = range(9000000)",
            "print(" + "(" * 30_000,
            deep_call,
        ):
            with self.subTest(source=source[:40]):
                status, body = self.evaluate(source=source)
                self.assertEqual((status, body["passed"]), (200, False))
        self.assertEqual(self.request("/health")[0], 200)

    def test_sandbox_blocks_files_and_network(self):
        for source in ('print(read_file("Cargo.toml"))', 'print(http_get("http://127.0.0.1:1/"))'):
            _, body = self.evaluate(source=source)
            self.assertFalse(body["passed"])
            self.assertIn("disabled", body["error"])

    def test_audit_log_contains_no_request_content(self):
        self.evaluate(source="print(__req.token)", req={"token": "s3cret-value"})
        self.request("/health")
        self.assertNotIn(b"s3cret-value", b"".join(self.audit))


@unittest.skipUnless(LIBRARY.exists(), "native library not built")
class TestPythonCabiClient(unittest.TestCase):
    def test_eval_and_repeated_free(self):
        from mirapgl_native import MirapglNative

        native = MirapglNative(str(LIBRARY))
        self.assertEqual(native.cabi_version, "mirapgl-cabi-1")
        self.assertTrue(native.version.startswith("mirapgl-native-"))
        for i in range(200):
            self.assertEqual(native.eval_source(f'print("é{i}")')["output"], [f"é{i}"])
        self.assertFalse(native.eval_source("print(1 / 0)")["passed"])
        self.assertFalse(native.eval_source("while true:\n    let x = 1")["passed"])


class OneShotServer:
    """Accept one TCP connection and hand it to `script` on a thread."""

    def __init__(self, script):
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.error = None
        self.thread = threading.Thread(target=self._run, args=(script,), daemon=True)
        self.thread.start()

    def _run(self, script):
        conn, _ = self.sock.accept()
        conn.settimeout(10)
        with conn:
            try:
                script(conn)
            except Exception as exc:  # reported by close()
                self.error = exc

    def close(self):
        self.thread.join(15)
        self.sock.close()
        if self.error:
            raise self.error


def recv_exact(conn, count):
    data = b""
    while len(data) < count:
        piece = conn.recv(count - len(data))
        if not piece:
            raise ConnectionError("client closed early")
        data += piece
    return data


@unittest.skipUnless(BINARY.exists(), "native binary not built")
class TestNativeNetwork(unittest.TestCase):
    NET = {"MIRAPGL_ALLOW_NET": "1"}

    def test_network_is_off_by_default(self):
        code, _, err = run_native('print(http_get("http://127.0.0.1:1/"))', {"MIRAPGL_ALLOW_NET": ""})
        self.assertEqual(code, 1)
        self.assertIn("network access is disabled", err)

    def test_http_post_round_trip(self):
        seen = {}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                seen["body"] = self.rfile.read(int(self.headers["Content-Length"])).decode("utf-8")
                seen["type"] = self.headers["Content-Type"]
                reply = '{"ok": "é"}'.encode("utf-8")
                self.send_response(201)
                self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.handle_request, daemon=True)
        thread.start()
        source = (
            f'let r = http_post("http://127.0.0.1:{server.server_port}/x", "a=1", "text/plain")\n'
            "print(r.status)\nprint(json_decode(r.body).ok)"
        )
        code, lines, err = run_native(source, self.NET)
        thread.join(10)
        server.server_close()
        self.assertEqual((code, lines), (0, ["201", "é"]), err)
        self.assertEqual(seen, {"body": "a=1", "type": "text/plain"})

    def test_http_rejects_header_injection(self):
        source = 'print(http_post("http://127.0.0.1:1/", "", "text/plain\\r\\nX-Evil: 1"))'
        code, _, err = run_native(source, self.NET)
        self.assertEqual(code, 1)
        self.assertIn("control characters", err)

    def test_redis_replies(self):
        for reply, expr, expected in (
            (b"$5\r\nhello\r\n", "r.value", "hello"),
            (b":42\r\n", "r.value + 1", "43"),
            (b"*2\r\n$1\r\na\r\n$1\r\nb\r\n", "r.items[1].value", "b"),
            (b"$-1\r\n", "r.value == none", "true"),
        ):
            with self.subTest(reply=reply):
                request = b"*2\r\n$3\r\nGET\r\n$1\r\nk\r\n"

                def script(conn):
                    self.assertEqual(recv_exact(conn, len(request)), request)
                    conn.sendall(reply)

                server = OneShotServer(script)
                source = f'let r = redis_command("127.0.0.1", {server.port}, "GET", "k")\nprint({expr})'
                code, lines, err = run_native(source, self.NET)
                server.close()
                self.assertEqual((code, lines), (0, [expected]), err)

    @staticmethod
    def pg_message(kind, payload):
        return kind + struct.pack("!I", len(payload) + 4) + payload

    def pg_server(self, result):
        msg = self.pg_message

        def script(conn):
            size = struct.unpack("!I", recv_exact(conn, 4))[0]
            startup = recv_exact(conn, size - 4)
            self.assertEqual(startup, struct.pack("!I", 196608) + b"user\0u\0database\0d\0\0")
            conn.sendall(msg(b"R", struct.pack("!I", 3)))
            self.assertEqual(recv_exact(conn, 1), b"p")
            size = struct.unpack("!I", recv_exact(conn, 4))[0]
            self.assertEqual(recv_exact(conn, size - 4), b"pw\0")
            conn.sendall(msg(b"R", struct.pack("!I", 0)) + msg(b"Z", b"I"))
            self.assertEqual(recv_exact(conn, 1), b"Q")
            size = struct.unpack("!I", recv_exact(conn, 4))[0]
            self.assertEqual(recv_exact(conn, size - 4), b"select 1\0")
            conn.sendall(result + msg(b"Z", b"I"))

        return OneShotServer(script)

    def pg_run(self, result, tail):
        server = self.pg_server(result)
        source = f'let r = pg_query("127.0.0.1", {server.port}, "u", "d", "select 1")\n{tail}'
        outcome = run_native(source, {**self.NET, "MIRAPGL_PG_PASSWORD": "pw"})
        server.close()
        return outcome

    def test_postgres_rows(self):
        msg = self.pg_message
        column = lambda name: name + b"\0" + b"\0" * 18  # noqa: E731
        result = (
            msg(b"T", struct.pack("!H", 2) + column(b"id") + column(b"note"))
            + msg(b"D", struct.pack("!HI", 2, 1) + b"7" + struct.pack("!i", -1))
            + msg(b"C", b"SELECT 1\0")
        )
        code, lines, err = self.pg_run(result, "print(r.ok, r.tag, r.rows[0].id, r.rows[0].note == none)")
        self.assertEqual((code, lines), (0, ["true SELECT 1 7 true"]), err)

    def test_postgres_error(self):
        result = self.pg_message(b"E", b"SERROR\0C42P01\0Mno such table\0\0")
        code, lines, err = self.pg_run(result, "print(r.ok, r.error)")
        self.assertEqual((code, lines), (0, ["false ERROR: no such table"]), err)


if __name__ == "__main__":
    unittest.main()
