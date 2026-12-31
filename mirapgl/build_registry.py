"""
MiraPGL Complete Unique ID Registry Builder (v4.0.0)
Preserves all existing surface IDs untouched and enforces 100% permanent ID coverage across:
  - Constructs & contextual/compound keywords (PYR-KW-xxxx)
  - Operators & delimiters (PYR-OP-xxxx)
  - Stdlib builtins (PYR-FN-xxxx)
  - Built-in package exports from stdlib.BUILTIN_PACKAGES (PYR-PKG-xxxx)
  - Canonical units & aliases from spec/units.json (PYR-UNIT-xxxx, PYR-UALIAS-xxxx)
  - Structured error codes from mirapgl.diagnostics.ERROR_CODE_MAP (PYR-ERR-xxxx)
  - CLI subcommands (PYR-CLI-xxxx)
  - HTTP Studio API routes (PYR-API-xxxx)
  - Web Studio UI toolbar controls (PYR-UI-xxxx)
  - Python files, classes, functions/methods (PYR-FILE-xxxx, PYR-CLS-xxxx, PYR-DEF-xxxx)
  - Rust structs, enums, functions, constants, types (PYR-RS-xxxx)
  - Examples & docs/specs (PYR-EX-xxxx, PYR-DOC-xxxx)
"""

import ast
import json
import os
import re
import sys
from typing import Dict, Iterable, List

SKIP_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "dist",
    "__pycache__",
    ".mirapgl_env",
    "target",
    "benchmarks",
    "build",
    "tests",
    ".pytest_cache",
    ".mypy_cache",
}

_ERROR_DESCRIPTIONS: Dict[str, str] = {
    "UNIT": "Dimensional unit mismatch",
    "OWNERSHIP": "Use after move violation",
    "CONST": "Cannot update constant",
    "SCOPE": "Undeclared variable or identifier",
    "ARITY": "Function argument count mismatch",
    "NESTED_LOOP": "Loop inside loop disallowed",
    "PARALLEL_LOOP": "Parallel loop disallowed (sequential default)",
    "RAM": "Insufficient available system RAM",
    "SYNTAX": "Lexical or syntax error",
    "PARSE": "Parser syntax error",
    "CONTRACT": "Formal require/ensure contract violation",
    "BUDGET": "Energy or step budget exceeded",
    "RADIATION": "Unrecoverable multi-bit TMR radiation fault",
    "MATH": "Arithmetic or mathematical domain error",
    "BOUNDS": "Index or slice out of bounds",
    "TYPE": "Runtime type mismatch",
    "IO": "File I/O or sandbox I/O violation",
    "IMPORT": "Module import or package error",
    "MISSION": "Mission execution failure",
    "RUNTIME": "General runtime error",
    "LINT": "Static lint diagnostic",
    "CLI": "CLI usage or argument error",
}


def _assign_stable(
    existing_map: dict,
    prefix: str,
    items: Iterable[str],
    *,
    sort_items: bool = True,
) -> dict:
    """Keep existing IDs forever; only assign new sequential IDs to newly discovered items."""
    out = dict(existing_map)
    known_values = set(out.values())
    max_num = 0
    for k in out.keys():
        m = re.search(r"(\d+)$", k)
        if m:
            max_num = max(max_num, int(m.group(1)))
    ordered: List[str] = sorted(set(items)) if sort_items else list(dict.fromkeys(items))
    for item in ordered:
        if item not in known_values:
            max_num += 1
            out[f"{prefix}-{max_num:04d}"] = item
            known_values.add(item)
    return out


def _extract_server_routes(srv_src: str) -> List[str]:
    """Extract GET and POST routes defined in server/mirapgl_server.py."""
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


def build(root_dir: str) -> dict:
    if root_dir not in sys.path:
        sys.path.insert(0, root_dir)

    from mirapgl.diagnostics import ERROR_CODE_MAP
    from mirapgl.stdlib import BUILTIN_NAMES, BUILTIN_PACKAGES
    from mirapgl.tokens import KEYWORDS

    reg_path = os.path.join(root_dir, "spec", "registry.json")
    units_path = os.path.join(root_dir, "spec", "units.json")
    srv_path = os.path.join(root_dir, "server", "mirapgl_server.py")

    with open(reg_path, "r", encoding="utf-8") as f:
        reg = json.load(f)
    with open(units_path, "r", encoding="utf-8") as f:
        units_data = json.load(f)

    # 1. Constructs (preserve PYR-KW-0001..0030; register remaining KEYWORDS + contextual + compound/new)
    operator_kws = {"and", "or", "not"}
    kw_remaining = sorted(k for k in KEYWORDS.keys() if k not in operator_kws)
    contextual_kws = ["test", "use", "struct", "catch", "finally"]
    compound_new_constructs = ["else if", "not in", "f-string", "slice", "lambda"]
    reg["constructs"] = _assign_stable(
        reg.get("constructs", {}),
        "PYR-KW",
        kw_remaining + contextual_kws + compound_new_constructs,
        sort_items=False,
    )

    # 2. Operators & delimiters (preserve PYR-OP-0001..0018; register remaining)
    all_operators = [
        "+", "-", "*", "/", "%",
        "==", "!=", "<", ">", "<=", ">=", "=",
        "and", "or", "not", "+-", "->", "=>",
        "**", "//", "+=", "-=", "*=", "/=",
        "@", ":", ".", ",", "(", ")", "[", "]", "{", "}",
    ]
    reg["operators"] = _assign_stable(
        reg.get("operators", {}),
        "PYR-OP",
        all_operators,
        sort_items=False,
    )

    # 3. Builtins (preserve PYR-FN-0001..0033; register EVERY builtin in stdlib.BUILTIN_NAMES)
    reg["builtins"] = _assign_stable(
        reg.get("builtins", {}),
        "PYR-FN",
        sorted(BUILTIN_NAMES),
        sort_items=True,
    )

    # 3b. Built-in `use`-package exports (register EVERY export in stdlib.BUILTIN_PACKAGES)
    pkg_exports: List[str] = []
    for pkg_name, pkg_val in sorted(BUILTIN_PACKAGES.items()):
        if isinstance(pkg_val, dict):
            if "exports" in pkg_val and isinstance(pkg_val["exports"], (list, tuple, set, frozenset)):
                exp_names = pkg_val["exports"]
            else:
                exp_names = pkg_val.keys()
        else:
            exp_names = pkg_val
        for exp_name in exp_names:
            pkg_exports.append(f"{pkg_name}.{exp_name}")
    reg["package_exports"] = _assign_stable(
        reg.get("package_exports", {}),
        "PYR-PKG",
        pkg_exports,
        sort_items=True,
    )

    # 4. Canonical units (preserve PYR-UNIT-0001..0030; register EVERY unit in spec/units.json)
    reg["units"] = _assign_stable(
        reg.get("units", {}),
        "PYR-UNIT",
        sorted(units_data["units"].keys()),
        sort_items=True,
    )

    # 5. Unit aliases
    aliases = [f"{k}->{v}" for k, v in sorted(units_data["aliases"].items())]
    reg["unit_aliases"] = _assign_stable(reg.get("unit_aliases", {}), "PYR-UALIAS", aliases)

    # 6. Error codes (preserve PYR-ERR-0001..0008; register EVERY code in ERROR_CODE_MAP using its exact key)
    errors_map = dict(reg.get("errors", {}))
    for cat, code in ERROR_CODE_MAP.items():
        if code not in errors_map:
            desc = _ERROR_DESCRIPTIONS.get(cat, f"{cat.title()} error")
            errors_map[code] = f"{cat} — {desc}"
    reg["errors"] = dict(sorted(errors_map.items()))

    # 7. CLI subcommands (preserve PYR-CLI-0001..0024; register new subcommands)
    new_cli_cmds = [
        "mirapgl --help",
        "mirapgl lint",
        "mirapgl fix",
        "mirapgl test",
        "mirapgl debug",
        "mirapgl lsp",
        "mirapgl ai-spec",
        "mirapgl run",
        "mirapgl --demo",
    ]
    reg["cli"] = _assign_stable(reg.get("cli", {}), "PYR-CLI", new_cli_cmds, sort_items=False)

    # 8. API routes (preserve PYR-API-0001..0015; register PYR-API-0016..0019 + any extra server routes)
    api_map = dict(reg.get("api", {}))
    known_api_defaults = {
        "PYR-API-0016": "GET /api/ai-spec",
        "PYR-API-0017": "POST /api/lint",
        "PYR-API-0018": "POST /api/test",
        "PYR-API-0019": "POST /api/trace",
    }
    for rid, route in known_api_defaults.items():
        if rid not in api_map and route not in api_map.values():
            api_map[rid] = route
    if os.path.exists(srv_path):
        with open(srv_path, "r", encoding="utf-8") as f:
            srv_src = f.read()
        api_map = _assign_stable(api_map, "PYR-API", _extract_server_routes(srv_src), sort_items=False)
    reg["api"] = api_map

    # 9. UI toolbar (preserve PYR-UI-0001..0022; sync PYR-UI-0006/0007/0009; register PYR-UI-0023..0027)
    ui_map = dict(reg.get("ui_toolbar", {}))
    if "PYR-UI-0006" in ui_map:
        ui_map["PYR-UI-0006"] = "chk: Strict flight-mode (block nested loops)"
    if "PYR-UI-0007" in ui_map:
        ui_map["PYR-UI-0007"] = "chk: Allow parallel processing (default: sequential processing)"
    if "PYR-UI-0009" in ui_map:
        ui_map["PYR-UI-0009"] = "btn: Run AOT Compiled"
    ui_additions = {
        "PYR-UI-0023": "btn: Lint",
        "PYR-UI-0024": "btn: Run Tests",
        "PYR-UI-0025": "btn: Trace",
        "PYR-UI-0026": "btn: AI Spec",
        "PYR-UI-0027": "lnk: Download Linux binary",
    }
    for rid, label in ui_additions.items():
        if rid not in ui_map and label not in ui_map.values():
            ui_map[rid] = label
    reg["ui_toolbar"] = ui_map

    # 10. Scan Python files, classes, functions/methods (skipping ignored directories)
    py_files = []
    py_classes = []
    py_defs = []
    for root, dirs, files in os.walk(root_dir):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        rel_root = os.path.relpath(root, root_dir).replace("\\", "/")
        if any(part in SKIP_DIRS for part in rel_root.split("/")):
            continue
        for fn in sorted(files):
            if fn.endswith(".py"):
                fpath = os.path.join(root, fn)
                rel = os.path.relpath(fpath, root_dir).replace("\\", "/")
                py_files.append(rel)
                with open(fpath, "r", encoding="utf-8") as f:
                    src = f.read()
                tree = ast.parse(src, filename=rel)
                for node in ast.walk(tree):
                    if isinstance(node, ast.ClassDef):
                        py_classes.append(f"{rel}::{node.name}")
                    elif isinstance(node, ast.FunctionDef):
                        py_defs.append(f"{rel}::{node.name}@L{node.lineno}")

    reg["py_files"] = _assign_stable(reg.get("py_files", {}), "PYR-FILE", py_files)
    reg["py_classes"] = _assign_stable(reg.get("py_classes", {}), "PYR-CLS", py_classes)
    reg["py_defs"] = _assign_stable(reg.get("py_defs", {}), "PYR-DEF", py_defs)

    # 11. Scan Rust structs, enums, functions, constants, and types
    rs_items = []
    rs_root = os.path.join(root_dir, "native", "mirapgl-rs")
    for fn in ("build.rs", os.path.join("src", "main.rs")):
        fpath = os.path.join(rs_root, fn)
        if not os.path.exists(fpath):
            continue
        rel = f"native/mirapgl-rs/{fn}".replace("\\", "/")
        with open(fpath, "r", encoding="utf-8") as f:
            for idx, line in enumerate(f, start=1):
                s = line.strip()
                for kw in ("struct ", "enum ", "fn ", "const ", "type "):
                    if s.startswith(kw):
                        rest = s[len(kw):]
                        m = re.match(r"([A-Za-z_][A-Za-z0-9_]*)", rest)
                        if m:
                            rs_items.append(f"{rel}::{kw.strip()}:{m.group(1)}@L{idx}")
    reg["rust_items"] = _assign_stable(reg.get("rust_items", {}), "PYR-RS", rs_items)

    # 12. Scan example .mj files and docs/spec files
    ex_files = []
    ex_dir = os.path.join(root_dir, "examples")
    if os.path.isdir(ex_dir):
        for fn in sorted(os.listdir(ex_dir)):
            if fn.endswith(".mj"):
                ex_files.append(f"examples/{fn}")
    reg["examples"] = _assign_stable(reg.get("examples", {}), "PYR-EX", ex_files)

    doc_files = []
    for root, dirs, files in os.walk(root_dir):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        rel_root = os.path.relpath(root, root_dir).replace("\\", "/")
        if any(part in SKIP_DIRS for part in rel_root.split("/")):
            continue
        for fn in sorted(files):
            if fn.endswith(".md") or (rel_root == "spec" and fn.endswith(".json")):
                rel = os.path.relpath(os.path.join(root, fn), root_dir).replace("\\", "/")
                doc_files.append(rel)
    reg["docs_and_specs"] = _assign_stable(reg.get("docs_and_specs", {}), "PYR-DOC", doc_files)

    reg["schema_version"] = "4.0.0"

    # Verify zero duplicate IDs globally
    all_ids = []
    for _, val in reg.items():
        if isinstance(val, dict):
            all_ids.extend(val.keys())
    assert len(all_ids) == len(set(all_ids)), "DUPLICATE ID DETECTED!"

    with open(reg_path, "w", encoding="utf-8") as f:
        json.dump(reg, f, indent=2)
    return reg


if __name__ == "__main__":
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    reg = build(root)
    counts = {k: len(v) for k, v in reg.items() if isinstance(v, dict)}
    total = sum(counts.values())
    print(f"[REGISTRY v4.0.0] Total UNIQUE IDs: {total} (0 duplicates)")
    for k, c in counts.items():
        print(f"  {k:<15}: {c}")
