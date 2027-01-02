from typing import Dict, List, Optional, Tuple
from . import ast_nodes as ast
from .diagnostics import extract_source_line
from .lexer import Lexer, UNIT_TOKENS
from .runtime import MiraPGLError
from .tokens import Token, TokenType


class ParseError(MiraPGLError):
    default_code = "PYR-ERR-0011"
    default_category = "PARSE"


class Parser:
    MAX_DEPTH = 64

    def __init__(self, tokens: List[Token], source: str = ""):
        self.tokens = tokens
        self.source = source
        self.pos = 0
        self._depth = 0

    def _error(self, message: str, tok: Optional[Token] = None, hint: str = "") -> ParseError:
        t = tok or self.current()
        src_line = extract_source_line(self.source, t.line)
        return ParseError(
            f"Line {t.line}: {message}",
            line=t.line,
            col=t.col,
            end_col=t.end_col or (t.col + 1),
            hint=hint,
            source_line=src_line,
        )

    def current(self) -> Token:
        return self.tokens[self.pos]

    def peek(self, offset: int = 1) -> Token:
        idx = self.pos + offset
        if idx >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[idx]

    def advance(self) -> Token:
        tok = self.tokens[self.pos]
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return tok

    def match(self, *types: TokenType) -> Optional[Token]:
        if self.current().type in types:
            return self.advance()
        return None

    def expect(self, ttype: TokenType, msg: str = "") -> Token:
        tok = self.current()
        if tok.type != ttype:
            hint = msg or f"Expected {ttype.name}, got {tok.type.name} ({tok.value!r})"
            raise self._error(hint, tok)
        return self.advance()

    def skip_newlines(self):
        while self.match(TokenType.NEWLINE):
            pass

    def _parse_type_annotation(self) -> str:
        tok = self.expect(TokenType.IDENT, "Expected type or unit annotation")
        tname = str(tok.value)
        if self.current().type == TokenType.SLASH and self.peek().type == TokenType.IDENT:
            self.advance()
            denom = str(self.advance().value)
            tname = f"{tname}/{denom}"
        return tname

    def parse(self) -> ast.Program:
        stmts: List[ast.Node] = []
        try:
            self.skip_newlines()
            while self.current().type != TokenType.EOF:
                stmts.append(self.parse_stmt())
                self.skip_newlines()
        except RecursionError as exc:
            raise self._error(
                "Maximum syntax nesting depth exceeded",
                hint="Simplify deeply nested expressions or blocks.",
            ) from exc
        return ast.Program(line=1, body=stmts)

    def parse_block(self) -> List[ast.Node]:
        # Colon ':' is optional so clean colon-free blocks (if x > 5 / else) work natively
        self.match(TokenType.COLON)
        self.expect(TokenType.NEWLINE, "Expected newline after block header")
        self.skip_newlines()
        self.expect(TokenType.INDENT, "Expected indented block")
        stmts: List[ast.Node] = []
        while self.current().type not in (TokenType.DEDENT, TokenType.EOF):
            stmts.append(self.parse_stmt())
            self.skip_newlines()
        self.expect(TokenType.DEDENT, "Expected end of indented block")
        return stmts

    def parse_stmt(self) -> ast.Node:
        self._depth += 1
        if self._depth > self.MAX_DEPTH:
            self._depth -= 1
            raise self._error(
                "Maximum syntax nesting depth exceeded",
                hint="Simplify deeply nested expressions or blocks.",
            )
        try:
            return self._parse_stmt_inner()
        finally:
            self._depth -= 1

    def _parse_stmt_inner(self) -> ast.Node:
        tok = self.current()

        # Decorators on functions
        if tok.type == TokenType.AT:
            decorators = []
            while self.match(TokenType.AT):
                dec = self.expect(TokenType.IDENT, "Expected decorator name")
                decorators.append(dec.value)
                self.skip_newlines()
            if self.current().type == TokenType.FN:
                return self.parse_fn_def(decorators)
            raise self._error("Decorators are only supported on 'fn' definitions", tok)

        if tok.type == TokenType.LET:
            return self.parse_let(is_const=False)
        if tok.type == TokenType.CONST:
            return self.parse_let(is_const=True)
        if tok.type == TokenType.CREATE:
            self.advance()
            if self.match(TokenType.VARIABLE):
                return self.parse_create_binding(tok.line, is_const=False)
            if self.match(TokenType.CONSTANT):
                return self.parse_create_binding(tok.line, is_const=True)
            raise self._error("Expected 'variable' or 'constant' after 'create'", tok)
        if tok.type == TokenType.UPDATE:
            self.advance()
            target = self.parse_expr()
            if ctok := self.match(TokenType.PLUSEQ, TokenType.MINUSEQ, TokenType.STAREQ, TokenType.SLASHEQ):
                value = self.parse_expr()
                self.match(TokenType.NEWLINE)
                return ast.CompoundAssignStmt(line=tok.line, col=tok.col, target=target, op=ctok.value, value=value)
            self.expect(TokenType.EQ, "Expected '=' in update statement")
            value = self.parse_expr()
            self.match(TokenType.NEWLINE)
            return ast.AssignStmt(line=tok.line, col=tok.col, target=target, value=value)
        if tok.type == TokenType.SHOW:
            self.advance()
            args: List[ast.Node] = [self.parse_expr()]
            while self.match(TokenType.COMMA):
                if self.current().type in (TokenType.NEWLINE, TokenType.EOF):
                    break
                args.append(self.parse_expr())
            self.match(TokenType.NEWLINE)
            return ast.ExprStmt(
                line=tok.line,
                col=tok.col,
                expr=ast.Call(line=tok.line, col=tok.col, callee=ast.Ident(line=tok.line, name="print"), args=args),
            )
        if tok.type == TokenType.FN:
            return self.parse_fn_def([])
        if tok.type == TokenType.RETURN:
            return self.parse_return()
        if tok.type == TokenType.BREAK:
            self.advance()
            self.match(TokenType.NEWLINE)
            return ast.BreakStmt(line=tok.line, col=tok.col)
        if tok.type == TokenType.CONTINUE:
            self.advance()
            self.match(TokenType.NEWLINE)
            return ast.ContinueStmt(line=tok.line, col=tok.col)
        if tok.type == TokenType.FAIL:
            self.advance()
            msg = self.parse_expr()
            self.match(TokenType.NEWLINE)
            return ast.FailStmt(line=tok.line, col=tok.col, message=msg)
        if tok.type == TokenType.REQUIRE:
            return self.parse_contract(is_require=True)
        if tok.type == TokenType.ENSURE:
            return self.parse_contract(is_require=False)
        if tok.type == TokenType.IF:
            return self.parse_if()
        if tok.type == TokenType.WHILE:
            return self.parse_while()
        if tok.type == TokenType.FOR:
            return self.parse_for()
        if tok.type == TokenType.MATCH:
            return self.parse_match()
        if tok.type == TokenType.TRY:
            return self.parse_try()
        if tok.type == TokenType.IMPORT:
            return self.parse_import()
        if tok.type == TokenType.BUDGET:
            return self.parse_budget()
        if tok.type == TokenType.MISSION:
            return self.parse_mission()
        if tok.type == TokenType.SEND:
            return self.parse_send()

        # Contextual keywords: struct, use, test
        if tok.type == TokenType.IDENT and tok.value == "struct" and self.peek().type == TokenType.IDENT:
            return self.parse_struct_def()
        if tok.type == TokenType.IDENT and tok.value == "use" and self.peek().type in (TokenType.IDENT, TokenType.STRING):
            return self.parse_use()
        if tok.type == TokenType.IDENT and tok.value == "test" and self.peek().type == TokenType.STRING:
            return self.parse_test_stmt()

        expr = self.parse_expr()
        if self.match(TokenType.EQ):
            value = self.parse_expr()
            self.match(TokenType.NEWLINE)
            return ast.AssignStmt(line=tok.line, col=tok.col, target=expr, value=value)
        if ctok := self.match(TokenType.PLUSEQ, TokenType.MINUSEQ, TokenType.STAREQ, TokenType.SLASHEQ):
            value = self.parse_expr()
            self.match(TokenType.NEWLINE)
            return ast.CompoundAssignStmt(line=tok.line, col=tok.col, target=expr, op=ctok.value, value=value)
        self.match(TokenType.NEWLINE)
        return ast.ExprStmt(line=tok.line, col=tok.col, expr=expr)

    def parse_let(self, is_const: bool) -> ast.LetStmt:
        tok = self.advance()
        name = self.expect(TokenType.IDENT, "Expected variable name").value
        type_hint = None
        if self.match(TokenType.COLON):
            type_hint = self._parse_type_annotation()
        self.expect(TokenType.EQ, "Expected '=' in binding")
        value = self.parse_expr()
        self.match(TokenType.NEWLINE)
        return ast.LetStmt(line=tok.line, col=tok.col, name=name, value=value, is_const=is_const, type_hint=type_hint)

    def parse_create_binding(self, line: int, is_const: bool) -> ast.LetStmt:
        name = self.expect(TokenType.IDENT, "Expected name after 'create variable/constant'").value
        type_hint = None
        if self.match(TokenType.COLON):
            type_hint = self._parse_type_annotation()
        self.expect(TokenType.EQ, "Expected '=' in create statement")
        value = self.parse_expr()
        self.match(TokenType.NEWLINE)
        return ast.LetStmt(line=line, name=name, value=value, is_const=is_const, type_hint=type_hint)

    def parse_fn_def(self, decorators: List[str]) -> ast.FnDef:
        tok = self.expect(TokenType.FN)
        name = self.expect(TokenType.IDENT, "Expected function name").value
        self.expect(TokenType.LPAREN, "Expected '('")
        params: List[str] = []
        param_types: Dict[str, str] = {}
        if self.current().type != TokenType.RPAREN:
            while True:
                if self.current().type == TokenType.RPAREN:
                    break
                p = self.expect(TokenType.IDENT, "Expected parameter name").value
                if self.match(TokenType.COLON):
                    param_types[p] = self._parse_type_annotation()
                params.append(p)
                if not self.match(TokenType.COMMA):
                    break
        self.expect(TokenType.RPAREN, "Expected ')'")
        return_type = None
        if self.match(TokenType.ARROW):
            return_type = self._parse_type_annotation()
        body = self.parse_block()
        return ast.FnDef(
            line=tok.line,
            col=tok.col,
            name=name,
            params=params,
            body=body,
            decorators=decorators,
            param_types=param_types,
            return_type=return_type,
        )

    def parse_struct_def(self) -> ast.StructDef:
        tok = self.advance()  # 'struct'
        name = self.expect(TokenType.IDENT, "Expected struct name").value
        self.match(TokenType.COLON)
        self.expect(TokenType.NEWLINE, "Expected newline after struct header")
        self.skip_newlines()
        self.expect(TokenType.INDENT, "Expected indented struct body")
        fields: List[ast.StructField] = []
        while self.current().type not in (TokenType.DEDENT, TokenType.EOF):
            ftok = self.expect(TokenType.IDENT, "Expected struct field name")
            thint = None
            if self.match(TokenType.COLON):
                thint = self._parse_type_annotation()
            default_val = None
            if self.match(TokenType.EQ):
                default_val = self.parse_expr()
            fields.append(ast.StructField(line=ftok.line, col=ftok.col, name=ftok.value, type_hint=thint, default=default_val))
            self.match(TokenType.NEWLINE)
            self.skip_newlines()
        self.expect(TokenType.DEDENT, "Expected end of struct body")
        return ast.StructDef(line=tok.line, col=tok.col, name=name, fields=fields)

    def parse_import(self) -> ast.ImportStmt:
        tok = self.advance()  # 'import'
        path = None
        package = None
        if self.current().type == TokenType.STRING:
            path = self.advance().value
        elif self.current().type == TokenType.IDENT:
            package = self.advance().value
        else:
            raise self._error("Expected module path string or package name after 'import'", self.current())
        alias = None
        if self.match(TokenType.AS):
            alias = self.expect(TokenType.IDENT, "Expected alias name after 'as'").value
        self.match(TokenType.NEWLINE)
        return ast.ImportStmt(line=tok.line, col=tok.col, path=path, package=package, alias=alias, is_use=(package is not None))

    def parse_use(self) -> ast.ImportStmt:
        tok = self.advance()  # 'use'
        if self.current().type == TokenType.STRING:
            pkg = self.advance().value
        else:
            parts = [self.expect(TokenType.IDENT, "Expected package name after 'use'").value]
            while self.current().type == TokenType.MINUS and self.peek().type == TokenType.IDENT:
                self.advance()
                parts.append(self.advance().value)
            pkg = "-".join(parts)
        alias = None
        if self.match(TokenType.AS):
            alias = self.expect(TokenType.IDENT, "Expected alias name after 'as'").value
        self.match(TokenType.NEWLINE)
        return ast.ImportStmt(line=tok.line, col=tok.col, package=pkg, alias=alias, is_use=True)

    def parse_test_stmt(self) -> ast.TestStmt:
        tok = self.advance()  # 'test'
        name = self.expect(TokenType.STRING, "Expected test name string").value
        body = self.parse_block()
        return ast.TestStmt(line=tok.line, col=tok.col, name=name, body=body)

    def parse_try(self) -> ast.TryStmt:
        tok = self.expect(TokenType.TRY)
        try_body = self.parse_block()
        self.skip_newlines()
        catch_var = None
        catch_body = None
        finally_body = None
        if self.current().type == TokenType.IDENT and self.current().value == "catch":
            self.advance()
            if self.current().type == TokenType.IDENT:
                catch_var = self.advance().value
            catch_body = self.parse_block()
            self.skip_newlines()
        if self.current().type == TokenType.IDENT and self.current().value == "finally":
            self.advance()
            finally_body = self.parse_block()
        if catch_body is None and finally_body is None:
            raise self._error("Expected 'catch' or 'finally' after 'try' block", tok)
        return ast.TryStmt(
            line=tok.line,
            col=tok.col,
            try_body=try_body,
            catch_var=catch_var,
            catch_body=catch_body,
            finally_body=finally_body,
        )

    def parse_return(self) -> ast.ReturnStmt:
        tok = self.advance()
        if self.current().type in (TokenType.NEWLINE, TokenType.DEDENT, TokenType.EOF):
            self.match(TokenType.NEWLINE)
            return ast.ReturnStmt(line=tok.line, col=tok.col, value=None)
        val = self.parse_expr()
        self.match(TokenType.NEWLINE)
        return ast.ReturnStmt(line=tok.line, col=tok.col, value=val)

    def parse_contract(self, is_require: bool):
        tok = self.advance()
        cond = self.parse_expr()
        msg = None
        if self.match(TokenType.COMMA):
            msg = self.parse_expr()
        self.match(TokenType.NEWLINE)
        if is_require:
            return ast.RequireStmt(line=tok.line, col=tok.col, condition=cond, message=msg)
        return ast.EnsureStmt(line=tok.line, col=tok.col, condition=cond, message=msg)

    def parse_if(self) -> ast.IfStmt:
        tok = self.expect(TokenType.IF)
        cond = self.parse_expr()
        body = self.parse_block()
        branches = [(cond, body)]
        else_body = None
        while True:
            if self.match(TokenType.ELIF):
                econd = self.parse_expr()
                ebody = self.parse_block()
                branches.append((econd, ebody))
            elif self.current().type == TokenType.ELSE and self.peek().type == TokenType.IF:
                self.advance()  # else
                self.advance()  # if
                econd = self.parse_expr()
                ebody = self.parse_block()
                branches.append((econd, ebody))
            else:
                break
        if self.match(TokenType.ELSE):
            else_body = self.parse_block()
        return ast.IfStmt(line=tok.line, col=tok.col, branches=branches, else_body=else_body)

    def parse_while(self) -> ast.WhileStmt:
        tok = self.expect(TokenType.WHILE)
        cond = self.parse_expr()
        body = self.parse_block()
        return ast.WhileStmt(line=tok.line, col=tok.col, condition=cond, body=body)

    def parse_for(self) -> ast.ForStmt:
        tok = self.expect(TokenType.FOR)
        var_name = self.expect(TokenType.IDENT, "Expected loop variable").value
        self.expect(TokenType.IN, "Expected 'in'")
        iterable = self.parse_expr()
        body = self.parse_block()
        return ast.ForStmt(line=tok.line, col=tok.col, var_name=var_name, iterable=iterable, body=body)

    def parse_match(self) -> ast.MatchStmt:
        tok = self.expect(TokenType.MATCH)
        subject = self.parse_expr()
        self.expect(TokenType.COLON)
        self.expect(TokenType.NEWLINE)
        self.skip_newlines()
        self.expect(TokenType.INDENT)
        cases: List[Tuple[Optional[ast.Node], List[ast.Node]]] = []
        while self.current().type not in (TokenType.DEDENT, TokenType.EOF):
            if self.current().type == TokenType.IDENT and self.current().value == "_":
                self.advance()
                pattern = None
            else:
                pattern = self.parse_expr()
            self.expect(TokenType.FAT_ARROW, "Expected '=>' in match arm")
            if self.current().type == TokenType.NEWLINE:
                self.advance()
                self.expect(TokenType.INDENT)
                arm_body = []
                while self.current().type not in (TokenType.DEDENT, TokenType.EOF):
                    arm_body.append(self.parse_stmt())
                    self.skip_newlines()
                self.expect(TokenType.DEDENT)
            else:
                arm_body = [self.parse_stmt()]
            cases.append((pattern, arm_body))
            self.skip_newlines()
        self.expect(TokenType.DEDENT)
        return ast.MatchStmt(line=tok.line, col=tok.col, subject=subject, cases=cases)

    def parse_budget(self) -> ast.BudgetStmt:
        tok = self.expect(TokenType.BUDGET)
        energy = None
        steps = None
        while self.current().type == TokenType.IDENT:
            key = self.advance().value
            self.expect(TokenType.EQ, "Expected '=' after budget parameter")
            val = self.parse_expr()
            if key == "energy":
                energy = val
            elif key == "steps":
                steps = val
            else:
                raise self._error(f"Unknown budget parameter '{key}' (use 'energy' or 'steps')", tok)
            self.match(TokenType.COMMA)
        body = self.parse_block()
        return ast.BudgetStmt(line=tok.line, col=tok.col, energy=energy, steps=steps, body=body)

    def parse_mission(self) -> ast.MissionStmt:
        tok = self.expect(TokenType.MISSION)
        name_tok = self.current()
        if name_tok.type == TokenType.STRING:
            name = self.advance().value
        elif name_tok.type == TokenType.IDENT:
            name = self.advance().value
        else:
            raise self._error("Expected mission name", tok)
        body = self.parse_block()
        return ast.MissionStmt(line=tok.line, col=tok.col, name=name, body=body)

    def parse_send(self) -> ast.SendStmt:
        # send <payload> -> <channel> [priority=<n>] [ttl=<qty>]
        tok = self.expect(TokenType.SEND)
        payload = self.parse_expr()
        self.expect(TokenType.ARROW, "Expected '->' after send payload")
        channel = self.parse_expr()
        priority = None
        ttl = None
        while self.current().type == TokenType.IDENT:
            key = self.advance().value
            self.expect(TokenType.EQ, f"Expected '=' after '{key}'")
            val = self.parse_expr()
            if key == "priority":
                priority = val
            elif key == "ttl":
                ttl = val
            else:
                raise self._error(f"Unknown send option '{key}'", tok)
            self.match(TokenType.COMMA)
        self.match(TokenType.NEWLINE)
        return ast.SendStmt(line=tok.line, col=tok.col, payload=payload, channel=channel, priority=priority, ttl=ttl)

    # ---- Expressions ----

    def parse_expr(self) -> ast.Node:
        self._depth += 1
        if self._depth > self.MAX_DEPTH:
            self._depth -= 1
            raise self._error(
                "Maximum expression nesting depth exceeded",
                hint="Simplify deeply nested parentheses or expressions.",
            )
        try:
            return self.parse_or()
        except RecursionError as exc:
            raise self._error(
                "Maximum expression nesting depth exceeded",
                hint="Simplify deeply nested parentheses or expressions.",
            ) from exc
        finally:
            self._depth -= 1

    def parse_or(self) -> ast.Node:
        left = self.parse_and()
        while self.match(TokenType.OR):
            right = self.parse_and()
            left = ast.BinaryOp(line=left.line, col=left.col, left=left, op="or", right=right)
        return left

    def parse_and(self) -> ast.Node:
        left = self.parse_not()
        while self.match(TokenType.AND):
            right = self.parse_not()
            left = ast.BinaryOp(line=left.line, col=left.col, left=left, op="and", right=right)
        return left

    def parse_not(self) -> ast.Node:
        if self.current().type == TokenType.NOT and self.peek().type != TokenType.IN:
            tok = self.advance()
            return ast.UnaryOp(line=tok.line, col=tok.col, op="not", operand=self.parse_not())
        return self.parse_comparison()

    def parse_comparison(self) -> ast.Node:
        left = self.parse_additive()
        while True:
            if tok := self.match(
                TokenType.EQEQ, TokenType.NEQ, TokenType.LT, TokenType.GT, TokenType.LTE, TokenType.GTE, TokenType.IN
            ):
                right = self.parse_additive()
                left = ast.BinaryOp(line=tok.line, col=tok.col, left=left, op=tok.value, right=right)
            elif self.current().type == TokenType.NOT and self.peek().type == TokenType.IN:
                tok = self.advance()  # not
                self.advance()        # in
                right = self.parse_additive()
                left = ast.BinaryOp(line=tok.line, col=tok.col, left=left, op="not in", right=right)
            else:
                break
        return left

    def parse_additive(self) -> ast.Node:
        left = self.parse_multiplicative()
        while tok := self.match(TokenType.PLUS, TokenType.MINUS):
            right = self.parse_multiplicative()
            left = ast.BinaryOp(line=tok.line, col=tok.col, left=left, op=tok.value, right=right)
        return left

    def parse_multiplicative(self) -> ast.Node:
        left = self.parse_uncertain()
        while tok := self.match(TokenType.STAR, TokenType.SLASH, TokenType.FLOORDIV, TokenType.PERCENT):
            right = self.parse_uncertain()
            left = ast.BinaryOp(line=tok.line, col=tok.col, left=left, op=tok.value, right=right)
        return left

    def parse_uncertain(self) -> ast.Node:
        left = self.parse_unary()
        if tok := self.match(TokenType.PLUS_MINUS):
            right = self.parse_unary()
            return ast.UncertainExpr(line=tok.line, col=tok.col, value=left, tolerance=right)
        return left

    def _parse_signed_number_literal(self) -> ast.NumberLit:
        """Parse ``NUMBER [UNIT]`` into a NumberLit (unit attachment shared with parse_primary)."""
        tok = self.expect(TokenType.NUMBER, "Expected number literal")
        unit = None
        # Check for trailing physical unit literal: 9.8 mps2, 100 km, 500 ms, 42 W, 10 m/s2
        if self.current().type == TokenType.IDENT and self.current().value in UNIT_TOKENS:
            u = self.current().value
            # Special compound form: m/s, m/s2, km/h
            if u == "m" and self.peek().type == TokenType.SLASH and self.peek(2).type == TokenType.IDENT:
                denom = self.peek(2).value
                if denom in ("s", "s2"):
                    self.advance()
                    self.advance()
                    self.advance()
                    unit = "mps" if denom == "s" else "mps2"
                else:
                    unit = self.advance().value
            elif u == "km" and self.peek().type == TokenType.SLASH and self.peek(2).type == TokenType.IDENT and self.peek(2).value == "h":
                self.advance()
                self.advance()
                self.advance()
                unit = "kmh"
            else:
                unit = self.advance().value
        return ast.NumberLit(line=tok.line, col=tok.col, value=tok.value, unit=unit)

    def parse_unary(self) -> ast.Node:
        if tok := self.match(TokenType.MINUS):
            # Negative unit literal: -10 degC == quantity(-10, "degC"), NOT -(10 degC).
            # Negating after unit conversion would corrupt offset units (degC/degF).
            if self.current().type == TokenType.NUMBER:
                start = self.pos
                lit = self._parse_signed_number_literal()
                neg = ast.NumberLit(line=tok.line, col=tok.col, value=-lit.value, unit=lit.unit)
                follow = self.current().type
                if follow not in (TokenType.POW, TokenType.DOT, TokenType.LBRACKET, TokenType.LPAREN):
                    return neg
                if lit.unit is not None and follow == TokenType.DOT:
                    # -10 degC.to("K") converts the reading -10 degC (263.15 K).
                    expr = self.parse_postfix(neg)
                    if self.current().type != TokenType.POW:
                        return expr
                # `**` binds tighter than unary minus: -2 ** 2 == -(2 ** 2) == -4.
                self.pos = start
            return ast.UnaryOp(line=tok.line, col=tok.col, op="-", operand=self.parse_unary())
        if self.match(TokenType.PLUS):
            return self.parse_unary()
        return self.parse_power()

    def parse_power(self) -> ast.Node:
        left = self.parse_postfix()
        if tok := self.match(TokenType.POW):
            right = self.parse_unary()
            return ast.BinaryOp(line=tok.line, col=tok.col, left=left, op="**", right=right)
        return left

    def parse_postfix(self, start: Optional[ast.Node] = None) -> ast.Node:
        expr = start if start is not None else self.parse_primary()
        while True:
            if tok := self.match(TokenType.LPAREN):
                args: List[ast.Node] = []
                kwargs: List[Tuple[str, ast.Node]] = []
                if self.current().type != TokenType.RPAREN:
                    while True:
                        if self.current().type == TokenType.RPAREN:
                            break
                        if self.current().type == TokenType.IDENT and self.peek().type == TokenType.EQ:
                            k = self.advance().value
                            self.advance()
                            kwargs.append((k, self.parse_expr()))
                        else:
                            args.append(self.parse_expr())
                        if not self.match(TokenType.COMMA):
                            break
                self.expect(TokenType.RPAREN, "Expected ')'")
                expr = ast.Call(line=tok.line, col=tok.col, callee=expr, args=args, kwargs=kwargs)
            elif tok := self.match(TokenType.LBRACKET):
                # Index or Slice: target[idx] vs target[start:stop:step]
                if self.match(TokenType.COLON):
                    start = None
                    stop = None
                    step = None
                    if self.current().type not in (TokenType.COLON, TokenType.RBRACKET):
                        stop = self.parse_expr()
                    if self.match(TokenType.COLON):
                        if self.current().type != TokenType.RBRACKET:
                            step = self.parse_expr()
                    self.expect(TokenType.RBRACKET, "Expected ']'")
                    expr = ast.SliceExpr(line=tok.line, col=tok.col, target=expr, start=start, stop=stop, step=step)
                else:
                    first = self.parse_expr()
                    if self.match(TokenType.COLON):
                        stop = None
                        step = None
                        if self.current().type not in (TokenType.COLON, TokenType.RBRACKET):
                            stop = self.parse_expr()
                        if self.match(TokenType.COLON):
                            if self.current().type != TokenType.RBRACKET:
                                step = self.parse_expr()
                        self.expect(TokenType.RBRACKET, "Expected ']'")
                        expr = ast.SliceExpr(line=tok.line, col=tok.col, target=expr, start=first, stop=stop, step=step)
                    else:
                        self.expect(TokenType.RBRACKET, "Expected ']'")
                        expr = ast.IndexExpr(line=tok.line, col=tok.col, target=expr, index=first)
            elif tok := self.match(TokenType.DOT):
                member = self.expect(TokenType.IDENT, "Expected member name after '.'").value
                expr = ast.MemberExpr(line=tok.line, col=tok.col, target=expr, member=member)
            else:
                break
        return expr

    def _is_arrow_lambda(self) -> bool:
        """Unambiguous lookahead: returns True iff current LPAREN starts `(ident, ...) =>`."""
        if self.current().type != TokenType.LPAREN:
            return False
        idx = self.pos + 1
        n = len(self.tokens)
        if idx >= n:
            return False
        if self.tokens[idx].type == TokenType.RPAREN:
            return idx + 1 < n and self.tokens[idx + 1].type == TokenType.FAT_ARROW
        while idx < n:
            if self.tokens[idx].type != TokenType.IDENT:
                return False
            idx += 1
            if idx >= n:
                return False
            if self.tokens[idx].type == TokenType.COMMA:
                idx += 1
                if idx < n and self.tokens[idx].type == TokenType.RPAREN:
                    return idx + 1 < n and self.tokens[idx + 1].type == TokenType.FAT_ARROW
                continue
            if self.tokens[idx].type == TokenType.RPAREN:
                return idx + 1 < n and self.tokens[idx + 1].type == TokenType.FAT_ARROW
            return False
        return False

    def parse_primary(self) -> ast.Node:
        tok = self.current()

        if tok.type == TokenType.NUMBER:
            return self._parse_signed_number_literal()

        if tok.type == TokenType.STRING:
            self.advance()
            return ast.StringLit(line=tok.line, col=tok.col, value=tok.value)

        if tok.type == TokenType.FSTRING:
            self.advance()
            parsed_parts: List[Tuple[bool, object, Optional[str]]] = []
            for is_expr, text, fmt_spec, eline, ecol in tok.value:
                if not is_expr:
                    parsed_parts.append((False, text, None))
                else:
                    sub_tokens = Lexer(text).tokenize()
                    sub_parser = Parser(sub_tokens, source=text)
                    sub_parser._depth = self._depth
                    expr_node = sub_parser.parse_expr()
                    if sub_parser.current().type not in (TokenType.NEWLINE, TokenType.EOF):
                        raise self._error(
                            f"Invalid expression in f-string interpolation: {text!r}",
                            tok,
                        )
                    expr_node.line = eline
                    parsed_parts.append((True, expr_node, fmt_spec))
            return ast.FStringExpr(line=tok.line, col=tok.col, parts=parsed_parts)

        if tok.type == TokenType.BOOL:
            self.advance()
            return ast.BoolLit(line=tok.line, col=tok.col, value=tok.value)

        if tok.type == TokenType.NONE:
            self.advance()
            return ast.NoneLit(line=tok.line, col=tok.col)

        if tok.type == TokenType.RECEIVE:
            self.advance()
            channel = self.parse_primary()
            return ast.ReceiveExpr(line=tok.line, col=tok.col, channel=channel)

        if tok.type == TokenType.FN:
            # Inline lambda expression: fn(x, y): expr
            self.advance()
            self.expect(TokenType.LPAREN, "Expected '(' in lambda expression")
            params: List[str] = []
            if self.current().type != TokenType.RPAREN:
                while True:
                    if self.current().type == TokenType.RPAREN:
                        break
                    p = self.expect(TokenType.IDENT, "Expected lambda parameter name").value
                    if self.match(TokenType.COLON):
                        self._parse_type_annotation()
                    params.append(p)
                    if not self.match(TokenType.COMMA):
                        break
            self.expect(TokenType.RPAREN, "Expected ')'")
            if self.match(TokenType.ARROW):
                self._parse_type_annotation()
            self.expect(TokenType.COLON, "Expected ':' in inline lambda fn(params): expr")
            body = self.parse_expr()
            return ast.LambdaExpr(line=tok.line, col=tok.col, params=params, body=body)

        if tok.type == TokenType.IDENT:
            self.advance()
            return ast.Ident(line=tok.line, col=tok.col, name=tok.value)

        if tok.type == TokenType.LPAREN:
            if self._is_arrow_lambda():
                self.advance()  # '('
                params: List[str] = []
                if self.current().type != TokenType.RPAREN:
                    while True:
                        if self.current().type == TokenType.RPAREN:
                            break
                        params.append(self.advance().value)
                        if not self.match(TokenType.COMMA):
                            break
                self.expect(TokenType.RPAREN)
                self.expect(TokenType.FAT_ARROW)
                body = self.parse_expr()
                return ast.LambdaExpr(line=tok.line, col=tok.col, params=params, body=body)

            self.advance()
            expr = self.parse_expr()
            self.expect(TokenType.RPAREN, "Expected ')'")
            return expr

        if tok.type == TokenType.LBRACKET:
            self.advance()
            elems = []
            if self.current().type != TokenType.RBRACKET:
                while True:
                    if self.current().type == TokenType.RBRACKET:
                        break
                    elems.append(self.parse_expr())
                    if not self.match(TokenType.COMMA):
                        break
            self.expect(TokenType.RBRACKET, "Expected ']'")
            return ast.ListLit(line=tok.line, col=tok.col, elements=elems)

        if tok.type == TokenType.LBRACE:
            self.advance()
            pairs = []
            if self.current().type != TokenType.RBRACE:
                while True:
                    if self.current().type == TokenType.RBRACE:
                        break
                    k = self.parse_expr()
                    self.expect(TokenType.COLON, "Expected ':' in dict literal")
                    v = self.parse_expr()
                    pairs.append((k, v))
                    if not self.match(TokenType.COMMA):
                        break
            self.expect(TokenType.RBRACE, "Expected '}'")
            return ast.DictLit(line=tok.line, col=tok.col, pairs=pairs)

        raise self._error(f"Unexpected token {tok.type.name} ({tok.value!r})", tok)
