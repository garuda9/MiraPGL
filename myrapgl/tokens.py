from dataclasses import dataclass
from enum import Enum, auto
from typing import Any, Dict, Optional

from .spec_loader import load_spec


class TokenType(Enum):
    # Literals
    NUMBER = auto()
    STRING = auto()
    FSTRING = auto()
    IDENT = auto()
    BOOL = auto()
    NONE = auto()

    # Structure
    NEWLINE = auto()
    INDENT = auto()
    DEDENT = auto()
    EOF = auto()

    # Punctuation
    LPAREN = auto()
    RPAREN = auto()
    LBRACKET = auto()
    RBRACKET = auto()
    LBRACE = auto()
    RBRACE = auto()
    COLON = auto()
    COMMA = auto()
    DOT = auto()
    ARROW = auto()      # ->
    FAT_ARROW = auto()  # =>
    AT = auto()         # @
    PLUS_MINUS = auto() # +-

    # Operators
    PLUS = auto()
    MINUS = auto()
    STAR = auto()
    SLASH = auto()
    FLOORDIV = auto()   # //
    POW = auto()        # **
    PERCENT = auto()
    EQ = auto()
    PLUSEQ = auto()     # +=
    MINUSEQ = auto()    # -=
    STAREQ = auto()     # *=
    SLASHEQ = auto()    # /=
    EQEQ = auto()
    NEQ = auto()
    LT = auto()
    GT = auto()
    LTE = auto()
    GTE = auto()
    AND = auto()
    OR = auto()
    NOT = auto()

    # Keywords
    LET = auto()
    CONST = auto()
    CREATE = auto()
    VARIABLE = auto()
    CONSTANT = auto()
    UPDATE = auto()
    SHOW = auto()
    FN = auto()
    RETURN = auto()
    IF = auto()
    ELIF = auto()
    ELSE = auto()
    WHILE = auto()
    FOR = auto()
    IN = auto()
    MATCH = auto()
    REQUIRE = auto()
    ENSURE = auto()
    BUDGET = auto()
    MISSION = auto()
    SEND = auto()
    RECEIVE = auto()
    AS = auto()
    FAIL = auto()
    BREAK = auto()
    CONTINUE = auto()
    TRY = auto()
    IMPORT = auto()


KEYWORDS = {
    "let": TokenType.LET,
    "const": TokenType.CONST,
    "create": TokenType.CREATE,
    "variable": TokenType.VARIABLE,
    "constant": TokenType.CONSTANT,
    "update": TokenType.UPDATE,
    "show": TokenType.SHOW,
    "fn": TokenType.FN,
    "return": TokenType.RETURN,
    "if": TokenType.IF,
    "elif": TokenType.ELIF,
    "elseif": TokenType.ELIF,
    "else": TokenType.ELSE,
    "while": TokenType.WHILE,
    "for": TokenType.FOR,
    "in": TokenType.IN,
    "match": TokenType.MATCH,
    "and": TokenType.AND,
    "or": TokenType.OR,
    "not": TokenType.NOT,
    "true": TokenType.BOOL,
    "false": TokenType.BOOL,
    "none": TokenType.NONE,
    "require": TokenType.REQUIRE,
    "ensure": TokenType.ENSURE,
    "budget": TokenType.BUDGET,
    "mission": TokenType.MISSION,
    "send": TokenType.SEND,
    "receive": TokenType.RECEIVE,
    "as": TokenType.AS,
    "fail": TokenType.FAIL,
    "break": TokenType.BREAK,
    "continue": TokenType.CONTINUE,
    "try": TokenType.TRY,
    "import": TokenType.IMPORT,
}


# Single source of truth: reverse-map words/operators -> permanent unique IDs from spec/registry.json
_REG = load_spec("registry.json")

SYMBOL_TO_ID: Dict[str, str] = {}
for _sec in ("constructs", "operators"):
    for _rid, _label in _REG.get(_sec, {}).items():
        if _label == "uncertain (+-)":
            SYMBOL_TO_ID["+-"] = _rid
        else:
            SYMBOL_TO_ID[_label] = _rid


@dataclass(frozen=True)
class Token:
    type: TokenType
    value: Any
    line: int
    col: int
    registry_id: Optional[str] = None
    end_col: int = 0

    def __post_init__(self):
        if self.registry_id is None:
            rid: Optional[str] = None
            if self.type in (TokenType.STRING, TokenType.NUMBER):
                rid = None
            elif self.type == TokenType.BOOL:
                rid = SYMBOL_TO_ID.get("true" if self.value else "false")
            elif self.type == TokenType.NONE:
                rid = SYMBOL_TO_ID.get("none")
            elif self.type == TokenType.FSTRING:
                rid = SYMBOL_TO_ID.get("f-string")
            elif isinstance(self.value, str):
                rid = SYMBOL_TO_ID.get(self.value)
            if rid is not None:
                object.__setattr__(self, "registry_id", rid)
        if self.end_col == 0:
            width = len(self.value) if isinstance(self.value, str) else 1
            object.__setattr__(self, "end_col", self.col + max(1, width))

    def __repr__(self) -> str:
        tag = f", id={self.registry_id}" if self.registry_id else ""
        return f"Token({self.type.name}, {self.value!r}{tag}, L{self.line}:{self.col})"
