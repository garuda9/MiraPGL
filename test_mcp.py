import json
import subprocess
import sys
import unittest
from pathlib import Path
from mirapgl.environment import SandboxRunner

class Integration(unittest.TestCase):
    def test_stdio(self):
        with subprocess.Popen([sys.executable, "-m", "mirapgl.mcp"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
            def rpc(method, **params):
                proc.stdin.write(json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=params))+"\n")
                proc.stdin.flush()
                return json.loads(proc.stdout.readline())["result"]
            def call(name, fail=False, **args):
                result = rpc("tools/call",name="mirapgl_"+name,arguments=args)
                self.assertEqual(result["isError"],fail,result)
                return result["content"][0]["text"]
            try:
                self.assertIn("tools",rpc("initialize",protocolVersion="2025-06-18")["capabilities"])
                self.assertEqual(len(rpc("tools/list")["tools"]),8)
                self.assertIn("warehouse",call("docs",query="warehouse controller"))
                self.assertIn("factorial",call("examples",query="factorial recursion"))
                self.assertIn("No matching",call("generate",True,query="unknownxyz"))
                for query, fragment in [("binary search","fn locate"), ("inventory reorder","fn cartons"),
                                        ("sales tax","subtotal"), ("agent retry budget","attempts"),
                                        ("sensor fusion","fused"), ("fault tolerance","inject_fault")]:
                    program = call("generate",query=query)
                    self.assertIn(fragment,program)
                    self.assertTrue(json.loads(call("run",source=program))["passed"])
                self.assertIn("let x = 1",call("format",source="let x=1"))
                code=call("generate",query="warehouse automation")
                error=call("check",True,source="print(1 m + 1 s)")
                self.assertIn("dimensions",call("explain_error",diagnostic=error))
                self.assertTrue(json.loads(call("check",source=code))["passed"])
                self.assertEqual(json.loads(call("run",source=code))["output"],["STOP"])
                call("run",True,source="while true:\n    print(1)")
                call("run",True,source='import "private.mj" as m')
                self.assertEqual(json.loads(call("test", source='test "pass":\n    require true, "ok"'))["passed_count"],1)
            finally:
                proc.stdin.close()
                proc.wait(timeout=10)

    def test_library(self):
        records = Path("mirapgl/knowledge/examples.jsonl").read_text("utf8").splitlines()
        files = sorted(Path("examples/library").glob("*.mj"))
        self.assertEqual(len(files),len(records))
        self.assertGreaterEqual(len(files),200)
        for file,line in zip(files,records):
            row = json.loads(line)
            source=file.read_text("utf8")
            self.assertIn(row["code"],source)
            report=SandboxRunner(default_steps=10000).run(source)
            self.assertTrue(report.passed,file)
            self.assertEqual("\n".join(report.output),row["expected"],file)

if __name__ == "__main__":
    unittest.main()
