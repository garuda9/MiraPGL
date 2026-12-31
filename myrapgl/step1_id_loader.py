"""
MyraPGL Step-1 Pre-Lex ID Loader (v1.0.0)
Runs at Step 1 (BEFORE Step-2 Lexer) using the single-source spec/registry.json.
Produces an immutable parallel ID-mapped view of source text WITHOUT modifying
the user's original input or corrupting strings, f-strings, or comments.
"""

from dataclasses import dataclass
import re
from typing import List, Optional, Tuple

from .tokens import SYMBOL_TO_ID

_NUM_RE = re.compile(
    r"(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d[\d_]*)?)"
)
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_TWO_CHAR_OPS = frozenset({"+=", "-=", "*=", "/=", "**", "//", "+-", "->", "=>", "==", "!=", "<=", ">="})
_SINGLE_CHAR_OPS = frozenset({"+", "-", "*", "/", "%", "=", "<", ">", "@", ":", ".", ",", "(", ")", "[", "]", "{", "}"})


@dataclass(frozen=True)
class Step1IDStream:
    raw_source: str                  # Original unmodified user input
    id_lines: List[Tuple[str, str]]  # [(PYR-LINE-0001, "PYR-KW-0001 ..."), ...]
    id_hits: int                     # Number of Step-1 registry ID matches


def _scan_string(line: str, start: int) -> int:
    n = len(line)
    quote = line[start]
    j = start + 1
    while j < n:
        ch = line[j]
        if ch == "\\":
            j += 2 if j + 1 < n else 1
        elif ch == quote:
            return j + 1
        else:
            j += 1
    return n


def _scan_fstring(line: str, start: int) -> int:
    n = len(line)
    quote = line[start + 1]
    j = start + 2
    while j < n:
        ch = line[j]
        if ch == "\\":
            j += 2 if j + 1 < n else 1
        elif ch == quote:
            return j + 1
        elif ch == "{":
            if j + 1 < n and line[j + 1] == "{":
                j += 2
                continue
            j += 1
            brace_depth = 1
            in_q: Optional[str] = None
            while j < n and brace_depth > 0:
                c = line[j]
                if in_q is not None:
                    if c == "\\":
                        j += 2 if j + 1 < n else 1
                    elif c == in_q:
                        in_q = None
                        j += 1
                    else:
                        j += 1
                else:
                    if c == "\\" and j + 1 < n:
                        j += 2
                    elif c in ('"', "'"):
                        in_q = c
                        j += 1
                    elif c == "{":
                        brace_depth += 1
                        j += 1
                    elif c == "}":
                        brace_depth -= 1
                        j += 1
                    else:
                        j += 1
        else:
            j += 1
    return n


def load_step1_ids(source: str) -> Step1IDStream:
    """Tag source lines and map registered keywords/operators to unique IDs at Step 1."""
    id_lines: List[Tuple[str, str]] = []
    hits = 0

    for lineno, line in enumerate(source.splitlines(), start=1):
        line_id = f"PYR-LINE-{lineno:04d}"
        out: List[str] = []
        i = 0
        n = len(line)

        while i < n:
            ch = line[i]

            # Comments: leave completely untouched
            if ch == "#":
                out.append(line[i:])
                break

            # F-strings (with nested quotes / balanced braces): leave completely untouched
            if ch in ("f", "F") and i + 1 < n and line[i + 1] in ('"', "'"):
                end = _scan_fstring(line, i)
                out.append(line[i:end])
                i = end
                continue

            # String literals: leave completely untouched
            if ch in ('"', "'"):
                end = _scan_string(line, i)
                out.append(line[i:end])
                i = end
                continue

            # Numeric literals (including hex/bin/oct, underscores, decimals, scientific notation):
            # MUST precede operator matching so 1.5e-4, 1.5e+4, 3e8 are never corrupted.
            if ch.isdigit():
                m_num = _NUM_RE.match(line, i)
                if m_num is not None:
                    out.append(m_num.group(0))
                    i = m_num.end()
                    continue

            # Identifiers / Keywords / Word operators (and/or/not)
            if ch.isalpha() or ch == "_":
                m_id = _IDENT_RE.match(line, i)
                if m_id is not None:
                    word = m_id.group(0)
                    rid = SYMBOL_TO_ID.get(word)
                    if rid is not None:
                        hits += 1
                        out.append(rid)
                    else:
                        out.append(word)
                    i = m_id.end()
                    continue

            # Two-char operators
            if i + 1 < n:
                two = line[i : i + 2]
                if two in _TWO_CHAR_OPS:
                    rid = SYMBOL_TO_ID.get(two)
                    if rid is not None:
                        hits += 1
                        out.append(rid)
                    else:
                        out.append(two)
                    i += 2
                    continue

            # Single-char operators & delimiters
            if ch in _SINGLE_CHAR_OPS:
                rid = SYMBOL_TO_ID.get(ch)
                if rid is not None:
                    hits += 1
                    out.append(rid)
                else:
                    out.append(ch)
                i += 1
                continue

            out.append(ch)
            i += 1

        id_lines.append((line_id, "".join(out)))

    return Step1IDStream(raw_source=source, id_lines=id_lines, id_hits=hits)
