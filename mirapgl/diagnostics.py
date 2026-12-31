"""
MiraPGL Unified Diagnostics Module
Provides rustc-style structured diagnostics with line, column, source excerpt,
caret indicator, fix-it hints, and JSON serialization.
"""

from dataclasses import asdict, dataclass
import json
from typing import Any, Dict, List, Optional


ERROR_CODE_MAP: Dict[str, str] = {
    "UNIT": "PYR-ERR-0001",
    "OWNERSHIP": "PYR-ERR-0002",
    "CONST": "PYR-ERR-0003",
    "SCOPE": "PYR-ERR-0004",
    "ARITY": "PYR-ERR-0005",
    "NESTED_LOOP": "PYR-ERR-0006",
    "PARALLEL_LOOP": "PYR-ERR-0007",
    "RAM": "PYR-ERR-0008",
    "SYNTAX": "PYR-ERR-0010",
    "PARSE": "PYR-ERR-0011",
    "CONTRACT": "PYR-ERR-0012",
    "BUDGET": "PYR-ERR-0013",
    "RADIATION": "PYR-ERR-0014",
    "MATH": "PYR-ERR-0015",
    "BOUNDS": "PYR-ERR-0016",
    "TYPE": "PYR-ERR-0017",
    "IO": "PYR-ERR-0018",
    "IMPORT": "PYR-ERR-0019",
    "MISSION": "PYR-ERR-0020",
    "RUNTIME": "PYR-ERR-0021",
    "LINT": "PYR-ERR-0022",
    "CLI": "PYR-ERR-0023",
}


def code_for_category(category: str) -> str:
    return ERROR_CODE_MAP.get(category.upper(), "PYR-ERR-0000")


@dataclass
class Diagnostic:
    code: str
    severity: str       # "ERROR" | "WARN" | "INFO"
    category: str       # "UNIT" | "SYNTAX" | "MATH" | "BOUNDS" | "TYPE" | ...
    line: int
    col: int = 1
    end_col: int = 0
    message: str = ""
    hint: str = ""
    source_line: str = ""
    file_path: str = "<input>"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def format(self) -> str:
        loc = f"{self.file_path}:{self.line}:{max(1, self.col)}"
        header = f"{self.severity.lower()}[{self.code}] ({self.category}): {self.message}"
        lines = [header, f"  --> {loc}"]
        if self.source_line:
            gutter = str(max(1, self.line))
            pad = " " * len(gutter)
            lines.append(f"   {pad} |")
            lines.append(f"   {gutter} | {self.source_line}")
            c_start = max(1, self.col)
            c_end = self.end_col if self.end_col > c_start else c_start + 1
            carets = "^" * max(1, c_end - c_start)
            lines.append(f"   {pad} | {' ' * (c_start - 1)}{carets}")
        if self.hint:
            lines.append(f"   = hint: {self.hint}")
        return "\n".join(lines)

    def __str__(self) -> str:
        return f"[{self.code}|{self.severity}:{self.category}] Line {self.line}:{max(1, self.col)}: {self.message}"


def extract_source_line(source: str, line: int) -> str:
    if not source or line <= 0:
        return ""
    lines = source.splitlines()
    if 1 <= line <= len(lines):
        return lines[line - 1]
    return ""


def format_diagnostics(diags: List[Diagnostic], *, as_json: bool = False) -> str:
    if as_json:
        return json.dumps([d.to_dict() for d in diags], indent=2)
    return "\n\n".join(d.format() for d in diags)
