from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import heapq
import json
import math
import random
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .diagnostics import Diagnostic, code_for_category, extract_source_line
from .spec_loader import load_spec


class MiraPGLError(Exception):
    default_code = "PYR-ERR-0021"
    default_category = "RUNTIME"

    def __init__(
        self,
        message: str = "",
        *,
        code: Optional[str] = None,
        category: Optional[str] = None,
        line: int = 0,
        col: int = 1,
        end_col: int = 0,
        hint: str = "",
        source_line: str = "",
        file_path: str = "<input>",
    ):
        super().__init__(message)
        self.message = message
        self.category = category or self.default_category
        self.code = code or code_for_category(self.category) or self.default_code
        self.line = line
        self.col = col
        self.end_col = end_col
        self.hint = hint
        self.source_line = source_line
        self.file_path = file_path

    def to_diagnostic(self) -> Diagnostic:
        return Diagnostic(
            code=self.code,
            severity="ERROR",
            category=self.category,
            line=self.line,
            col=self.col,
            end_col=self.end_col,
            message=self.message,
            hint=self.hint,
            source_line=self.source_line,
            file_path=self.file_path,
        )

    def format_diagnostic(self) -> str:
        return self.to_diagnostic().format()


class UnitError(MiraPGLError):
    default_code = "PYR-ERR-0001"
    default_category = "UNIT"


class ContractError(MiraPGLError):
    default_code = "PYR-ERR-0012"
    default_category = "CONTRACT"


class BudgetError(MiraPGLError):
    default_code = "PYR-ERR-0013"
    default_category = "BUDGET"


class RadiationError(MiraPGLError):
    default_code = "PYR-ERR-0014"
    default_category = "RADIATION"


class MathError(MiraPGLError):
    default_code = "PYR-ERR-0015"
    default_category = "MATH"


class BoundsError(MiraPGLError):
    default_code = "PYR-ERR-0016"
    default_category = "BOUNDS"


class MyraTypeError(MiraPGLError):
    default_code = "PYR-ERR-0017"
    default_category = "TYPE"


class MiraIOError(MiraPGLError):
    default_code = "PYR-ERR-0018"
    default_category = "IO"




class SandboxError(MiraIOError):
    """Uncatchable error raised when sandboxed execution attempts forbidden I/O or FFI."""
class MyraImportError(MiraPGLError):
    default_code = "PYR-ERR-0019"
    default_category = "IMPORT"


class MissionFault(MiraPGLError):
    default_code = "PYR-ERR-0020"
    default_category = "MISSION"


class MyraErrorValue:
    """First-class error value bound by `catch err:`."""

    def __init__(self, err: MiraPGLError):
        self._err = err
        self.message = err.message or str(err)
        self.code = err.code
        self.category = err.category
        self.line = err.line
        self.col = err.col
        self.hint = err.hint

    def to_dict(self) -> Dict[str, Any]:
        return {
            "message": self.message,
            "code": self.code,
            "category": self.category,
            "line": self.line,
        }

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return f"Error({self.code}: {self.message})"


# 5D Dimension exponents: (Length L, Time T, Mass M, Temp K, Current I)
Dim = Tuple[int, int, int, int, int]

DIM_NONE: Dim = (0, 0, 0, 0, 0)

# Loaded from single source of truth: spec/units.json
_UNITS_DATA = load_spec("units.json")

UNIT_DEFS: Dict[str, Tuple[float, Dim, float]] = {
    k: (
        float(v[0]),
        (
            int(v[1][0]),
            int(v[1][1]),
            int(v[1][2]),
            int(v[1][3]),
            int(v[1][4]) if len(v[1]) > 4 else 0,
        ),
        float(v[2]),
    )
    for k, v in _UNITS_DATA["units"].items()
}

UNIT_ALIASES: Dict[str, str] = dict(_UNITS_DATA["aliases"])

_ACTIVE_CUSTOM_UNITS: ContextVar[Optional[Dict[str, Tuple[float, Dim, float]]]] = ContextVar(
    "_ACTIVE_CUSTOM_UNITS", default=None
)


@contextmanager
def active_custom_units(custom_units: Optional[Dict[str, Tuple[float, Dim, float]]]):
    token = _ACTIVE_CUSTOM_UNITS.set(custom_units)
    try:
        yield
    finally:
        _ACTIVE_CUSTOM_UNITS.reset(token)


def canonical_unit(unit: str) -> str:
    return UNIT_ALIASES.get(unit, unit)


def lookup_unit_def(
    unit: str, custom_units: Optional[Dict[str, Tuple[float, Dim, float]]] = None
) -> Optional[Tuple[float, Dim, float]]:
    cu = canonical_unit(unit)
    if custom_units is not None and cu in custom_units:
        return custom_units[cu]
    active = _ACTIVE_CUSTOM_UNITS.get()
    if active is not None and cu in active:
        return active[cu]
    return UNIT_DEFS.get(cu)


DIM_NAMES: Dict[Dim, str] = {
    (1, 0, 0, 0, 0): "m",
    (0, 1, 0, 0, 0): "s",
    (0, 0, 1, 0, 0): "kg",
    (0, 0, 0, 1, 0): "K",
    (0, 0, 0, 0, 1): "A",
    (1, -1, 0, 0, 0): "m/s",
    (1, -2, 0, 0, 0): "m/s2",
    (1, -2, 1, 0, 0): "N",
    (2, -2, 1, 0, 0): "J",
    (2, -3, 1, 0, 0): "W",
    (-1, -2, 1, 0, 0): "Pa",
    (0, -1, 0, 0, 0): "Hz",
    (2, -3, 1, 0, -1): "V",
    (2, -3, 1, 0, -2): "ohm",
    DIM_NONE: "",
}


def format_dim(dim: Dim) -> str:
    if dim in DIM_NAMES:
        return DIM_NAMES[dim]
    parts = []
    for label, exp in zip(("m", "s", "kg", "K", "A"), dim):
        if exp == 1:
            parts.append(label)
        elif exp != 0:
            parts.append(f"{label}^{exp}")
    return "*".join(parts) or "1"


def dim_add(a: Dim, b: Dim) -> Dim:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2], a[3] + b[3], a[4] + b[4])


def dim_sub(a: Dim, b: Dim) -> Dim:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2], a[3] - b[3], a[4] - b[4])


def dim_scale(a: Dim, exp: int) -> Dim:
    return (a[0] * exp, a[1] * exp, a[2] * exp, a[3] * exp, a[4] * exp)


class Quantity:
    """First-class dimensional physics value stored internally in SI base units."""

    def __init__(self, si_value: float, dim: Dim, display_unit: Optional[str] = None):
        self.si_value = float(si_value)
        self.dim = dim
        self.display_unit = display_unit

    @classmethod
    def from_unit(
        cls,
        value: float,
        unit: str,
        custom_units: Optional[Dict[str, Tuple[float, Dim, float]]] = None,
    ) -> "Quantity":
        cu = canonical_unit(unit)
        udef = lookup_unit_def(cu, custom_units)
        if udef is None:
            raise UnitError(f"Unknown physical unit: '{unit}'")
        scale, dim, offset = udef
        return cls(float(value) * scale + offset, dim, display_unit=cu)

    def to(
        self,
        target_unit: str,
        custom_units: Optional[Dict[str, Tuple[float, Dim, float]]] = None,
    ) -> "Quantity":
        ct = canonical_unit(target_unit)
        udef = lookup_unit_def(ct, custom_units)
        if udef is None:
            raise UnitError(f"Unknown target unit: '{target_unit}'")
        scale, dim, _offset = udef
        if dim != self.dim:
            raise UnitError(
                f"Unit conversion mismatch: cannot convert {format_dim(self.dim)} to {target_unit} ({format_dim(dim)})"
            )
        return Quantity(self.si_value, self.dim, display_unit=ct)

    @property
    def number(self) -> float:
        if self.display_unit:
            udef = lookup_unit_def(self.display_unit)
            if udef is not None:
                scale, _, offset = udef
                return (self.si_value - offset) / scale
        return self.si_value

    def rounded(self, digits: int = 2) -> "Quantity":
        if isinstance(digits, bool) or not isinstance(digits, int):
            raise MyraTypeError("round() digits must be an integer")
        num = self.number
        if math.isnan(num) or math.isinf(num):
            raise MathError(f"Cannot round non-finite quantity {num!r}")
        try:
            val = round(num, digits)
            if digits == 0:
                val = int(val)
        except (OverflowError, ValueError) as exc:
            raise MathError(f"Cannot round quantity: {exc}") from exc
        if self.display_unit:
            udef = lookup_unit_def(self.display_unit)
            if udef is not None:
                scale, dim, offset = udef
                return Quantity(float(val) * scale + offset, dim, display_unit=self.display_unit)
        return Quantity(val, self.dim, self.display_unit)

    def __hash__(self) -> int:
        # Quantized SI value so equivalent quantities (e.g., 1 km and 1000 m) hash identically
        return hash((self.dim, round(self.si_value, 9)))

    def __eq__(self, other: Any) -> bool:
        if not isinstance(other, Quantity):
            return False
        if self.dim != other.dim:
            return False
        return math.isclose(self.si_value, other.si_value, rel_tol=1e-9, abs_tol=1e-12)

    def __lt__(self, other: Any) -> bool:
        if not isinstance(other, Quantity):
            raise UnitError("Cannot compare physical unit with bare number")
        require_same_dim(self, other, "<")
        return self.si_value < other.si_value

    def __le__(self, other: Any) -> bool:
        if not isinstance(other, Quantity):
            raise UnitError("Cannot compare physical unit with bare number")
        require_same_dim(self, other, "<=")
        return self.si_value <= other.si_value

    def __gt__(self, other: Any) -> bool:
        if not isinstance(other, Quantity):
            raise UnitError("Cannot compare physical unit with bare number")
        require_same_dim(self, other, ">")
        return self.si_value > other.si_value

    def __ge__(self, other: Any) -> bool:
        if not isinstance(other, Quantity):
            raise UnitError("Cannot compare physical unit with bare number")
        require_same_dim(self, other, ">=")
        return self.si_value >= other.si_value

    def __neg__(self) -> "Quantity":
        return Quantity(-self.si_value, self.dim, self.display_unit)

    def __pos__(self) -> "Quantity":
        return self

    def __abs__(self) -> "Quantity":
        return Quantity(abs(self.si_value), self.dim, self.display_unit)

    def __add__(self, other: Any) -> "Quantity":
        if not isinstance(other, Quantity):
            raise UnitError("Cannot '+' a physical unit with a bare number")
        require_same_dim(self, other, "+")
        return Quantity(self.si_value + other.si_value, self.dim, self.display_unit)

    def __sub__(self, other: Any) -> "Quantity":
        if not isinstance(other, Quantity):
            raise UnitError("Cannot '-' a physical unit with a bare number")
        require_same_dim(self, other, "-")
        return Quantity(self.si_value - other.si_value, self.dim, self.display_unit)

    def __mul__(self, other: Any) -> "Quantity":
        if isinstance(other, Quantity):
            return Quantity(self.si_value * other.si_value, dim_add(self.dim, other.dim))
        if isinstance(other, (int, float)) and not isinstance(other, bool):
            return Quantity(self.si_value * other, self.dim, self.display_unit)
        raise MyraTypeError(f"Unsupported operand type for '*': Quantity and {type(other).__name__}")

    def __rmul__(self, other: Any) -> "Quantity":
        if isinstance(other, (int, float)) and not isinstance(other, bool):
            return Quantity(other * self.si_value, self.dim, self.display_unit)
        raise MyraTypeError(f"Unsupported operand type for '*': {type(other).__name__} and Quantity")

    def __truediv__(self, other: Any) -> "Quantity":
        if isinstance(other, Quantity):
            if other.si_value == 0:
                raise MathError("Division by zero quantity")
            return Quantity(self.si_value / other.si_value, dim_sub(self.dim, other.dim))
        if isinstance(other, (int, float)) and not isinstance(other, bool):
            if other == 0:
                raise MathError("Division by zero")
            return Quantity(self.si_value / other, self.dim, self.display_unit)
        raise MyraTypeError(f"Unsupported operand type for '/': Quantity and {type(other).__name__}")

    def __rtruediv__(self, other: Any) -> "Quantity":
        if isinstance(other, (int, float)) and not isinstance(other, bool):
            if self.si_value == 0:
                raise MathError("Division by zero quantity")
            return Quantity(other / self.si_value, dim_sub(DIM_NONE, self.dim))
        raise MyraTypeError(f"Unsupported operand type for '/': {type(other).__name__} and Quantity")

    def __floordiv__(self, other: Any) -> Any:
        if isinstance(other, Quantity):
            require_same_dim(self, other, "//")
            if other.si_value == 0:
                raise MathError("Floor division by zero quantity")
            try:
                return math.floor(self.si_value / other.si_value)
            except (OverflowError, ValueError) as exc:
                raise MathError(f"Quantity floor division error: {exc}") from exc
        if isinstance(other, (int, float)) and not isinstance(other, bool):
            if other == 0:
                raise MathError("Floor division by zero")
            try:
                # Floor the number shown in the quantity's own unit, then convert
                # back: 7 km // 2 is 3 km, not 3 m.
                floored = math.floor(self.number / other)
                if self.display_unit:
                    return Quantity.from_unit(floored, self.display_unit)
                return Quantity(floored, self.dim)
            except (OverflowError, ValueError) as exc:
                raise MathError(f"Quantity floor division error: {exc}") from exc
        raise MyraTypeError(f"Unsupported operand type for '//': Quantity and {type(other).__name__}")

    def __pow__(self, exp: Any) -> "Quantity":
        if isinstance(exp, bool) or not isinstance(exp, int):
            raise UnitError(f"Quantity exponent must be an integer, got {type(exp).__name__}")
        if exp < 0 and self.si_value == 0:
            raise MathError("Zero quantity cannot be raised to a negative power")
        try:
            return Quantity(self.si_value ** exp, dim_scale(self.dim, exp))
        except (OverflowError, ValueError) as exc:
            raise MathError(f"Quantity power error: {exc}") from exc

    def __repr__(self) -> str:
        val = self.number
        formatted = f"{val:.4g}" if abs(val) >= 0.001 or val == 0 else f"{val:.3e}"
        unit = self.display_unit or format_dim(self.dim)
        if unit == "mps":
            unit = "m/s"
        elif unit == "mps2":
            unit = "m/s2"
        elif unit == "kmh":
            unit = "km/h"
        return f"{formatted} {unit}".strip()


def require_same_dim(a: Quantity, b: Quantity, op: str):
    if a.dim != b.dim:
        raise UnitError(
            f"Dimensional safety violation for '{op}': cannot combine "
            f"[{format_dim(a.dim) or 'scalar'}] with [{format_dim(b.dim) or 'scalar'}]"
        )


class TMRValue:
    """
    Triple Modular Redundancy (TMR) value for radiation-hardened computing.
    Stores 3 independent replicas and majority-votes on every read, auto-healing single-event upsets.
    """

    def __init__(self, value: Any, label: str = ""):
        self.replicas: List[Any] = [value, value, value]
        self.label = label
        self.healed_count = 0
        self.unrecoverable_count = 0

    def write(self, value: Any):
        self.replicas = [value, value, value]

    def inject_fault(self, slot: int, corrupted_value: Any):
        if slot not in (0, 1, 2):
            raise BoundsError("TMR slot must be 0, 1, or 2")
        self.replicas[slot] = corrupted_value

    def _equal(self, a: Any, b: Any) -> bool:
        if isinstance(a, Quantity) and isinstance(b, Quantity):
            return a.dim == b.dim and math.isclose(a.si_value, b.si_value, rel_tol=1e-9, abs_tol=1e-12)
        return a == b

    def scrub(self) -> Any:
        r0, r1, r2 = self.replicas
        if self._equal(r0, r1) and self._equal(r1, r2):
            return r0
        if self._equal(r0, r1):
            self.replicas[2] = r0
            self.healed_count += 1
            return r0
        if self._equal(r0, r2):
            self.replicas[1] = r0
            self.healed_count += 1
            return r0
        if self._equal(r1, r2):
            self.replicas[0] = r1
            self.healed_count += 1
            return r1
        self.unrecoverable_count += 1
        raise RadiationError(
            f"Unrecoverable TMR fault in '{self.label or 'value'}': all 3 replicas diverged {self.replicas}"
        )

    def __repr__(self) -> str:
        val = self.scrub()
        return f"TMR({val}, healed={self.healed_count})"


def _numeric_scalar(v: Any) -> float:
    if isinstance(v, Quantity):
        return v.si_value
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    raise MyraTypeError(f"Expected numeric or Quantity value, got {type(v).__name__}")


def _unwrap_uncertain(v: Any) -> Tuple[Any, Any]:
    if isinstance(v, UncertainValue):
        return v.value, v.tolerance
    if isinstance(v, Quantity):
        return v, Quantity(0.0, v.dim, v.display_unit)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v, 0.0
    raise MyraTypeError(f"Cannot perform uncertain arithmetic with {type(v).__name__}")


def _tolerance_as_delta(tol: Quantity) -> Quantity:
    """Normalize a tolerance Quantity into a true delta.

    A tolerance expresses a spread (``+/-``), not an absolute reading. Offset
    units such as ``degC`` (SI offset 273.15) must contribute only their
    magnitude: ``1 degC`` of uncertainty is ``1 K`` of spread, never
    ``274.15 K``. The result keeps the same dimension and re-displays in the
    dimension's base unit (e.g. ``K``) when the source unit carries an offset.
    """
    udef = lookup_unit_def(tol.display_unit or "") if tol.display_unit else None
    if udef is None or udef[2] == 0.0:
        return Quantity(abs(tol.si_value), tol.dim, tol.display_unit)
    _, dim, offset = udef
    delta_si = tol.si_value - offset
    base = format_dim(dim)
    return Quantity(abs(delta_si), dim, display_unit=base if base in UNIT_DEFS else None)


def _delta_display_unit(q: Quantity) -> Optional[str]:
    """Preferred display unit for a delta derived from Quantity ``q``.

    Offset display units (``degC``) are replaced by the dimension base unit so
    delta values print as magnitudes (``1 K``) instead of shifted readings.
    """
    udef = lookup_unit_def(q.display_unit or "") if q.display_unit else None
    if udef is not None and udef[2] != 0.0:
        base = format_dim(q.dim)
        return base if base in UNIT_DEFS else None
    return q.display_unit


class UncertainValue:
    """First-class probabilistic value with uncertainty bounds (e.g., sensor reading 12.5 +- 0.4 m)."""

    def __init__(self, value: Any, tolerance: Any):
        if isinstance(value, Quantity) and isinstance(tolerance, Quantity):
            require_same_dim(value, tolerance, "+-")
            self.value = value
            self.tolerance = _tolerance_as_delta(tolerance)
        elif isinstance(value, Quantity) and isinstance(tolerance, (int, float)) and not isinstance(tolerance, bool):
            self.value = value
            udef = lookup_unit_def(value.display_unit or "m") or (1.0, DIM_NONE, 0.0)
            scale = udef[0] if udef is not None else 1.0
            self.tolerance = Quantity(
                abs(float(tolerance)) * scale, value.dim, _delta_display_unit(value)
            )
        elif isinstance(value, (int, float)) and not isinstance(value, bool) and isinstance(tolerance, (int, float)) and not isinstance(tolerance, bool):
            self.value = value
            self.tolerance = abs(tolerance)
        else:
            raise MyraTypeError(
                f"UncertainValue requires matching Quantity or numeric operands, got {type(value).__name__} +- {type(tolerance).__name__}"
            )

    @property
    def min(self) -> Any:
        return self.value - self.tolerance

    @property
    def max(self) -> Any:
        return self.value + self.tolerance

    def within(self, *args: Any) -> bool:
        lo = self.min
        hi = self.max
        if len(args) == 2:
            bound_lo, bound_hi = args
            if isinstance(lo, Quantity) or isinstance(bound_lo, Quantity):
                if not (isinstance(lo, Quantity) and isinstance(bound_lo, Quantity)):
                    raise UnitError("within() bounds must match UncertainValue units")
                require_same_dim(lo, bound_lo, "within")
            if isinstance(hi, Quantity) or isinstance(bound_hi, Quantity):
                if not (isinstance(hi, Quantity) and isinstance(bound_hi, Quantity)):
                    raise UnitError("within() bounds must match UncertainValue units")
                require_same_dim(hi, bound_hi, "within")
            return lo >= bound_lo and hi <= bound_hi
        if len(args) == 1:
            limit = args[0]
            if isinstance(lo, Quantity) or isinstance(limit, Quantity):
                if not (isinstance(lo, Quantity) and isinstance(limit, Quantity)):
                    raise UnitError("within() limit must match UncertainValue units")
                require_same_dim(lo, limit, "within")
                zero = Quantity(0.0, lo.dim, lo.display_unit)
                return lo >= zero and hi <= limit
            if not isinstance(limit, (int, float)) or isinstance(limit, bool):
                raise MyraTypeError("within() limit must be numeric or Quantity")
            return lo >= 0 and hi <= limit
        raise MyraTypeError(f"within() expects 1 or 2 arguments, got {len(args)}")

    def __neg__(self) -> "UncertainValue":
        return UncertainValue(-self.value, self.tolerance)

    def __add__(self, other: Any) -> "UncertainValue":
        b, db = _unwrap_uncertain(other)
        return UncertainValue(self.value + b, self.tolerance + db)

    def __radd__(self, other: Any) -> "UncertainValue":
        a, da = _unwrap_uncertain(other)
        return UncertainValue(a + self.value, da + self.tolerance)

    def __sub__(self, other: Any) -> "UncertainValue":
        b, db = _unwrap_uncertain(other)
        return UncertainValue(self.value - b, self.tolerance + db)

    def __rsub__(self, other: Any) -> "UncertainValue":
        a, da = _unwrap_uncertain(other)
        return UncertainValue(a - self.value, da + self.tolerance)

    def __mul__(self, other: Any) -> "UncertainValue":
        b, db = _unwrap_uncertain(other)
        a_lo, a_hi = self.value - self.tolerance, self.value + self.tolerance
        b_lo, b_hi = b - db, b + db
        corners = [a_lo * b_lo, a_lo * b_hi, a_hi * b_lo, a_hi * b_hi]
        p_min = min(corners)
        p_max = max(corners)
        center = (p_min + p_max) / 2.0
        tol = (p_max - p_min) / 2.0
        return UncertainValue(center, tol)

    def __rmul__(self, other: Any) -> "UncertainValue":
        a, da = _unwrap_uncertain(other)
        a_lo, a_hi = a - da, a + da
        b_lo, b_hi = self.value - self.tolerance, self.value + self.tolerance
        corners = [a_lo * b_lo, a_lo * b_hi, a_hi * b_lo, a_hi * b_hi]
        p_min = min(corners)
        p_max = max(corners)
        center = (p_min + p_max) / 2.0
        tol = (p_max - p_min) / 2.0
        return UncertainValue(center, tol)

    def __truediv__(self, other: Any) -> "UncertainValue":
        b, db = _unwrap_uncertain(other)
        b_lo, b_hi = b - db, b + db
        if _numeric_scalar(b_lo) <= 0.0 <= _numeric_scalar(b_hi):
            raise MathError("Division by uncertain interval straddling zero")
        a_lo, a_hi = self.value - self.tolerance, self.value + self.tolerance
        corners = [a_lo / b_lo, a_lo / b_hi, a_hi / b_lo, a_hi / b_hi]
        q_min = min(corners)
        q_max = max(corners)
        center = (q_min + q_max) / 2.0
        tol = (q_max - q_min) / 2.0
        return UncertainValue(center, tol)

    def __rtruediv__(self, other: Any) -> "UncertainValue":
        a, da = _unwrap_uncertain(other)
        b_lo, b_hi = self.value - self.tolerance, self.value + self.tolerance
        if _numeric_scalar(b_lo) <= 0.0 <= _numeric_scalar(b_hi):
            raise MathError("Division by uncertain interval straddling zero")
        a_lo, a_hi = a - da, a + da
        corners = [a_lo / b_lo, a_lo / b_hi, a_hi / b_lo, a_hi / b_hi]
        q_min = min(corners)
        q_max = max(corners)
        center = (q_min + q_max) / 2.0
        tol = (q_max - q_min) / 2.0
        return UncertainValue(center, tol)

    def __eq__(self, other: Any) -> bool:
        if not isinstance(other, UncertainValue):
            return False
        return self.value == other.value and self.tolerance == other.tolerance

    def __repr__(self) -> str:
        return f"{self.value} +- {self.tolerance}"


class ResultValue:
    """First-class typed error value for normal business errors (`ok` / `err`).

    Business outcomes (validation failures, not-found, declined) travel as
    values so policies can branch on them with `require`/`if`. System-level
    failures such as `BudgetError` stay non-catchable exceptions and never
    become Result values.
    """

    __slots__ = ("_is_ok", "payload", "error")

    def __init__(self, is_ok: bool, payload: Any = None, error: Any = None):
        self._is_ok = bool(is_ok)
        self.payload = payload
        self.error = error

    @property
    def is_ok(self) -> bool:
        return self._is_ok

    @property
    def is_err(self) -> bool:
        return not self._is_ok

    def unwrap_or(self, default: Any) -> Any:
        return self.payload if self._is_ok else default

    def to_dict(self) -> Dict[str, Any]:
        if self._is_ok:
            return {"ok": True, "value": self.payload}
        return {"ok": False, "error": self.error}

    def __eq__(self, other: Any) -> bool:
        if not isinstance(other, ResultValue):
            return False
        return self._is_ok == other._is_ok and self.payload == other.payload and self.error == other.error

    def __hash__(self) -> int:
        return hash(("ResultValue", self._is_ok, json.dumps(self.to_dict(), default=repr, sort_keys=True)))

    def __repr__(self) -> str:
        if self._is_ok:
            return f"ok({self.payload!r})"
        return f"err({self.error!r})"


@dataclass(order=True)
class DTNBundle:
    priority_sort: int
    seq: int
    payload: Any = field(compare=False)
    channel: str = field(compare=False)
    created_at_s: float = field(compare=False)
    ttl_s: float = field(compare=False)
    deliver_at_s: float = field(compare=False)


class DTNNetwork:
    """Simulated NASA-style Delay-Tolerant Networking (Bundle Protocol) queue."""

    def __init__(self):
        self.clock_s: float = 0.0
        self.seq: int = 0
        self.channels: Dict[str, List[DTNBundle]] = {}
        self.link_delays_s: Dict[str, float] = {}
        self.dropped_expired: int = 0

    def configure_delay(self, channel: str, delay_s: float):
        self.link_delays_s[channel] = delay_s

    def advance(self, seconds: float):
        self.clock_s += seconds

    def enqueue(self, channel: str, payload: Any, priority: int = 5, ttl_s: float = 86400.0) -> DTNBundle:
        self.seq += 1
        delay = self.link_delays_s.get(channel, 0.0)
        bundle = DTNBundle(
            priority_sort=-int(priority),  # higher priority delivered first
            seq=self.seq,
            payload=payload,
            channel=channel,
            created_at_s=self.clock_s,
            ttl_s=ttl_s,
            deliver_at_s=self.clock_s + delay,
        )
        heapq.heappush(self.channels.setdefault(channel, []), bundle)
        return bundle

    def receive(self, channel: str) -> Optional[DTNBundle]:
        queue = self.channels.get(channel, [])
        if not queue:
            return None
        deferred: List[DTNBundle] = []
        chosen: Optional[DTNBundle] = None
        while queue:
            b = heapq.heappop(queue)
            if self.clock_s - b.created_at_s > b.ttl_s:
                self.dropped_expired += 1
                continue
            if self.clock_s >= b.deliver_at_s:
                chosen = b
                break
            deferred.append(b)
        for d in deferred:
            heapq.heappush(queue, d)
        return chosen


@dataclass
class BudgetContext:
    energy_remaining: Optional[float] = None  # Joules
    steps_remaining: Optional[int] = None

    def consume_step(self, energy_j: float = 0.0):
        if self.steps_remaining is not None:
            self.steps_remaining -= 1
            if self.steps_remaining < 0:
                raise BudgetError("Compute step budget exhausted")
        if self.energy_remaining is not None:
            self.energy_remaining -= energy_j
            if self.energy_remaining < 0:
                raise BudgetError("Energy budget exhausted")


class DeterministicRNG:
    """Isolated per-run deterministic PRNG for reproducible simulations."""

    def __init__(self, seed: Optional[int] = None):
        self._seed = seed
        self._rng = random.Random(seed)

    def set_seed(self, seed: int):
        self._seed = int(seed)
        self._rng = random.Random(self._seed)

    def rand(self) -> float:
        return self._rng.random()

    def rand_range(self, lo: Any, hi: Any) -> Any:
        if isinstance(lo, bool) or isinstance(hi, bool) or not isinstance(lo, (int, float)) or not isinstance(hi, (int, float)):
            raise MyraTypeError("rand_range() expects numeric arguments")
        if lo > hi:
            raise MathError(f"rand_range() requires lo <= hi, got {lo} > {hi}")
        if isinstance(lo, int) and isinstance(hi, int):
            return self._rng.randint(lo, hi)
        return self._rng.uniform(float(lo), float(hi))


class MyraStructInstance:
    """Runtime instance of a user-defined `struct`."""

    def __init__(self, struct_def: "MyraStructDef", values: Dict[str, Any]):
        self._struct_def = struct_def
        self._fields = dict(values)

    def get_field(self, name: str, line: int = 0) -> Any:
        if name in self._fields:
            return self._fields[name]
        raise MyraTypeError(f"Struct '{self._struct_def.name}' has no field '{name}'", line=line)

    def set_field(self, name: str, value: Any, line: int = 0) -> None:
        if name not in self._fields:
            raise MyraTypeError(f"Struct '{self._struct_def.name}' has no field '{name}'", line=line)
        self._fields[name] = value

    def to_dict(self) -> Dict[str, Any]:
        return dict(self._fields)

    def __eq__(self, other: Any) -> bool:
        if not isinstance(other, MyraStructInstance):
            return False
        return self._struct_def.name == other._struct_def.name and self._fields == other._fields

    def __repr__(self) -> str:
        inner = ", ".join(f"{k}={v!r}" for k, v in self._fields.items())
        return f"{self._struct_def.name}({inner})"


class MyraStructDef:
    """Runtime descriptor & constructor for a `struct Name:` definition."""

    def __init__(self, name: str, field_specs: List[Tuple[str, Optional[str], Any, bool]]):
        # field_specs: [(field_name, type_hint, default_value, has_default), ...]
        self.name = name
        self.field_specs = field_specs
        self.field_names = [f[0] for f in field_specs]

    def instantiate(self, args: List[Any], kwargs: Dict[str, Any], line: int = 0) -> MyraStructInstance:
        values: Dict[str, Any] = {}
        if len(args) > len(self.field_specs):
            raise MyraTypeError(
                f"Struct '{self.name}' takes at most {len(self.field_specs)} positional args, got {len(args)}",
                line=line,
            )
        for idx, arg in enumerate(args):
            fname = self.field_specs[idx][0]
            values[fname] = arg
        for k, v in kwargs.items():
            if k not in self.field_names:
                raise MyraTypeError(f"Struct '{self.name}' has no field '{k}'", line=line)
            if k in values:
                raise MyraTypeError(f"Struct '{self.name}' got multiple values for field '{k}'", line=line)
            values[k] = v
        for fname, _thint, default_val, has_default in self.field_specs:
            if fname not in values:
                if has_default:
                    values[fname] = default_val
                else:
                    raise MyraTypeError(f"Struct '{self.name}' missing required field '{fname}'", line=line)
        return MyraStructInstance(self, values)

    def __call__(self, *args: Any, **kwargs: Any) -> MyraStructInstance:
        return self.instantiate(list(args), kwargs)

    def __repr__(self) -> str:
        return f"<struct {self.name}>"


class ExecutionContext:
    """Shared execution context across Interpreter and MiraPGLVM."""

    def __init__(
        self,
        *,
        output_fn: Optional[Callable[[str], None]] = None,
        sandbox_mode: bool = False,
        base_dir: str = ".",
        trace_hook: Optional[Callable[..., None]] = None,
    ):
        self.output_fn: Callable[[str], None] = output_fn or print
        self.sandbox_mode: bool = sandbox_mode
        self.base_dir: str = base_dir
        self.trace_hook: Optional[Callable[..., None]] = trace_hook
        self.custom_units: Dict[str, Tuple[float, Dim, float]] = {}
        self.rng: DeterministicRNG = DeterministicRNG()
        self.modules: Dict[str, Any] = {}
        self.import_stack: List[str] = []
        self.dtn: DTNNetwork = DTNNetwork()
        self.budget_stack: List[BudgetContext] = []
        self.mission_log: List[str] = []
        self.source_lines: List[str] = []
        self.current_file: str = "<input>"
        self.call_fn: Optional[Callable[..., Any]] = None
        self.const_obj_ids: Set[int] = set()

    def mark_const(self, val: Any) -> None:
        if isinstance(val, (list, dict, MyraStructInstance)):
            self.const_obj_ids.add(id(val))

    def check_mutable(self, val: Any, line: int = 0) -> None:
        if isinstance(val, (list, dict, MyraStructInstance)) and id(val) in self.const_obj_ids:
            raise ContractError(
                "Cannot mutate constant collection/struct",
                code="PYR-ERR-0003",
                category="CONST",
                line=line,
            )

    def set_source(self, source: str, file_path: str = "<input>") -> None:
        self.source_lines = source.replace("\r\n", "\n").replace("\r", "\n").splitlines()
        self.current_file = file_path

    def source_line(self, line: int) -> str:
        if 1 <= line <= len(self.source_lines):
            return self.source_lines[line - 1]
        return ""

    def enrich_error(self, err: MiraPGLError, line: int = 0) -> MiraPGLError:
        if err.line == 0 and line > 0:
            err.line = line
        if not err.source_line and err.line > 0:
            err.source_line = self.source_line(err.line)
        if err.file_path == "<input>" and self.current_file:
            err.file_path = self.current_file
        return err

    def define_unit(self, name: str, scale_qty: Any) -> str:
        if not isinstance(name, str) or not name.isidentifier():
            raise UnitError(f"Invalid custom unit name: {name!r}")
        if isinstance(scale_qty, Quantity):
            if scale_qty.si_value == 0:
                raise UnitError(f"Custom unit '{name}' cannot have zero scale")
            self.custom_units[name] = (scale_qty.si_value, scale_qty.dim, 0.0)
        elif isinstance(scale_qty, (int, float)) and not isinstance(scale_qty, bool):
            if scale_qty == 0:
                raise UnitError(f"Custom unit '{name}' cannot have zero scale")
            self.custom_units[name] = (float(scale_qty), DIM_NONE, 0.0)
        else:
            raise UnitError(f"define_unit() expects a Quantity or number scale, got {type(scale_qty).__name__}")
        return name
