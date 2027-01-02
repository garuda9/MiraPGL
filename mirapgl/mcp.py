"""Local MCP stdio server. Source-only requests, never client paths or commands."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

DATA = Path(__file__).with_name("knowledge")
TOOLS = {
    "generate": ("query", "Scaffold a program from the closest verified recipe"),
    "examples": ("query", "Find verified programs with expected output"),
    "docs": ("query", "Search language reference and cookbook sections"),
    "check": ("source", "Check MiraPGL source for syntax and unit errors"),
    "run": ("source", "Run source under a 10000-step sandbox budget"),
    "test": ("source", "Execute embedded test blocks with file imports disabled"),
    "format": ("source", "Return formatted MiraPGL source"),
    "explain_error": ("diagnostic", "Explain a diagnostic and suggest corrections"),
}


def catalog():
    for name, (field, description) in TOOLS.items():
        yield dict(name="mirapgl_" + name, description=description, inputSchema={
            "type": "object", "required": [field], "additionalProperties": False,
            "properties": {field: {"type": "string", "minLength": 1, "maxLength": 32000}}})


def search(query, entries, *, recipes=False):
    def tokens(text):
        return set(re.findall(r"\w+", text.lower())) - {
            "a","an","in","the","for","to","write","program","mirapgl","of","and",
            "code","print","with","example","show","me","calculate","using","use","how","do","i"
        }
    words = tokens(query)
    matches = []
    for row in entries:
        if recipes:
            record = json.loads(row)
            description = tokens(record["request"])
            score = (3 * len(words & description) + 2 * len(words & tokens(record["topic"]))
                     + len(words & tokens(record["code"])))
        else:
            score = len(words & tokens(row))
        if score:
            matches.append((score, row))
    return [row for _, row in sorted(matches,key=lambda hit:hit[0],reverse=True)]


def invoke(name, value):
    if name == "docs":
        sections = re.split(r"(?m)(?=^## )", (DATA/"llms-full.txt").read_text("utf8"))
        return "\n".join(x[:3500] for x in search(value, sections)[:3]) or "No matching reference section."
    if name in ("examples", "generate"):
        rows = (DATA/"examples.jsonl").read_text("utf8").splitlines()
        hits = search(value, rows, recipes=True)
        if not hits:
            raise ValueError("No matching verified recipe. Try a more specific topic or use mirapgl_docs.")
        return json.loads(hits[0])["code"] if name == "generate" else "\n".join(hits[:3])
    if name == "explain_error":
        for pattern, hint in [
            ("unit|dimensional", "Add and subtract only compatible dimensions. Convert with .to(\"m\") for lengths. Divide distance by time for speed."),
            ("budget", "Count iterations and spend calls. Check termination before increasing the limit."),
            ("contract|require|ensure", "Compare the actual input with require and the result with ensure. Check interval endpoints."),
            ("parse|syntax|indent", "Check indentation, trailing colons, let bindings and fn declarations."),
            ("undefined|unknown|nameerror", "Check spelling, declaration order and block scope.")]:
            if re.search(pattern, value, re.I):
                return hint
        return "Run mirapgl_check on the smallest failing block. Inspect the first reported line.\n" + invoke("docs", value)[:1200]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder)/"input.mj"
        path.write_text(value, encoding="utf8")
        args = [name, path.name]
        if name == "run":
            args = ["sandbox", path.name, "--steps", "10000"]
        if name != "format":
            args.append("--json")
        else:
            args[0] = "fmt"
        env = dict(os.environ, MIRAPGL_NO_FILE_IO="1", PYTHONIOENCODING="utf-8",
                   PYTHONPATH=str(DATA.parent.parent))
        cmd = [sys.executable, "-c", "from mirapgl.cli import main; raise SystemExit(main())"]
        with tempfile.TemporaryFile() as log:
            result = subprocess.run(cmd + args, cwd=folder, env=env, timeout=6,
                                    stdin=subprocess.DEVNULL, stdout=log, stderr=log)
            log.seek(0)
            output = log.read(64000).decode("utf8", "replace")
        if result.returncode:
            raise ValueError(output)
        return path.read_text("utf8") if name == "format" else output


def reply(msg):
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return {"jsonrpc":"2.0","id":None,"error":{"code":-32600,"message":"Invalid request"}}
    if "id" not in msg:
        return
    response = {"jsonrpc":"2.0","id":msg["id"]}
    method = msg["method"]
    params = msg.get("params", {})
    if not isinstance(params, dict):
        response["error"] = dict(code=-32602, message="Invalid params")
    elif method == "initialize":
        version = params.get("protocolVersion")
        response["result"] = dict(protocolVersion=version if version in
            ("2024-11-05","2025-03-26","2025-06-18","2025-11-25") else "2025-06-18",
            capabilities={"tools":{"listChanged":False}}, serverInfo={"name":"mirapgl","version":"1.2.2"})
    elif method == "ping":
        response["result"] = {}
    elif method == "tools/list":
        response["result"] = {"tools":list(catalog())}
    elif method == "tools/call":
        tool = next((t for t in catalog() if t["name"] == params.get("name")), None)
        args = params.get("arguments")
        if not tool or not isinstance(args, dict) or list(args) != tool["inputSchema"]["required"]:
            response["error"] = dict(code=-32602, message="Unknown tool or invalid arguments")
        else:
            value = next(iter(args.values()))
            failed = False
            try:
                if not isinstance(value,str) or not value.strip() or len(value)>32000:
                    raise ValueError("Expected 1–32000 characters")
                text = invoke(tool["name"][8:], value)
            except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                failed, text = True, str(exc)
            response["result"] = dict(isError=failed, content=[dict(type="text", text=text)])
    else:
        response["error"] = dict(code=-32601, message="Unknown method")
    return response


def main():
    for line in sys.stdin.buffer:
        try:
            response = reply(json.loads(line))
        except (ValueError, RecursionError):
            response = {"jsonrpc":"2.0","id":None,"error":{"code":-32700,"message":"Parse error"}}
        if response:
            print(json.dumps(response), flush=True)


if __name__ == "__main__":
    main()
