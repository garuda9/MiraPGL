"""
MiraPGL Code Formatter & Deterministic Fixer (v1.0.0)
- format_source(source):
    * Normalizes line endings to LF
    * Expands tabs to 4 spaces
    * Strips trailing whitespace
    * Collapses 3+ consecutive blank lines to 1 blank line
    * Ensures a single trailing newline at EOF
    * Normalizes spacing around binary operators and commas outside strings/f-strings/comments
      while preserving key=val kwargs/options, compound units (m/s, m/s2, km/h), unary +/-,
      and slice colons (a[1:3]).
    * Guaranteed idempotent: format_source(format_source(s)) == format_source(s).
- fix_source(source):
    * Deterministic rewrites outside strings/f-strings/comments:
      def -> fn, True/False/None -> true/false/none, ===/!== -> ==/!=,
      &&/|| -> and/or, trailing ';' removal.
"""

import difflib
from typing import List, Optional, Tuple


_KEYWORDS_SPACE_BEFORE_PAREN = {
    "if", "elif", "elseif", "while", "for", "return", "and", "or", "not",
    "in", "require", "ensure", "match", "assert",
}

_KEYWORDS_SPACE_BEFORE_BRACKET = {
    "return", "and", "or", "not", "in", "if", "elif", "elseif", "while",
    "require", "ensure", "show", "print", "fail",
}

_UNARY_PREV_KEYWORDS = {
    "return", "and", "or", "not", "in", "if", "elif", "elseif", "while",
    "require", "ensure", "send", "show", "fail",
}

_TWO_CHAR_OPS = {
    "->", "=>", "==", "!=", "<=", ">=", "+-", "**", "//", "+=", "-=", "*=", "/=",
}

_ONE_CHAR_OPS = {"+", "-", "*", "/", "%", "=", "<", ">"}

_SINGLE_PUNCT = {"(", ")", "[", "]", "{", "}", ",", ":", ".", "@"}


def _scan_string_end(line: str, start: int, quote: str) -> int:
    n = len(line)
    i = start + 1
    while i < n:
        ch = line[i]
        if ch == "\\":
            i += 2
            continue
        if ch == quote:
            return i + 1
        i += 1
    return n


def _scan_fstring_end(line: str, start: int, quote: str) -> int:
    """Scan f"..." or f'...' respecting nested braces and inner quotes."""
    n = len(line)
    i = start + 2  # past f"
    brace_depth = 0
    inner_quote: Optional[str] = None
    while i < n:
        ch = line[i]
        if inner_quote is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == inner_quote:
                inner_quote = None
            i += 1
            continue
        if brace_depth > 0:
            if ch in ('"', "'"):
                inner_quote = ch
                i += 1
                continue
            if ch == "{":
                brace_depth += 1
            elif ch == "}":
                brace_depth -= 1
            i += 1
            continue
        if ch == "\\":
            i += 2
            continue
        if ch == "{":
            if i + 1 < n and line[i + 1] == "{":
                i += 2
                continue
            brace_depth += 1
            i += 1
            continue
        if ch == quote:
            return i + 1
        i += 1
    return n


def _tokenize_code_segment(seg: str) -> List[Tuple[str, str]]:
    """Tokenize a single line's code part (excluding leading indent and trailing comment)."""
    tokens: List[Tuple[str, str]] = []
    n = len(seg)
    i = 0

    while i < n:
        ch = seg[i]
        if ch in (" ", "\t"):
            i += 1
            continue

        # f-string
        if ch in ("f", "F") and i + 1 < n and seg[i + 1] in ('"', "'"):
            end = _scan_fstring_end(seg, i, seg[i + 1])
            tokens.append(("FSTRING", seg[i:end]))
            i = end
            continue

        # normal string
        if ch in ('"', "'"):
            end = _scan_string_end(seg, i, ch)
            tokens.append(("STRING", seg[i:end]))
            i = end
            continue

        # number (including hex/bin/oct and scientific notation like 1.5e-4)
        if ch.isdigit():
            j = i
            if seg[j] == "0" and j + 1 < n and seg[j + 1] in ("x", "X", "b", "B", "o", "O"):
                j += 2
                while j < n and (seg[j].isalnum() or seg[j] == "_"):
                    j += 1
            else:
                has_dot = False
                while j < n:
                    c = seg[j]
                    if c.isdigit() or c == "_":
                        j += 1
                    elif c == "." and not has_dot and j + 1 < n and seg[j + 1].isdigit():
                        has_dot = True
                        j += 1
                    else:
                        break
                if j < n and seg[j] in ("e", "E"):
                    if j + 1 < n and (
                        seg[j + 1].isdigit()
                        or (seg[j + 1] in ("+", "-") and j + 2 < n and seg[j + 1 + 1].isdigit())
                    ):
                        j += 1
                        if seg[j] in ("+", "-"):
                            j += 1
                        while j < n and (seg[j].isdigit() or seg[j] == "_"):
                            j += 1
            tokens.append(("NUMBER", seg[i:j]))
            i = j
            continue

        # identifier / keyword
        if ch.isalpha() or ch == "_":
            j = i + 1
            while j < n and (seg[j].isalnum() or seg[j] == "_"):
                j += 1
            tokens.append(("IDENT", seg[i:j]))
            i = j
            continue

        # two-char operator
        if i + 1 < n and seg[i : i + 2] in _TWO_CHAR_OPS:
            tokens.append(("OP", seg[i : i + 2]))
            i += 2
            continue

        # one-char operator
        if ch in _ONE_CHAR_OPS:
            tokens.append(("OP", ch))
            i += 1
            continue

        # punctuation
        if ch in _SINGLE_PUNCT:
            tokens.append(("PUNCT", ch))
            i += 1
            continue

        # fallback unknown char: preserve verbatim
        tokens.append(("OTHER", ch))
        i += 1

    return tokens


def _split_code_and_comment(line: str) -> Tuple[str, str, str]:
    """Split a line into (leading_indent, code_segment, trailing_comment_with_leading_space)."""
    stripped_leading = line.lstrip(" ")
    indent = line[: len(line) - len(stripped_leading)]
    n = len(stripped_leading)
    i = 0
    while i < n:
        ch = stripped_leading[i]
        if ch in ("f", "F") and i + 1 < n and stripped_leading[i + 1] in ('"', "'"):
            i = _scan_fstring_end(stripped_leading, i, stripped_leading[i + 1])
            continue
        if ch in ('"', "'"):
            i = _scan_string_end(stripped_leading, i, ch)
            continue
        if ch == "#":
            raw_code = stripped_leading[:i]
            ws_before = raw_code[len(raw_code.rstrip(" ")) :]
            code_part = raw_code.rstrip(" ")
            comment_part = stripped_leading[i:].rstrip()
            if code_part and not ws_before:
                ws_before = " "
            return indent, code_part, (ws_before + comment_part if code_part else comment_part)
        i += 1
    return indent, stripped_leading.rstrip(), ""


def _format_tokens(tokens: List[Tuple[str, str]], container_stack: List[str]) -> str:
    if not tokens:
        return ""

    # Determine line-level statement keyword when at top-level container depth
    stmt_kw = tokens[0][1] if (not container_stack and tokens[0][0] == "IDENT") else ""
    seen_send_arrow = False

    out: List[str] = []
    n = len(tokens)

    for idx, (kind, text) in enumerate(tokens):
        prev_kind, prev_text = tokens[idx - 1] if idx > 0 else ("", "")
        prev2_kind, prev2_text = tokens[idx - 2] if idx > 1 else ("", "")
        next_kind, next_text = tokens[idx + 1] if idx + 1 < n else ("", "")

        if stmt_kw == "send" and kind == "OP" and text == "->":
            seen_send_arrow = True

        # Determine special syntactic roles
        is_kwarg_eq = False
        if kind == "OP" and text == "=" and prev_kind == "IDENT":
            top_container = container_stack[-1] if container_stack else ""
            if top_container == "(" and prev2_text in ("(", ",", ""):
                is_kwarg_eq = True
            elif stmt_kw == "budget":
                is_kwarg_eq = True
            elif stmt_kw == "send" and seen_send_arrow:
                is_kwarg_eq = True

        is_compound_unit_slash = False
        if kind == "OP" and text == "/" and prev_kind == "IDENT" and next_kind == "IDENT":
            if (prev_text == "m" and next_text in ("s", "s2")) or (prev_text == "km" and next_text == "h"):
                if prev2_kind == "NUMBER" or prev2_text in (":", "->"):
                    is_compound_unit_slash = True

        is_unary_sign = False
        if kind == "OP" and text in ("-", "+"):
            if idx == 0:
                is_unary_sign = True
            elif prev_kind == "OP":
                is_unary_sign = True
            elif prev_kind == "PUNCT" and prev_text in ("(", "[", "{", ",", ":"):
                is_unary_sign = True
            elif prev_kind == "IDENT" and prev_text in _UNARY_PREV_KEYWORDS:
                is_unary_sign = True

        is_slice_colon = (
            kind == "PUNCT"
            and text == ":"
            and bool(container_stack)
            and container_stack[-1] == "["
        )

        # Decide whether to emit a space BEFORE current token
        need_space = False
        if idx > 0:
            # Never space after unary sign, '.', '@', '(', '[', '{', or slice ':'
            prev_was_unary = (
                prev_kind == "OP"
                and prev_text in ("-", "+")
                and (
                    idx - 1 == 0
                    or tokens[idx - 2][0] == "OP"
                    or (tokens[idx - 2][0] == "PUNCT" and tokens[idx - 2][1] in ("(", "[", "{", ",", ":"))
                    or (tokens[idx - 2][0] == "IDENT" and tokens[idx - 2][1] in _UNARY_PREV_KEYWORDS)
                )
            )
            prev_was_slice_colon = (
                prev_kind == "PUNCT"
                and prev_text == ":"
                and bool(container_stack)
                and container_stack[-1] == "["
            )
            prev_was_kwarg_eq = (
                prev_kind == "OP"
                and prev_text == "="
                and (
                    (bool(container_stack) and container_stack[-1] == "(" and (idx - 2 >= 0 and tokens[idx - 2][0] == "IDENT") and (idx - 3 < 0 or tokens[idx - 3][1] in ("(", ",")))
                    or (stmt_kw == "budget" and idx - 2 >= 0 and tokens[idx - 2][0] == "IDENT")
                    or (stmt_kw == "send" and seen_send_arrow and idx - 2 >= 0 and tokens[idx - 2][0] == "IDENT")
                )
            )
            prev_was_unit_slash = (
                prev_kind == "OP"
                and prev_text == "/"
                and prev2_kind == "IDENT"
                and kind == "IDENT"
                and ((prev2_text == "m" and text in ("s", "s2")) or (prev2_text == "km" and text == "h"))
                and (idx - 3 >= 0 and (tokens[idx - 3][0] == "NUMBER" or tokens[idx - 3][1] in (":", "->")))
            )

            if (
                prev_was_unary
                or prev_was_slice_colon
                or prev_was_kwarg_eq
                or prev_was_unit_slash
                or (prev_kind == "PUNCT" and prev_text in (".", "@", "(", "[", "{"))
            ):
                need_space = False
            elif kind == "PUNCT" and text in (",", ":", ".", ")", "]", "}"):
                need_space = False
            elif is_kwarg_eq or is_compound_unit_slash or is_slice_colon:
                need_space = False
            elif kind == "PUNCT" and text == "(":
                need_space = (
                    (prev_kind == "IDENT" and prev_text in _KEYWORDS_SPACE_BEFORE_PAREN)
                    or prev_kind == "OP"
                    or (prev_kind == "PUNCT" and prev_text in (",", ":"))
                )
            elif kind == "PUNCT" and text == "[":
                need_space = (
                    (prev_kind == "IDENT" and prev_text in _KEYWORDS_SPACE_BEFORE_BRACKET)
                    or prev_kind == "OP"
                    or (prev_kind == "PUNCT" and prev_text in (",", ":"))
                )
            elif kind == "PUNCT" and text == "{":
                need_space = (
                    prev_kind in ("IDENT", "OP")
                    or (prev_kind == "PUNCT" and prev_text in (",", ":"))
                )
            elif is_unary_sign:
                need_space = True
            else:
                need_space = True

        if need_space:
            out.append(" ")
        out.append(text)

        # Update container stack
        if kind == "PUNCT":
            if text in ("(", "[", "{"):
                container_stack.append(text)
            elif text in (")", "]", "}"):
                expected_open = {")": "(", "]": "[", "}": "{"}[text]
                if container_stack and container_stack[-1] == expected_open:
                    container_stack.pop()

    return "".join(out)


def format_source(source: str) -> str:
    raw_lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: List[str] = []
    blank_run = 0
    container_stack: List[str] = []

    for line in raw_lines:
        expanded = line.expandtabs(4).rstrip()
        if expanded == "":
            blank_run += 1
            if blank_run <= 1 and out:
                out.append("")
            continue
        blank_run = 0
        indent, code_part, comment_part = _split_code_and_comment(expanded)
        if code_part:
            tokens = _tokenize_code_segment(code_part)
            formatted_code = _format_tokens(tokens, container_stack)
            out.append(f"{indent}{formatted_code}{comment_part}")
        else:
            out.append(f"{indent}{comment_part}")

    while out and out[-1] == "":
        out.pop()

    return ("\n".join(out) + "\n") if out else ""


def format_file(path: str, check_only: bool = False) -> bool:
    """Format a .mj file in place (or check only). Returns True if file is already formatted."""
    with open(path, "r", encoding="utf-8") as f:
        original = f.read()
    formatted = format_source(original)
    if original == formatted:
        return True
    if not check_only:
        with open(path, "w", encoding="utf-8") as f:
            f.write(formatted)
    return False


def _fix_code_segment(code: str) -> str:
    """Apply deterministic AI/dialect fixes to a code segment (outside strings/f-strings/comments)."""
    n = len(code)
    out: List[str] = []
    i = 0
    at_stmt_start = True

    while i < n:
        ch = code[i]
        # Skip strings and f-strings verbatim
        if ch in ("f", "F") and i + 1 < n and code[i + 1] in ('"', "'"):
            end = _scan_fstring_end(code, i, code[i + 1])
            out.append(code[i:end])
            i = end
            at_stmt_start = False
            continue
        if ch in ('"', "'"):
            end = _scan_string_end(code, i, ch)
            out.append(code[i:end])
            i = end
            at_stmt_start = False
            continue

        # Three-char operators: ===, !==
        if code[i : i + 3] == "===":
            out.append("==")
            i += 3
            at_stmt_start = False
            continue
        if code[i : i + 3] == "!==":
            out.append("!=")
            i += 3
            at_stmt_start = False
            continue

        # Logical operators: && -> and, || -> or (ensure spaces around adjacent idents/numbers/parens without double-spacing)
        if code[i : i + 2] in ("&&", "||"):
            kw = "and" if code[i : i + 2] == "&&" else "or"
            prev_ch = out[-1][-1] if (out and out[-1]) else ""
            if prev_ch and (prev_ch.isalnum() or prev_ch in ("_", ")", "]", '"', "'")):
                out.append(" ")
            out.append(kw)
            i += 2
            if i < n and (code[i].isalnum() or code[i] in ("_", "(", "[", '"', "'")):
                out.append(" ")
            at_stmt_start = False
            continue

        # Identifiers: def -> fn (at statement start), True/False/None -> true/false/none (not after '.')
        if ch.isalpha() or ch == "_":
            j = i + 1
            while j < n and (code[j].isalnum() or code[j] == "_"):
                j += 1
            ident = code[i:j]
            prev_non_ws = "".join(out).rstrip()
            after_dot = prev_non_ws.endswith(".")
            if ident == "def" and at_stmt_start and j < n and code[j] in (" ", "\t"):
                out.append("fn")
            elif not after_dot and ident == "True":
                out.append("true")
            elif not after_dot and ident == "False":
                out.append("false")
            elif not after_dot and ident == "None":
                out.append("none")
            else:
                out.append(ident)
            i = j
            at_stmt_start = False
            continue

        if ch in (" ", "\t"):
            out.append(ch)
            i += 1
            continue

        out.append(ch)
        i += 1
        at_stmt_start = False

    # Remove trailing semicolon(s)
    fixed = "".join(out).rstrip()
    while fixed.endswith(";"):
        fixed = fixed[:-1].rstrip()
    return fixed


def fix_source(source: str) -> str:
    """Apply deterministic non-destructive fixes for common AI/Python/JS syntax slips."""
    raw_lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: List[str] = []
    for line in raw_lines:
        expanded = line.expandtabs(4)
        indent, code_part, comment_part = _split_code_and_comment(expanded)
        if code_part:
            fixed_code = _fix_code_segment(code_part)
            out.append(f"{indent}{fixed_code}{comment_part}".rstrip())
        else:
            out.append(expanded.rstrip())

    while out and out[-1] == "":
        out.pop()
    return ("\n".join(out) + "\n") if out else ""


def unified_diff(original: str, fixed: str, path: str = "file.mj") -> str:
    return "".join(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            fixed.splitlines(keepends=True),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
        )
    )


def fix_file(path: str, write: bool = False) -> Tuple[bool, str]:
    """Fix a .mj file. Returns (changed, diff_text)."""
    with open(path, "r", encoding="utf-8") as f:
        original = f.read()
    fixed = fix_source(original)
    if original == fixed:
        return False, ""
    diff = unified_diff(original, fixed, path=path)
    if write:
        with open(path, "w", encoding="utf-8") as f:
            f.write(fixed)
    return True, diff
