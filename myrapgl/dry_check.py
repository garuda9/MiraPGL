"""
MyraPGL Automated DRY + 100% Unique ID Registry Checker (v3.0.0)
Enforces:
  1-6. Single source of truth across spec/versions.json, spec/units.json, examples/*.mj, build.rs
  7. ZERO duplicate IDs across spec/registry.json
  8. Every unit in spec/units.json has a PYR-UNIT-xxxx ID
  9. Every toolbar <button>, <input type="checkbox">, and <a href="/download/..."> in server/myrapgl_server.py has a data-id="PYR-UI-xxxx" ID
 10. myrapgl/safety.py derives known builtins from myrapgl/stdlib.py (BUILTIN_NAMES)
 11. Every keyword in tokens.KEYWORDS + contextual keywords (test, use, struct, catch, finally) + compound constructs has a PYR-KW-xxxx/ID & is in tokens.SYMBOL_TO_ID
 12. Every operator/delimiter has a PYR-OP-xxxx ID in spec/registry.json["operators"] & is in tokens.SYMBOL_TO_ID
 13. Every builtin in stdlib.BUILTIN_NAMES has a PYR-FN-xxxx ID in spec/registry.json["builtins"]
 14. Every error code in diagnostics.ERROR_CODE_MAP is registered in spec/registry.json["errors"]
 15. Every HTTP route in server/myrapgl_server.py is in spec/registry.json["api"], CLI commands (incl. run/--demo) are in registry["cli"], every export in stdlib.BUILTIN_PACKAGES has a PYR-PKG-xxxx ID in registry["package_exports"], and every spec/registry.json entry exists in spec/id_ledger.jsonl
"""

import json
import os
import re
import sys
from typing import List


def _extract_server_routes(srv_src: str) -> List[str]:
    routes: List[str] = []
    m_get = re.search(r"def do_GET\(self\):(.*?)def do_POST\(self\):", srv_src, re.S)
    m_post = re.search(r"def do_POST\(self\):(.*?)(?:\nclass |\ndef main\()", srv_src, re.S)

    if m_get:
        for line in m_get.group(1).splitlines():
            if "path ==" in line:
                paths = re.findall(r'path == "([^"]+)"', line)
                if "/" in paths:
                    routes.append("GET /")
                else:
                    for p in paths:
                        routes.append(f"GET {p}")

    if m_post:
        for line in m_post.group(1).splitlines():
            if "path ==" in line:
                for p in re.findall(r'path == "([^"]+)"', line):
                    routes.append(f"POST {p}")

    return list(dict.fromkeys(routes))


def run_dry_check(root_dir: str) -> List[str]:
    issues: List[str] = []

    if root_dir not in sys.path:
        sys.path.insert(0, root_dir)

    def read(rel: str) -> str:
        with open(os.path.join(root_dir, rel), "r", encoding="utf-8") as f:
            return f.read()

    # 1. spec/ single-source files must exist
    for spec in ("spec/versions.json", "spec/units.json", "spec/registry.json", "spec/id_ledger.jsonl"):
        if not os.path.exists(os.path.join(root_dir, spec)):
            issues.append(f"MISSING_SPEC: {spec}")
    if issues:
        return issues

    # 2. myrapgl/versions.py must read from spec/versions.json
    if "spec" not in read("myrapgl/versions.py") or "versions.json" not in read("myrapgl/versions.py"):
        issues.append("DRY_VIOLATION: myrapgl/versions.py does not load from spec/versions.json")

    # 3. myrapgl/runtime.py must read from spec/units.json and have no hardcoded alias dict
    rt = read("myrapgl/runtime.py")
    if "units.json" not in rt:
        issues.append("DRY_VIOLATION: myrapgl/runtime.py does not load from spec/units.json")
    if '"kilometers": "km"' in rt:
        issues.append("DRY_VIOLATION: myrapgl/runtime.py still has hardcoded UNIT_ALIASES")

    # 4. myrapgl/lexer.py must derive UNIT_TOKENS from runtime.py
    lx = read("myrapgl/lexer.py")
    if "UNIT_DEFS" not in lx or "UNIT_ALIASES" not in lx:
        issues.append("DRY_VIOLATION: myrapgl/lexer.py does not derive UNIT_TOKENS from runtime.py")

    # 5. server/myrapgl_server.py must load samples from examples/*.mj
    srv = read("server/myrapgl_server.py")
    if "_load_example(" not in srv:
        issues.append("DRY_VIOLATION: server/myrapgl_server.py does not load examples from disk")

    # 6. native/myrapgl-rs must use build.rs generated_spec.rs (no hardcoded unit table)
    if not os.path.exists(os.path.join(root_dir, "native/myrapgl-rs/build.rs")):
        issues.append("MISSING_BUILD_RS: native/myrapgl-rs/build.rs")
    rs = read("native/myrapgl-rs/src/main.rs")
    if "generated_spec.rs" not in rs:
        issues.append("DRY_VIOLATION: native/myrapgl-rs/src/main.rs does not include generated_spec.rs")
    if '"kilometers" => "km"' in rs:
        issues.append("DRY_VIOLATION: native/myrapgl-rs/src/main.rs still has hardcoded unit aliases")

    # 7. Unique ID registry integrity: 0 duplicates across all categories
    reg = json.loads(read("spec/registry.json"))
    all_ids = []
    for _, val in reg.items():
        if isinstance(val, dict):
            all_ids.extend(val.keys())
    if len(all_ids) != len(set(all_ids)):
        issues.append("ID_VIOLATION: duplicate IDs found in spec/registry.json")

    # 8. Every canonical unit in spec/units.json must have a PYR-UNIT-xxxx ID
    units = set(json.loads(read("spec/units.json"))["units"].keys())
    reg_units = set(reg.get("units", {}).values())
    missing_units = sorted(units - reg_units)
    if missing_units:
        issues.append(f"ID_VIOLATION: units missing IDs: {missing_units}")

    # 9. Every <button>, checkbox, and download <a> in server/myrapgl_server.py must have data-id="PYR-UI-xxxx"
    reg_ui_ids = set(reg.get("ui_toolbar", {}).keys())
    for tag_match in re.finditer(r"<button\b[^>]*>", srv):
        tag = tag_match.group(0)
        m = re.search(r'data-id="(PYR-UI-\d{4})"', tag)
        if not m:
            issues.append(f"ID_VIOLATION: <button> without data-id: {tag}")
        elif m.group(1) not in reg_ui_ids:
            issues.append(f"ID_VIOLATION: button uses unregistered ID {m.group(1)}")
    for tag_match in re.finditer(r'<input\b[^>]*type="checkbox"[^>]*>', srv):
        tag = tag_match.group(0)
        m = re.search(r'data-id="(PYR-UI-\d{4})"', tag)
        if not m:
            issues.append(f"ID_VIOLATION: checkbox without data-id: {tag}")
        elif m.group(1) not in reg_ui_ids:
            issues.append(f"ID_VIOLATION: checkbox uses unregistered ID {m.group(1)}")
    for tag_match in re.finditer(r'<a\b[^>]*href="/download/[^"]*"[^>]*>', srv):
        tag = tag_match.group(0)
        m = re.search(r'data-id="(PYR-UI-\d{4})"', tag)
        if not m:
            issues.append(f"ID_VIOLATION: download <a> without data-id: {tag}")
        elif m.group(1) not in reg_ui_ids:
            issues.append(f"ID_VIOLATION: download <a> uses unregistered ID {m.group(1)}")

    # 10. myrapgl/safety.py must derive `known` from stdlib.py (BUILTIN_NAMES)
    from myrapgl.diagnostics import ERROR_CODE_MAP
    from myrapgl.id_mint import load_ledger
    from myrapgl.safety import StaticSafetyChecker
    from myrapgl.stdlib import BUILTIN_NAMES, BUILTIN_PACKAGES
    from myrapgl.tokens import KEYWORDS, SYMBOL_TO_ID

    sf = read("myrapgl/safety.py")
    if "BUILTIN_NAMES" not in sf or ".stdlib" not in sf or "self.known" not in sf:
        issues.append("DRY_VIOLATION: myrapgl/safety.py does not import BUILTIN_NAMES from .stdlib into self.known")
    missing_known = sorted(BUILTIN_NAMES - set(StaticSafetyChecker(check_ram=False).known))
    if missing_known:
        issues.append(f"DRY_VIOLATION: safety.py known missing stdlib builtins: {missing_known}")

    # 11. Every keyword in KEYWORDS + contextual keywords has PYR-KW-xxxx (or PYR-OP-xxxx for and/or/not) & is in SYMBOL_TO_ID
    constructs_map = reg.get("constructs", {})
    operators_map = reg.get("operators", {})
    construct_vals = set(constructs_map.values())
    operator_vals = set(operators_map.values())
    for k in constructs_map:
        if not re.match(r"^PYR-KW-\d{4}$", k):
            issues.append(f"ID_VIOLATION: construct key {k!r} does not match PYR-KW-xxxx")

    contextual_kws = ("test", "use", "struct", "catch", "finally")
    compound_constructs = ("else if", "not in", "f-string", "slice", "lambda")
    for kw in sorted(KEYWORDS.keys()):
        if kw in ("and", "or", "not"):
            if kw not in operator_vals and kw not in construct_vals:
                issues.append(f"ID_VIOLATION: logical keyword {kw!r} missing from registry")
        elif kw not in construct_vals:
            issues.append(f"ID_VIOLATION: keyword {kw!r} missing PYR-KW-xxxx in constructs")
        if kw not in SYMBOL_TO_ID:
            issues.append(f"ID_VIOLATION: keyword {kw!r} missing from tokens.SYMBOL_TO_ID")

    for ckw in contextual_kws:
        if ckw not in construct_vals:
            issues.append(f"ID_VIOLATION: contextual keyword {ckw!r} missing PYR-KW-xxxx in constructs")
        if ckw not in SYMBOL_TO_ID:
            issues.append(f"ID_VIOLATION: contextual keyword {ckw!r} missing from tokens.SYMBOL_TO_ID")

    for cc in compound_constructs:
        if cc not in construct_vals:
            issues.append(f"ID_VIOLATION: compound/new construct {cc!r} missing PYR-KW-xxxx in constructs")

    # 12. Every operator/delimiter has a PYR-OP-xxxx ID in spec/registry.json["operators"]
    required_ops = (
        "+", "-", "*", "/", "%", "**", "//", "+=", "-=", "*=", "/=",
        "==", "!=", "<", ">", "<=", ">=", "=", "+-", "->", "=>",
        "and", "or", "not", "@", ":", ".", ",", "(", ")", "[", "]", "{", "}",
    )
    for k in operators_map:
        if not re.match(r"^PYR-OP-\d{4}$", k):
            issues.append(f"ID_VIOLATION: operator key {k!r} does not match PYR-OP-xxxx")
    for op in required_ops:
        if op not in operator_vals:
            issues.append(f"ID_VIOLATION: operator/delimiter {op!r} missing PYR-OP-xxxx in operators")
        if op not in SYMBOL_TO_ID:
            issues.append(f"ID_VIOLATION: operator/delimiter {op!r} missing from tokens.SYMBOL_TO_ID")

    # 13. Every builtin in stdlib.BUILTIN_NAMES has a PYR-FN-xxxx ID in spec/registry.json["builtins"]
    builtins_map = reg.get("builtins", {})
    for k in builtins_map:
        if not re.match(r"^PYR-FN-\d{4}$", k):
            issues.append(f"ID_VIOLATION: builtin key {k!r} does not match PYR-FN-xxxx")
    missing_builtins = sorted(BUILTIN_NAMES - set(builtins_map.values()))
    if missing_builtins:
        issues.append(f"ID_VIOLATION: builtins missing PYR-FN-xxxx IDs: {missing_builtins}")

    # 14. Every error code in diagnostics.ERROR_CODE_MAP is registered in spec/registry.json["errors"]
    reg_errors = reg.get("errors", {})
    for cat, code in sorted(ERROR_CODE_MAP.items()):
        if code not in reg_errors:
            issues.append(f"ID_VIOLATION: error code {code} ({cat}) missing from spec/registry.json['errors']")

    # 15. Every route in server/myrapgl_server.py is in registry["api"], CLI commands & package exports are registered, and every registry entry is in id_ledger.jsonl
    api_vals = set(reg.get("api", {}).values())
    for route in _extract_server_routes(srv):
        if route not in api_vals:
            issues.append(f"ID_VIOLATION: server route {route!r} missing from spec/registry.json['api']")

    cli_vals = set(reg.get("cli", {}).values())
    if not cli_vals:
        issues.append("ID_VIOLATION: spec/registry.json['cli'] is empty")
    else:
        for req_cli in ("myrapgl run", "myrapgl --demo"):
            if req_cli not in cli_vals:
                issues.append(f"ID_VIOLATION: CLI command {req_cli!r} missing from spec/registry.json['cli']")

    pkg_exports_map = reg.get("package_exports", {})
    for k in pkg_exports_map:
        if not re.match(r"^PYR-PKG-\d{4}$", k):
            issues.append(f"ID_VIOLATION: package_exports key {k!r} does not match PYR-PKG-xxxx")
    expected_pkg_exports = set()
    for pkg_name, pkg_val in BUILTIN_PACKAGES.items():
        if isinstance(pkg_val, dict):
            if "exports" in pkg_val and isinstance(pkg_val["exports"], (list, tuple, set, frozenset)):
                exps = pkg_val["exports"]
            else:
                exps = pkg_val.keys()
        else:
            exps = pkg_val
        for exp_name in exps:
            expected_pkg_exports.add(f"{pkg_name}.{exp_name}")
    missing_pkg_exports = sorted(expected_pkg_exports - set(pkg_exports_map.values()))
    if missing_pkg_exports:
        issues.append(f"ID_VIOLATION: package exports missing PYR-PKG-xxxx IDs: {missing_pkg_exports}")

    ledger = load_ledger(root_dir)
    for cat, mapping in reg.items():
        if not isinstance(mapping, dict):
            continue
        for short_id, label in mapping.items():
            key = f"{cat}::{short_id}::{label}"
            if key not in ledger:
                issues.append(f"LEDGER_VIOLATION: {key!r} missing from spec/id_ledger.jsonl")

    return issues


if __name__ == "__main__":
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    found = run_dry_check(root)
    if found:
        for item in found:
            print(f"[DRY/ID FAIL] {item}", file=sys.stderr)
        raise SystemExit(1)
    reg = json.load(open(os.path.join(root, "spec/registry.json"), "r", encoding="utf-8"))
    total = sum(len(v) for v in reg.values() if isinstance(v, dict))
    print(f"[DRY/ID PASS] All 15 checks passed ({total} unique IDs, 0 duplicates, 100% keyword/op/builtin/unit/error/cli/api/ui/ledger coverage).")
