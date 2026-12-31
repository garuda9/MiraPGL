from typing import List, Optional, Tuple
from .diagnostics import extract_source_line
from .runtime import MyraPGLError, UNIT_ALIASES, UNIT_DEFS
from .tokens import KEYWORDS, Token, TokenType


class LexerError(MyraPGLError):
    default_code = "PYR-ERR-0010"
    default_category = "SYNTAX"


# Derived from single source of truth: spec/units.json (via runtime.py)
UNIT_TOKENS = set(UNIT_DEFS.keys()) | set(UNIT_ALIASES.keys())


class Lexer:
    def __init__(self, source: str):
        self.source = source.replace("\r\n", "\n").replace("\r", "\n")
        self.length = len(self.source)
        self.pos = 0
        self.line = 1
        self.col = 1
        self.indent_stack: List[int] = [0]
        self.paren_depth = 0
        self.tokens: List[Token] = []

    def _error(self, message: str, line: int, col: int, hint: str = "") -> LexerError:
        src_line = extract_source_line(self.source, line)
        return LexerError(
            f"Line {line}: {message}",
            line=line,
            col=col,
            end_col=col + 1,
            hint=hint,
            source_line=src_line,
        )

    def peek(self, offset: int = 0) -> str:
        idx = self.pos + offset
        if idx >= self.length:
            return ""
        return self.source[idx]

    def advance(self) -> str:
        ch = self.source[self.pos]
        self.pos += 1
        if ch == "\n":
            self.line += 1
            self.col = 1
        else:
            self.col += 1
        return ch

    def tokenize(self) -> List[Token]:
        at_line_start = True

        while self.pos < self.length:
            ch = self.peek()

            if at_line_start and self.paren_depth == 0:
                spaces = 0
                while self.peek() in (" ", "\t"):
                    spaces += 4 if self.peek() == "\t" else 1
                    self.advance()

                # Skip blank lines and comment-only lines
                if self.peek() == "\n":
                    self.advance()
                    continue
                if self.peek() == "#":
                    while self.peek() not in ("\n", ""):
                        if self.peek() == "\x00":
                            raise self._error(
                                "Unexpected NUL byte ('\\x00') in comment",
                                self.line,
                                self.col,
                                hint="Remove NUL bytes from source code.",
                            )
                        self.advance()
                    continue
                if self.peek() == "":
                    break
                if self.peek() == "\x00":
                    raise self._error(
                        "Unexpected NUL byte ('\\x00') in source",
                        self.line,
                        self.col,
                        hint="Remove NUL bytes from source code.",
                    )

                current_indent = self.indent_stack[-1]
                if spaces > current_indent:
                    self.indent_stack.append(spaces)
                    self.tokens.append(Token(TokenType.INDENT, spaces, self.line, self.col))
                elif spaces < current_indent:
                    while spaces < self.indent_stack[-1]:
                        self.indent_stack.pop()
                        self.tokens.append(Token(TokenType.DEDENT, spaces, self.line, self.col))
                    if spaces != self.indent_stack[-1]:
                        raise self._error(
                            f"Inconsistent indentation ({spaces} spaces)",
                            self.line,
                            self.col,
                            hint="Align indentation with an enclosing block level (4 spaces per level).",
                        )

                at_line_start = False

            ch = self.peek()
            if ch == "":
                break
            if ch == "\x00":
                raise self._error(
                    "Unexpected NUL byte ('\\x00') in source",
                    self.line,
                    self.col,
                    hint="Remove NUL bytes from source code.",
                )

            if ch in (" ", "\t"):
                self.advance()
                continue

            if ch == "#":
                while self.peek() not in ("\n", ""):
                    if self.peek() == "\x00":
                        raise self._error(
                            "Unexpected NUL byte ('\\x00') in comment",
                            self.line,
                            self.col,
                            hint="Remove NUL bytes from source code.",
                        )
                    self.advance()
                continue

            if ch == "\n":
                self.advance()
                if self.paren_depth == 0:
                    if self.tokens and self.tokens[-1].type not in (TokenType.NEWLINE, TokenType.INDENT, TokenType.DEDENT):
                        self.tokens.append(Token(TokenType.NEWLINE, "\n", self.line - 1, 1))
                    at_line_start = True
                continue

            # F-strings: f"..." or f'...'
            if ch in ("f", "F") and self.peek(1) in ('"', "'"):
                self.tokens.append(self._read_fstring())
                continue

            # Numbers
            if ch.isdigit():
                self.tokens.append(self._read_number())
                continue

            # Strings
            if ch in ('"', "'"):
                self.tokens.append(self._read_string())
                continue

            # Identifiers / Keywords
            if ch.isalpha() or ch == "_":
                self.tokens.append(self._read_ident())
                continue

            # Two-char operators
            two = ch + self.peek(1)
            two_map = {
                "->": TokenType.ARROW,
                "=>": TokenType.FAT_ARROW,
                "==": TokenType.EQEQ,
                "!=": TokenType.NEQ,
                "<=": TokenType.LTE,
                ">=": TokenType.GTE,
                "+-": TokenType.PLUS_MINUS,
                "**": TokenType.POW,
                "//": TokenType.FLOORDIV,
                "+=": TokenType.PLUSEQ,
                "-=": TokenType.MINUSEQ,
                "*=": TokenType.STAREQ,
                "/=": TokenType.SLASHEQ,
            }
            if two in two_map:
                start_col = self.col
                self.tokens.append(Token(two_map[two], two, self.line, start_col, end_col=start_col + 2))
                self.advance()
                self.advance()
                continue

            # Single-char tokens
            single_map = {
                "(": TokenType.LPAREN,
                ")": TokenType.RPAREN,
                "[": TokenType.LBRACKET,
                "]": TokenType.RBRACKET,
                "{": TokenType.LBRACE,
                "}": TokenType.RBRACE,
                ":": TokenType.COLON,
                ",": TokenType.COMMA,
                ".": TokenType.DOT,
                "@": TokenType.AT,
                "+": TokenType.PLUS,
                "-": TokenType.MINUS,
                "*": TokenType.STAR,
                "/": TokenType.SLASH,
                "%": TokenType.PERCENT,
                "=": TokenType.EQ,
                "<": TokenType.LT,
                ">": TokenType.GT,
            }
            if ch in single_map:
                ttype = single_map[ch]
                if ttype in (TokenType.LPAREN, TokenType.LBRACKET, TokenType.LBRACE):
                    self.paren_depth += 1
                elif ttype in (TokenType.RPAREN, TokenType.RBRACKET, TokenType.RBRACE):
                    self.paren_depth = max(0, self.paren_depth - 1)
                start_col = self.col
                self.tokens.append(Token(ttype, ch, self.line, start_col, end_col=start_col + 1))
                self.advance()
                continue

            raise self._error(
                f"Col {self.col}: Unexpected character {ch!r}",
                self.line,
                self.col,
                hint=f"Remove or quote unexpected character {ch!r}.",
            )

        if self.tokens and self.tokens[-1].type not in (TokenType.NEWLINE, TokenType.DEDENT):
            self.tokens.append(Token(TokenType.NEWLINE, "\n", self.line, self.col))

        while len(self.indent_stack) > 1:
            self.indent_stack.pop()
            self.tokens.append(Token(TokenType.DEDENT, 0, self.line, self.col))

        self.tokens.append(Token(TokenType.EOF, None, self.line, self.col))
        return self.tokens

    def _read_number(self) -> Token:
        start_line, start_col = self.line, self.col

        # Hex (0x...), Binary (0b...), Octal (0o...)
        if self.peek() == "0" and self.peek(1) in ("x", "X", "b", "B", "o", "O"):
            prefix = self.advance() + self.advance()
            base_char = prefix[1].lower()
            valid = {
                "x": "0123456789abcdefABCDEF",
                "b": "01",
                "o": "01234567",
            }[base_char]
            base = {"x": 16, "b": 2, "o": 8}[base_char]
            digits = []
            while self.peek() in valid or self.peek() == "_":
                c = self.advance()
                if c != "_":
                    digits.append(c)
            if not digits:
                raise self._error(
                    f"Invalid {prefix} integer literal",
                    start_line,
                    start_col,
                    hint="Provide at least one valid digit after the base prefix.",
                )
            return Token(TokenType.NUMBER, int("".join(digits), base), start_line, start_col, end_col=self.col)

        num_str = []
        has_dot = False
        has_exp = False
        while self.peek().isdigit() or (self.peek() == "." and not has_dot and not has_exp and self.peek(1).isdigit()) or self.peek() == "_":
            ch = self.advance()
            if ch == "_":
                continue
            if ch == ".":
                has_dot = True
            num_str.append(ch)

        # Scientific notation: e.g., 1.5e-4, 3e8, 2E+3
        if self.peek() in ("e", "E"):
            nxt = self.peek(1)
            nxt2 = self.peek(2)
            if nxt.isdigit() or (nxt in ("+", "-") and nxt2.isdigit()):
                has_exp = True
                num_str.append(self.advance())  # e/E
                if self.peek() in ("+", "-"):
                    num_str.append(self.advance())
                while self.peek().isdigit() or self.peek() == "_":
                    c = self.advance()
                    if c != "_":
                        num_str.append(c)

        raw = "".join(num_str)
        val = float(raw) if (has_dot or has_exp) else int(raw)
        return Token(TokenType.NUMBER, val, start_line, start_col, end_col=self.col)

    def _read_string(self) -> Token:
        start_line, start_col = self.line, self.col
        quote = self.advance()
        chars = []
        esc_map = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', "'": "'"}
        while self.peek() != quote:
            ch = self.peek()
            if ch == "":
                raise self._error(
                    "Unterminated string literal",
                    start_line,
                    start_col,
                    hint=f"Add a closing {quote} quote.",
                )
            if ch == "\x00":
                raise self._error(
                    "Unexpected NUL byte ('\\x00') in string literal",
                    self.line,
                    self.col,
                    hint="Use an escape sequence or remove the NUL byte.",
                )
            if ch == "\\":
                self.advance()
                if self.peek() == "":
                    raise self._error(
                        "Unterminated string literal",
                        start_line,
                        start_col,
                        hint=f"Add a closing {quote} quote.",
                    )
                if self.peek() == "\x00":
                    raise self._error(
                        "Unexpected NUL byte ('\\x00') in string literal",
                        self.line,
                        self.col,
                        hint="Remove the NUL byte from source code.",
                    )
                esc = self.advance()
                chars.append(esc_map.get(esc, esc))
            else:
                chars.append(self.advance())
        self.advance()  # closing quote
        return Token(TokenType.STRING, "".join(chars), start_line, start_col, end_col=self.col)

    def _read_fstring(self) -> Token:
        start_line, start_col = self.line, self.col
        self.advance()  # 'f' or 'F'
        quote = self.advance()
        parts: List[Tuple[bool, str, Optional[str], int, int]] = []
        lit_chars: List[str] = []
        esc_map = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"', "'": "'"}

        while self.peek() != quote:
            ch = self.peek()
            if ch == "":
                raise self._error(
                    "Unterminated f-string literal",
                    start_line,
                    start_col,
                    hint=f"Add a closing {quote} quote.",
                )
            if ch == "\x00":
                raise self._error(
                    "Unexpected NUL byte ('\\x00') in f-string literal",
                    self.line,
                    self.col,
                    hint="Remove the NUL byte from source code.",
                )
            if ch == "\\":
                self.advance()
                if self.peek() == "":
                    raise self._error(
                        "Unterminated f-string literal",
                        start_line,
                        start_col,
                        hint=f"Add a closing {quote} quote.",
                    )
                if self.peek() == "\x00":
                    raise self._error(
                        "Unexpected NUL byte ('\\x00') in f-string literal",
                        self.line,
                        self.col,
                        hint="Remove the NUL byte from source code.",
                    )
                esc = self.advance()
                lit_chars.append(esc_map.get(esc, esc))
                continue
            if ch == "{":
                if self.peek(1) == "{":
                    self.advance()
                    self.advance()
                    lit_chars.append("{")
                    continue
                if lit_chars:
                    parts.append((False, "".join(lit_chars), None, self.line, self.col))
                    lit_chars = []
                self.advance()  # '{'
                expr_line, expr_col = self.line, self.col
                expr_chars: List[str] = []
                fmt_chars: List[str] = []
                in_fmt = False
                brace_depth = 1
                bracket_depth = 0
                in_inner_quote: Optional[str] = None

                while brace_depth > 0:
                    c = self.peek()
                    if c == "":
                        raise self._error(
                            "Unterminated '{...}' in f-string",
                            expr_line,
                            expr_col,
                            hint="Add a matching '}' to close the f-string interpolation.",
                        )
                    if c == "\x00":
                        raise self._error(
                            "Unexpected NUL byte ('\\x00') in f-string expression",
                            self.line,
                            self.col,
                            hint="Remove the NUL byte from source code.",
                        )
                    if in_inner_quote is not None:
                        if c == "\\":
                            target = fmt_chars if in_fmt else expr_chars
                            target.append(self.advance())
                            if self.peek() == "\x00":
                                raise self._error(
                                    "Unexpected NUL byte ('\\x00') in f-string expression",
                                    self.line,
                                    self.col,
                                    hint="Remove the NUL byte from source code.",
                                )
                            if self.peek() != "":
                                target.append(self.advance())
                            continue
                        if c == in_inner_quote:
                            in_inner_quote = None
                        (fmt_chars if in_fmt else expr_chars).append(self.advance())
                        continue

                    if c in ('"', "'"):
                        in_inner_quote = c
                        (fmt_chars if in_fmt else expr_chars).append(self.advance())
                        continue
                    if c == "{":
                        brace_depth += 1
                        (fmt_chars if in_fmt else expr_chars).append(self.advance())
                        continue
                    if c == "}":
                        brace_depth -= 1
                        if brace_depth == 0:
                            self.advance()
                            break
                        (fmt_chars if in_fmt else expr_chars).append(self.advance())
                        continue
                    if c in ("[", "("):
                        bracket_depth += 1
                    elif c in ("]", ")"):
                        bracket_depth = max(0, bracket_depth - 1)
                    elif c == ":" and not in_fmt and brace_depth == 1 and bracket_depth == 0:
                        self.advance()
                        in_fmt = True
                        continue

                    (fmt_chars if in_fmt else expr_chars).append(self.advance())

                expr_src = "".join(expr_chars).strip()
                if not expr_src:
                    raise self._error(
                        "Empty expression '{}' in f-string",
                        expr_line,
                        expr_col,
                        hint="Provide an expression inside {...}, or escape literal braces with '{{}}'.",
                    )
                fmt_spec = "".join(fmt_chars) if in_fmt else None
                parts.append((True, expr_src, fmt_spec, expr_line, expr_col))
                continue

            if ch == "}":
                if self.peek(1) == "}":
                    self.advance()
                    self.advance()
                    lit_chars.append("}")
                    continue
                raise self._error(
                    "Single '}' is not allowed in f-string",
                    self.line,
                    self.col,
                    hint="Escape literal '}' as '}}'.",
                )

            lit_chars.append(self.advance())

        self.advance()  # closing quote
        if lit_chars:
            parts.append((False, "".join(lit_chars), None, self.line, self.col))
        return Token(TokenType.FSTRING, parts, start_line, start_col, end_col=self.col)

    def _read_ident(self) -> Token:
        start_line, start_col = self.line, self.col
        chars = []
        while self.peek().isalnum() or self.peek() == "_":
            chars.append(self.advance())
        word = "".join(chars)
        ttype = KEYWORDS.get(word, TokenType.IDENT)
        if ttype == TokenType.BOOL:
            return Token(ttype, word == "true", start_line, start_col, end_col=self.col)
        if ttype == TokenType.NONE:
            return Token(ttype, None, start_line, start_col, end_col=self.col)
        return Token(ttype, word, start_line, start_col, end_col=self.col)
