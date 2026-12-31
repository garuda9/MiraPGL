from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class Node:
    line: int = 0
    col: int = 0
    end_col: int = 0


# ---- Expressions ----

@dataclass
class NumberLit(Node):
    value: Any = 0
    unit: Optional[str] = None


@dataclass
class StringLit(Node):
    value: str = ""


@dataclass
class FStringExpr(Node):
    # Each part: (is_expr, literal_str_or_ast_node, fmt_spec)
    parts: List[Tuple[bool, Any, Optional[str]]] = field(default_factory=list)


@dataclass
class BoolLit(Node):
    value: bool = False


@dataclass
class NoneLit(Node):
    pass


@dataclass
class Ident(Node):
    name: str = ""


@dataclass
class ListLit(Node):
    elements: List[Node] = field(default_factory=list)


@dataclass
class DictLit(Node):
    pairs: List[Tuple[Node, Node]] = field(default_factory=list)


@dataclass
class BinaryOp(Node):
    left: Node = field(default_factory=Node)
    op: str = ""
    right: Node = field(default_factory=Node)


@dataclass
class UnaryOp(Node):
    op: str = ""
    operand: Node = field(default_factory=Node)


@dataclass
class UncertainExpr(Node):
    value: Node = field(default_factory=Node)
    tolerance: Node = field(default_factory=Node)


@dataclass
class Call(Node):
    callee: Node = field(default_factory=Node)
    args: List[Node] = field(default_factory=list)
    kwargs: List[Tuple[str, Node]] = field(default_factory=list)


@dataclass
class IndexExpr(Node):
    target: Node = field(default_factory=Node)
    index: Node = field(default_factory=Node)


@dataclass
class SliceExpr(Node):
    target: Node = field(default_factory=Node)
    start: Optional[Node] = None
    stop: Optional[Node] = None
    step: Optional[Node] = None


@dataclass
class MemberExpr(Node):
    target: Node = field(default_factory=Node)
    member: str = ""


@dataclass
class ReceiveExpr(Node):
    channel: Node = field(default_factory=Node)


@dataclass
class LambdaExpr(Node):
    params: List[str] = field(default_factory=list)
    body: Node = field(default_factory=Node)


# ---- Statements ----

@dataclass
class Program(Node):
    body: List[Node] = field(default_factory=list)


@dataclass
class LetStmt(Node):
    name: str = ""
    value: Node = field(default_factory=Node)
    is_const: bool = False
    type_hint: Optional[str] = None


@dataclass
class AssignStmt(Node):
    target: Node = field(default_factory=Node)
    value: Node = field(default_factory=Node)


@dataclass
class CompoundAssignStmt(Node):
    target: Node = field(default_factory=Node)
    op: str = ""  # "+=", "-=", "*=", "/="
    value: Node = field(default_factory=Node)


@dataclass
class ExprStmt(Node):
    expr: Node = field(default_factory=Node)


@dataclass
class ReturnStmt(Node):
    value: Optional[Node] = None


@dataclass
class BreakStmt(Node):
    pass


@dataclass
class ContinueStmt(Node):
    pass


@dataclass
class FailStmt(Node):
    message: Node = field(default_factory=Node)


@dataclass
class RequireStmt(Node):
    condition: Node = field(default_factory=Node)
    message: Optional[Node] = None


@dataclass
class EnsureStmt(Node):
    condition: Node = field(default_factory=Node)
    message: Optional[Node] = None


@dataclass
class IfStmt(Node):
    branches: List[Tuple[Node, List[Node]]] = field(default_factory=list)
    else_body: Optional[List[Node]] = None


@dataclass
class WhileStmt(Node):
    condition: Node = field(default_factory=Node)
    body: List[Node] = field(default_factory=list)


@dataclass
class ForStmt(Node):
    var_name: str = ""
    iterable: Node = field(default_factory=Node)
    body: List[Node] = field(default_factory=list)


@dataclass
class MatchStmt(Node):
    subject: Node = field(default_factory=Node)
    cases: List[Tuple[Optional[Node], List[Node]]] = field(default_factory=list)


@dataclass
class TryStmt(Node):
    try_body: List[Node] = field(default_factory=list)
    catch_var: Optional[str] = None
    catch_body: Optional[List[Node]] = None
    finally_body: Optional[List[Node]] = None


@dataclass
class FnDef(Node):
    name: str = ""
    params: List[str] = field(default_factory=list)
    body: List[Node] = field(default_factory=list)
    decorators: List[str] = field(default_factory=list)
    param_types: Dict[str, str] = field(default_factory=dict)
    return_type: Optional[str] = None


@dataclass
class StructField(Node):
    name: str = ""
    type_hint: Optional[str] = None
    default: Optional[Node] = None


@dataclass
class StructDef(Node):
    name: str = ""
    fields: List[StructField] = field(default_factory=list)


@dataclass
class ImportStmt(Node):
    path: Optional[str] = None
    package: Optional[str] = None
    alias: Optional[str] = None
    is_use: bool = False


@dataclass
class TestStmt(Node):
    name: str = ""
    body: List[Node] = field(default_factory=list)


@dataclass
class BudgetStmt(Node):
    energy: Optional[Node] = None
    steps: Optional[Node] = None
    body: List[Node] = field(default_factory=list)


@dataclass
class MissionStmt(Node):
    name: str = ""
    body: List[Node] = field(default_factory=list)


@dataclass
class SendStmt(Node):
    payload: Node = field(default_factory=Node)
    channel: Node = field(default_factory=Node)
    priority: Optional[Node] = None
    ttl: Optional[Node] = None
