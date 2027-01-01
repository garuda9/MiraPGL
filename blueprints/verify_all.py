"""Verify every MiraPGL production blueprint: check, test blocks, unit tests, bench smoke."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import List

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BLUEPRINTS = (
    "marketplace-order-guard",
    "ride-dispatch-guard",
    "inventory-allocation-guard",
    "device-ota-gate",
)


def _run(cmd: List[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")


def verify(name: str) -> bool:
    base = os.path.join("blueprints", name)
    policy = os.path.join(base, "policy.mj")
    test_file = os.path.join(base, "tests", "test_policy.py")
    bench = os.path.join(base, "bench.py")
    ok = True

    print(f"== {name} ==")

    proc = _run([sys.executable, "mirapgl.py", "check", policy])
    if proc.returncode == 0 and "[SAFETY] PASS" in proc.stdout:
        print("  check         PASS")
    else:
        ok = False
        print("  check         FAIL")
        print((proc.stdout + proc.stderr).strip())

    proc = _run([sys.executable, "mirapgl.py", "test", policy, "--json"])
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        payload = {}
    if proc.returncode == 0 and payload.get("passed") and payload.get("total", 0) > 0:
        print(f"  policy tests  PASS ({payload['passed_count']}/{payload['total']})")
    else:
        ok = False
        print("  policy tests  FAIL")
        print((proc.stdout + proc.stderr).strip())

    proc = _run([sys.executable, "-m", "unittest", test_file])
    tail = (proc.stderr or proc.stdout or "").strip().splitlines()
    if proc.returncode == 0:
        summary = tail[-1] if tail else "OK"
        print(f"  api tests     PASS ({summary})")
    else:
        ok = False
        print("  api tests     FAIL")
        print((proc.stdout + proc.stderr).strip())

    proc = _run([sys.executable, bench, "--iterations", "3", "--json", "--no-native"])
    try:
        report = json.loads(proc.stdout)
        engines = {e["engine"]: e for e in report["engines"]}
        if proc.returncode == 0 and engines.get("interpreter", {}).get("available") and engines.get("vm", {}).get("available"):
            p50_i = engines["interpreter"]["p50_ms"]
            p50_v = engines["vm"]["p50_ms"]
            print(f"  bench smoke   PASS (interpreter p50={p50_i} ms, vm p50={p50_v} ms; native see bench.py)")
        else:
            ok = False
            print("  bench smoke   FAIL")
            print((proc.stdout + proc.stderr).strip())
    except (json.JSONDecodeError, KeyError, TypeError):
        ok = False
        print("  bench smoke   FAIL")
        print((proc.stdout + proc.stderr).strip())

    return ok


def main(argv: List[str]) -> int:
    names = argv or list(BLUEPRINTS)
    unknown = [n for n in names if n not in BLUEPRINTS]
    if unknown:
        print(f"Unknown blueprint(s): {', '.join(unknown)}", file=sys.stderr)
        print(f"Available: {', '.join(BLUEPRINTS)}", file=sys.stderr)
        return 2
    results = [verify(name) for name in names]
    if all(results):
        print(f"All {len(results)} blueprint(s) verified.")
        return 0
    print("One or more blueprint checks failed.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
