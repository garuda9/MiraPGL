"""
MiraPGL Standard Library (v1.0.0)
Single source of truth for BUILTIN_NAMES, BUILTIN_SIGNATURES, stdlib functions,
built-in package modules (`use astro`, `use dtn-bpv7`, `use tensor`, `use web`, `use crypto`),
and sandbox-enforced file I/O / FFI wrappers.
"""

import csv
from datetime import datetime, timezone
import functools
import hashlib
import hmac
import io
import json
import math
import os
import re
import string
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Tuple

from .ffi import ffi_call
from .runtime import (
    BoundsError,
    BudgetError,
    ExecutionContext,
    MathError,
    MyraErrorValue,
    MiraIOError, SandboxError,
    MyraImportError,
    MiraPGLError,
    MyraStructDef,
    MyraStructInstance,
    MyraTypeError,
    Quantity,
    ResultValue,
    TMRValue,
    UncertainValue,
    UnitError,
)


# Single source of truth for all built-in names & signatures (imported by safety.py, interpreter.py, vm.py)
BUILTIN_SIGNATURES: Dict[str, Dict[str, Any]] = {
    # Core I/O & Language builtins
    "print": {"params": ["*args"], "kind": "fn", "category": "core", "doc": "Print values to output"},
    "show": {"params": ["*args"], "kind": "fn", "category": "core", "doc": "Colloquial alias for print"},
    "len": {"params": ["obj"], "kind": "fn", "category": "core", "doc": "Length of sequence, dict, or string"},
    "range": {"params": ["start", "stop?", "step?"], "kind": "fn", "category": "core", "doc": "Generate integer range list"},
    "str": {"params": ["val"], "kind": "fn", "category": "core", "doc": "Convert value to string"},
    "int": {"params": ["val"], "kind": "fn", "category": "core", "doc": "Convert value to integer"},
    "float": {"params": ["val"], "kind": "fn", "category": "core", "doc": "Convert value to float"},
    "abs": {"params": ["x"], "kind": "fn", "category": "math", "doc": "Absolute value (preserves Quantity units)"},
    "round": {"params": ["x", "digits?"], "kind": "fn", "category": "math", "doc": "Round number or Quantity to digits"},
    "append": {"params": ["list", "item"], "kind": "fn", "category": "collection", "doc": "Append item to list"},
    "pop": {"params": ["list", "index?"], "kind": "fn", "category": "collection", "doc": "Pop item from list or dict"},
    "extend": {"params": ["list", "other"], "kind": "fn", "category": "collection", "doc": "Extend list with items"},
    "move": {"params": ["val"], "kind": "fn", "category": "ownership", "doc": "Linear ownership transfer"},

    # Six Next-Gen Pillars builtins
    "tmr": {"params": ["val", "label?"], "kind": "fn", "category": "tmr", "doc": "Create Triple Modular Redundant value"},
    "inject_fault": {"params": ["tmr_val", "slot", "bad_val"], "kind": "fn", "category": "tmr", "doc": "Inject radiation fault into TMR slot 0..2"},
    "read": {"params": ["tmr_val"], "kind": "fn", "category": "tmr", "doc": "Majority-vote and scrub TMR value"},
    "uncertain": {"params": ["val", "tol"], "kind": "fn", "category": "uncertain", "doc": "Create UncertainValue (val +- tol)"},
    "link_delay": {"params": ["channel", "delay"], "kind": "fn", "category": "dtn", "doc": "Configure DTN link light-time delay"},
    "advance_clock": {"params": ["duration"], "kind": "fn", "category": "dtn", "doc": "Advance DTN simulation clock"},
    "clock": {"params": [], "kind": "fn", "category": "dtn", "doc": "Return current DTN simulation clock"},
    "spend": {"params": ["energy"], "kind": "fn", "category": "budget", "doc": "Consume energy from active budget"},
    "pending_bundles": {"params": ["channel"], "kind": "fn", "category": "dtn", "doc": "Count queued DTN bundles on channel"},
    "dropped_bundles": {"params": [], "kind": "fn", "category": "dtn", "doc": "Count expired DTN bundles"},
    "quantity": {"params": ["val", "unit"], "kind": "fn", "category": "units", "doc": "Construct Quantity from value and unit name"},
    "define_unit": {"params": ["name", "scale_qty"], "kind": "fn", "category": "units", "doc": "Register custom unit relative to Quantity"},
    "ok": {"params": ["value"], "kind": "fn", "category": "result", "doc": "Wrap a successful business outcome as an ok Result"},
    "err": {"params": ["message"], "kind": "fn", "category": "result", "doc": "Wrap a normal business error as an err Result (BudgetError stays non-catchable)"},

    # Deterministic RNG
    "set_seed": {"params": ["seed"], "kind": "fn", "category": "rng", "doc": "Seed isolated deterministic PRNG"},
    "rand": {"params": [], "kind": "fn", "category": "rng", "doc": "Deterministic float in [0.0, 1.0)"},
    "rand_range": {"params": ["lo", "hi"], "kind": "fn", "category": "rng", "doc": "Deterministic random int or float in [lo, hi]"},

    # Math
    "math_sin": {"params": ["x"], "kind": "fn", "category": "math", "doc": "Sine of angle in radians"},
    "math_cos": {"params": ["x"], "kind": "fn", "category": "math", "doc": "Cosine of angle in radians"},
    "math_tan": {"params": ["x"], "kind": "fn", "category": "math", "doc": "Tangent of angle in radians"},
    "math_asin": {"params": ["x"], "kind": "fn", "category": "math", "doc": "Arcsine in [-1, 1]"},
    "math_acos": {"params": ["x"], "kind": "fn", "category": "math", "doc": "Arccosine in [-1, 1]"},
    "math_atan2": {"params": ["y", "x"], "kind": "fn", "category": "math", "doc": "Two-argument arctangent"},
    "math_sqrt": {"params": ["x"], "kind": "fn", "category": "math", "doc": "Square root (x >= 0)"},
    "math_pow": {"params": ["x", "y"], "kind": "fn", "category": "math", "doc": "Power x^y"},
    "math_exp": {"params": ["x"], "kind": "fn", "category": "math", "doc": "Exponential e^x"},
    "math_log": {"params": ["x", "base?"], "kind": "fn", "category": "math", "doc": "Logarithm (x > 0)"},
    "math_floor": {"params": ["x"], "kind": "fn", "category": "math", "doc": "Floor integer"},
    "math_ceil": {"params": ["x"], "kind": "fn", "category": "math", "doc": "Ceiling integer"},
    "math_pi": {"params": [], "kind": "const", "category": "math", "doc": "Constant pi"},
    "math_e": {"params": [], "kind": "const", "category": "math", "doc": "Constant e"},
    "clamp": {"params": ["x", "lo", "hi"], "kind": "fn", "category": "math", "doc": "Clamp x to [lo, hi]"},
    "lerp": {"params": ["a", "b", "t"], "kind": "fn", "category": "math", "doc": "Linear interpolation a + (b - a) * t"},
    "min": {"params": ["*args"], "kind": "fn", "category": "math", "doc": "Minimum of args or iterable"},
    "max": {"params": ["*args"], "kind": "fn", "category": "math", "doc": "Maximum of args or iterable"},
    "sum": {"params": ["iterable", "start?"], "kind": "fn", "category": "math", "doc": "Sum of iterable elements"},

    # Vector
    "vec_dot": {"params": ["a", "b"], "kind": "fn", "category": "vector", "doc": "Dot product of two vectors"},
    "vec_norm": {"params": ["a"], "kind": "fn", "category": "vector", "doc": "Euclidean L2 norm of vector"},

    # Collections & Functional
    "sorted": {"params": ["iterable", "reverse?", "key?"], "kind": "fn", "category": "collection", "doc": "Return sorted list"},
    "reversed": {"params": ["iterable"], "kind": "fn", "category": "collection", "doc": "Return reversed list"},
    "enumerate": {"params": ["iterable", "start?"], "kind": "fn", "category": "collection", "doc": "Return list of [index, value] pairs"},
    "zip": {"params": ["*iterables"], "kind": "fn", "category": "collection", "doc": "Zip iterables into list of lists"},
    "map": {"params": ["fn", "iterable"], "kind": "fn", "category": "functional", "doc": "Apply fn to every element"},
    "filter": {"params": ["fn", "iterable"], "kind": "fn", "category": "functional", "doc": "Keep elements where fn(el) is truthy"},
    "reduce": {"params": ["fn", "iterable", "initial?"], "kind": "fn", "category": "functional", "doc": "Fold iterable left with fn(acc, el)"},
    "any": {"params": ["iterable"], "kind": "fn", "category": "collection", "doc": "True if any element is truthy"},
    "all": {"params": ["iterable"], "kind": "fn", "category": "collection", "doc": "True if all elements are truthy"},
    "keys": {"params": ["dict"], "kind": "fn", "category": "collection", "doc": "List of dict keys"},
    "values": {"params": ["dict"], "kind": "fn", "category": "collection", "doc": "List of dict values"},
    "items": {"params": ["dict"], "kind": "fn", "category": "collection", "doc": "List of [key, value] pairs"},
    "has_key": {"params": ["dict", "key"], "kind": "fn", "category": "collection", "doc": "True if key in dict"},
    "get": {"params": ["dict", "key", "default?"], "kind": "fn", "category": "collection", "doc": "Safe dict lookup with optional default (none when missing)"},
    "merge": {"params": ["a", "b"], "kind": "fn", "category": "collection", "doc": "New dict with b's entries overriding a's (shallow, right-biased)"},
    "map_copy": {"params": ["dict"], "kind": "fn", "category": "collection", "doc": "Shallow copy of a dict"},
    "del_key": {"params": ["dict", "key"], "kind": "fn", "category": "collection", "doc": "Remove key from dict in place; raises BoundsError when missing"},
    "unique": {"params": ["iterable"], "kind": "fn", "category": "collection", "doc": "Order-preserving deduplicated list"},
    "index_of": {"params": ["seq", "item"], "kind": "fn", "category": "collection", "doc": "First index of item in list, or -1 when absent"},
    "insert": {"params": ["list", "index", "item"], "kind": "fn", "category": "collection", "doc": "Insert item at index in place"},
    "remove_at": {"params": ["list", "index"], "kind": "fn", "category": "collection", "doc": "Remove and return element at index"},
    "first": {"params": ["seq"], "kind": "fn", "category": "collection", "doc": "First element of a non-empty sequence"},
    "last": {"params": ["seq"], "kind": "fn", "category": "collection", "doc": "Last element of a non-empty sequence"},
    "flatten": {"params": ["nested"], "kind": "fn", "category": "collection", "doc": "Flatten one level of nested lists"},
    "chunk": {"params": ["list", "size"], "kind": "fn", "category": "collection", "doc": "Split list into consecutive chunks of at most size"},
    "count": {"params": ["seq", "item"], "kind": "fn", "category": "collection", "doc": "Occurrences of item in list or substring in string"},

    # String
    "split": {"params": ["s", "sep?"], "kind": "fn", "category": "string", "doc": "Split string by separator"},
    "join": {"params": ["sep", "items"], "kind": "fn", "category": "string", "doc": "Join string list with separator"},
    "trim": {"params": ["s", "chars?"], "kind": "fn", "category": "string", "doc": "Strip leading/trailing whitespace"},
    "upper": {"params": ["s"], "kind": "fn", "category": "string", "doc": "Uppercase string"},
    "lower": {"params": ["s"], "kind": "fn", "category": "string", "doc": "Lowercase string"},
    "replace": {"params": ["s", "old", "new"], "kind": "fn", "category": "string", "doc": "Replace substring occurrences"},
    "contains": {"params": ["haystack", "needle"], "kind": "fn", "category": "string", "doc": "Check if needle is in haystack"},
    "starts_with": {"params": ["s", "prefix"], "kind": "fn", "category": "string", "doc": "Check prefix"},
    "ends_with": {"params": ["s", "suffix"], "kind": "fn", "category": "string", "doc": "Check suffix"},
    "ord": {"params": ["ch"], "kind": "fn", "category": "string", "doc": "Unicode code point of single char"},
    "chr": {"params": ["code"], "kind": "fn", "category": "string", "doc": "Character for Unicode code point"},
    "substr": {"params": ["s", "start", "length?"], "kind": "fn", "category": "string", "doc": "Substring from start"},
    "find": {"params": ["s", "sub"], "kind": "fn", "category": "string", "doc": "Index of first occurrence of sub, or -1"},
    "count_sub": {"params": ["s", "sub"], "kind": "fn", "category": "string", "doc": "Occurrences of substring in string"},
    "repeat": {"params": ["s", "n"], "kind": "fn", "category": "string", "doc": "Repeat string n times"},
    "pad_left": {"params": ["s", "width", "fill?"], "kind": "fn", "category": "string", "doc": "Left-pad string to width with fill (default space)"},
    "pad_right": {"params": ["s", "width", "fill?"], "kind": "fn", "category": "string", "doc": "Right-pad string to width with fill (default space)"},
    "char_at": {"params": ["s", "index"], "kind": "fn", "category": "string", "doc": "Single character at index (BoundsError out of range)"},
    "split_lines": {"params": ["s"], "kind": "fn", "category": "string", "doc": "Split string into lines without line endings"},
    "fmt": {"params": ["template", "*args"], "kind": "fn", "category": "string", "doc": "Format template string"},

    # Data, Crypto, Time, Bitwise
    "json_encode": {"params": ["obj"], "kind": "fn", "category": "data", "doc": "Serialize value to JSON string"},
    "json_decode": {"params": ["s"], "kind": "fn", "category": "data", "doc": "Parse JSON string"},
    "csv_parse": {"params": ["text"], "kind": "fn", "category": "data", "doc": "Parse CSV text into rows"},
    "csv_encode": {"params": ["rows"], "kind": "fn", "category": "data", "doc": "Encode rows into CSV text"},
    "sha256_hash": {"params": ["s"], "kind": "fn", "category": "crypto", "doc": "Hex SHA-256 digest"},
    "hmac_sha256": {"params": ["key", "msg"], "kind": "fn", "category": "crypto", "doc": "Hex HMAC-SHA256 digest"},
    "utc_now": {"params": [], "kind": "fn", "category": "time", "doc": "Current UTC ISO-8601 timestamp"},
    "bit_and": {"params": ["a", "b"], "kind": "fn", "category": "bitwise", "doc": "Bitwise AND"},
    "bit_or": {"params": ["a", "b"], "kind": "fn", "category": "bitwise", "doc": "Bitwise OR"},
    "bit_xor": {"params": ["a", "b"], "kind": "fn", "category": "bitwise", "doc": "Bitwise XOR"},
    "bit_shl": {"params": ["a", "shift"], "kind": "fn", "category": "bitwise", "doc": "Bitwise left shift"},
    "bit_shr": {"params": ["a", "shift"], "kind": "fn", "category": "bitwise", "doc": "Bitwise right shift"},

    # File I/O & FFI (sandbox-gated)
    "read_file": {"params": ["path"], "kind": "fn", "category": "io", "doc": "Read UTF-8 file contents (blocked in sandbox)"},
    "write_file": {"params": ["path", "content"], "kind": "fn", "category": "io", "doc": "Write UTF-8 file (blocked in sandbox)"},
    "append_file": {"params": ["path", "content"], "kind": "fn", "category": "io", "doc": "Append UTF-8 text to file (blocked in sandbox)"},
    "file_exists": {"params": ["path"], "kind": "fn", "category": "io", "doc": "Check if file exists (blocked in sandbox)"},
    "write_bytes": {"params": ["path", "data"], "kind": "fn", "category": "io", "doc": "Write raw bytes to file (blocked in sandbox)"},
    "ffi_call": {"params": ["module", "func", "*args"], "kind": "fn", "category": "ffi", "doc": "Invoke Python module function (blocked in sandbox)"},
}

BUILTIN_NAMES: FrozenSet[str] = frozenset(BUILTIN_SIGNATURES.keys())

BUILTIN_PACKAGES: Dict[str, Tuple[str, ...]] = {
    "astro": (
        "G0", "MARS_G", "AU", "MU_EARTH", "MU_MARS", "MU_SUN",
        "hohmann_delta_v", "orbital_velocity", "escape_velocity", "vis_viva",
    ),
    "dtn-bpv7": (
        "PRIORITIES", "create_bundle", "validate_bundle", "bundle_hash",
    ),
    "tensor": (
        "dot", "norm", "add", "sub", "scale", "matmul",
        "zeros", "argmax", "softmax", "relu", "sigmoid",
    ),
    "web": (
        "response", "json_response", "ok", "bad_request", "not_found",
    ),
    "crypto": (
        "sha256", "hmac_sha256", "sign_envelope", "verify_envelope",
    ),
}


def format_mira_value(val: Any) -> str:
    if val is None:
        return "none"
    if isinstance(val, bool):
        return "true" if val else "false"
    try:
        if isinstance(val, (Quantity, TMRValue, UncertainValue, MyraStructInstance, MyraErrorValue, ResultValue)):
            return str(val) if isinstance(val, MyraErrorValue) else repr(val)
        return str(val)
    except (ValueError, OverflowError) as exc:
        raise MathError(f"Value cannot be formatted as string: {exc}") from exc
    except MemoryError as exc:
        raise BudgetError("Memory limit exceeded while formatting value") from exc
    except RecursionError as exc:
        raise MiraPGLError(
            "Maximum recursion depth exceeded while formatting value",
            code="PYR-ERR-0020",
            category="RUNTIME",
        ) from exc


def _num(x: Any, name: str = "arg") -> float:
    if isinstance(x, TMRValue):
        x = x.scrub()
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise MyraTypeError(f"{name}() expects a number, got {type(x).__name__}")
    return float(x)


def _scalar_num(x: Any, name: str = "arg") -> Any:
    if isinstance(x, TMRValue):
        x = x.scrub()
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise MyraTypeError(f"{name}() expects a number, got {type(x).__name__}")
    return x


def _int_val(x: Any, name: str = "arg") -> int:
    if isinstance(x, TMRValue):
        x = x.scrub()
    if isinstance(x, bool) or not isinstance(x, int):
        raise MyraTypeError(f"{name}() expects an integer, got {type(x).__name__}")
    return int(x)


def _seq(x: Any, name: str = "arg") -> Any:
    if not isinstance(x, (list, tuple, str, dict)):
        raise MyraTypeError(f"{name}() expects an iterable collection, got {type(x).__name__}")
    return x


# Plain data a fmt() placeholder may read with a dot. Everything else is refused:
# str.format would otherwise follow attributes into the host process.
FMT_FIELDS: List[Tuple[Any, Tuple[str, ...]]] = [
    ((int, float), ("real", "imag", "numerator", "denominator")),
    (Quantity, ("si_value", "number", "display_unit", "dim")),
    (UncertainValue, ("value", "tolerance", "min", "max")),
    (MyraErrorValue, ("message", "code", "category", "line", "col", "hint")),
    (ResultValue, ("is_ok", "is_err", "payload", "error")),
    (TMRValue, ("replicas", "label", "healed_count", "unrecoverable_count")),
    (MyraStructDef, ("name", "field_names", "field_specs")),
]
_FMT_MAX_PADDING = 10_000_000


def _count_padding(format_spec: str) -> int:
    return sum(int(n) for n in re.findall(r"[0-9]{1,18}", format_spec))


_count_padding_cached = functools.lru_cache(maxsize=256)(_count_padding)


def add_padding(total: int, format_spec: str, label: str) -> int:
    """Add the widths named in a format spec to `total`, refusing oversized output."""
    total += (_count_padding_cached if len(format_spec) <= 32 else _count_padding)(format_spec)
    if total > _FMT_MAX_PADDING:
        raise BudgetError(f"{label} padding exceeds 10,000,000 characters")
    return total


class _SafeFormatter(string.Formatter):
    """str.format limited to MiraPGL values, with bounded padding."""

    def __init__(self) -> None:
        self._padding = 0

    def get_value(self, key: Any, args: Any, kwargs: Any) -> Any:
        if isinstance(key, int) and key >= len(args):
            raise IndexError(f"Replacement index {key} out of range for positional args tuple")
        return super().get_value(key, args, kwargs)

    def get_field(self, field_name: str, args: Any, kwargs: Any) -> Any:
        first, _, _ = field_name.replace("[", ".").partition(".")
        rest = field_name[len(first):]
        obj = self.get_value(int(first) if first.isdecimal() else first, args, kwargs)
        while rest:
            if rest[0] == "[":
                key, closed, rest = rest[1:].partition("]")
                if not closed or not key:
                    raise ValueError("expected '[index]' in format string")
                if not isinstance(obj, (list, tuple, dict, str)):
                    raise TypeError(f"'{type(obj).__name__}' object is not subscriptable")
                obj = obj[int(key) if key.isdecimal() else key]
            else:
                match = re.match(r"\.([^.\[]+)", rest)
                if match is None:
                    raise ValueError("invalid field name in format string")
                name = match.group(1)
                rest = rest[match.end():]
                if not any(isinstance(obj, kind) and name in names for kind, names in FMT_FIELDS):
                    raise TypeError(f"field '{name}' is not available on '{type(obj).__name__}'")
                obj = getattr(obj, name)
        return obj, first

    def format_field(self, value: Any, format_spec: str) -> str:
        self._padding = add_padding(self._padding, format_spec, "fmt()")
        return super().format_field(value, format_spec)


@functools.lru_cache(maxsize=256)
def _is_plain_template(template: str) -> bool:
    """True when no placeholder uses a dot, an index or a nested spec, so str.format is safe."""
    padding = 0
    try:
        for _, name, spec, _ in string.Formatter().parse(template):
            if name is None:
                continue
            if "." in name or "[" in name or "{" in spec:
                return False
            padding += _count_padding(spec)
    except ValueError:
        return False
    return padding <= _FMT_MAX_PADDING


_PERCENT_SPEC = re.compile(r"%(?:%|(?:\([^)]*\))?[#0\- +]*([0-9]*)(?:\.([0-9]*))?)")


def format_percent(template: str, value: Any) -> str:
    """The text form of `%`, with the same padding bound as fmt()."""
    padding = sum(int(n[:18]) for pair in _PERCENT_SPEC.findall(template) for n in pair if n)
    if padding > _FMT_MAX_PADDING:
        raise BudgetError("'%' padding exceeds 10,000,000 characters")
    return template % value


def _pad_width(width: Any, name: str) -> int:
    w = _int_val(width, name)
    if w > _FMT_MAX_PADDING:
        raise BudgetError(f"{name}() width exceeds 10,000,000 characters")
    return w


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Quantity):
        return repr(obj)
    if isinstance(obj, UncertainValue):
        return repr(obj)
    if isinstance(obj, TMRValue):
        return obj.scrub()
    if isinstance(obj, MyraStructInstance):
        return obj.to_dict()
    if isinstance(obj, MyraErrorValue):
        return obj.to_dict()
    if isinstance(obj, ResultValue):
        return obj.to_dict()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _check_io_allowed(ctx: Optional[ExecutionContext], op: str) -> None:
    if (ctx is not None and ctx.sandbox_mode) or os.environ.get("MIRAPGL_NO_FILE_IO") == "1":
        raise SandboxError(
            f"{op}() is disabled in sandbox mode",
            hint="File I/O is disallowed in sandboxed execution.",
        )


def _resolve_io_path(path: Any, ctx: Optional[ExecutionContext], op: str) -> str:
    if not isinstance(path, str) or not path:
        raise MyraTypeError(f"{op}() expects a non-empty file path string")
    if os.path.isabs(path):
        return path
    base = ctx.base_dir if ctx is not None else "."
    return os.path.join(base, path)


def get_builtin_package(name: str, ctx: Optional[ExecutionContext] = None) -> Dict[str, Any]:
    """Return built-in catalog package module exports for `use <pkg>`."""
    if name == "astro":
        def _hohmann(r1, r2, mu=3.986004418e14):
            r1_v = r1.si_value if isinstance(r1, Quantity) else _num(r1, "hohmann_delta_v")
            r2_v = r2.si_value if isinstance(r2, Quantity) else _num(r2, "hohmann_delta_v")
            mu_v = mu.si_value if isinstance(mu, Quantity) else _num(mu, "hohmann_delta_v")
            if r1_v <= 0 or r2_v <= 0 or mu_v <= 0:
                raise MathError("hohmann_delta_v() requires positive radii and mu")
            try:
                dv1 = math.sqrt(mu_v / r1_v) * (math.sqrt(2.0 * r2_v / (r1_v + r2_v)) - 1.0)
                dv2 = math.sqrt(mu_v / r2_v) * (1.0 - math.sqrt(2.0 * r1_v / (r1_v + r2_v)))
                total = abs(dv1) + abs(dv2)
            except (ValueError, OverflowError, ZeroDivisionError) as exc:
                raise MathError(f"hohmann_delta_v() math error: {exc}") from exc
            return Quantity(total, (1, -1, 0, 0, 0), "mps")

        def _orbital_v(r, mu=3.986004418e14):
            r_v = r.si_value if isinstance(r, Quantity) else _num(r, "orbital_velocity")
            mu_v = mu.si_value if isinstance(mu, Quantity) else _num(mu, "orbital_velocity")
            if r_v <= 0 or mu_v <= 0:
                raise MathError("orbital_velocity() requires positive r and mu")
            try:
                return Quantity(math.sqrt(mu_v / r_v), (1, -1, 0, 0, 0), "mps")
            except (ValueError, OverflowError, ZeroDivisionError) as exc:
                raise MathError(f"orbital_velocity() math error: {exc}") from exc

        def _escape_v(r, mu=3.986004418e14):
            r_v = r.si_value if isinstance(r, Quantity) else _num(r, "escape_velocity")
            mu_v = mu.si_value if isinstance(mu, Quantity) else _num(mu, "escape_velocity")
            if r_v <= 0 or mu_v <= 0:
                raise MathError("escape_velocity() requires positive r and mu")
            try:
                return Quantity(math.sqrt(2.0 * mu_v / r_v), (1, -1, 0, 0, 0), "mps")
            except (ValueError, OverflowError, ZeroDivisionError) as exc:
                raise MathError(f"escape_velocity() math error: {exc}") from exc

        def _vis_viva(r, a, mu=3.986004418e14):
            r_v = r.si_value if isinstance(r, Quantity) else _num(r, "vis_viva")
            a_v = a.si_value if isinstance(a, Quantity) else _num(a, "vis_viva")
            mu_v = mu.si_value if isinstance(mu, Quantity) else _num(mu, "vis_viva")
            if r_v <= 0 or a_v == 0:
                raise MathError("vis_viva() requires positive r and non-zero a")
            try:
                val = mu_v * (2.0 / r_v - 1.0 / a_v)
                if val < 0:
                    raise MathError("vis_viva() domain error: negative v^2")
                return Quantity(math.sqrt(val), (1, -1, 0, 0, 0), "mps")
            except MiraPGLError:
                raise
            except (ValueError, OverflowError, ZeroDivisionError) as exc:
                raise MathError(f"vis_viva() math error: {exc}") from exc

        return {
            "G0": Quantity(9.80665, (1, -2, 0, 0, 0), "mps2"),
            "MARS_G": Quantity(3.72, (1, -2, 0, 0, 0), "mps2"),
            "AU": Quantity(149597870700.0, (1, 0, 0, 0, 0), "m"),
            "MU_EARTH": 3.986004418e14,
            "MU_MARS": 4.282837e13,
            "MU_SUN": 1.3271244e20,
            "hohmann_delta_v": _hohmann,
            "orbital_velocity": _orbital_v,
            "escape_velocity": _escape_v,
            "vis_viva": _vis_viva,
        }

    if name == "dtn-bpv7":
        def _create_bundle(payload, dst, priority=5, ttl_s=86400):
            prio_val = _int_val(priority, "dtn.create_bundle")
            ttl_val = ttl_s.si_value if isinstance(ttl_s, Quantity) else _num(ttl_s, "dtn.create_bundle")
            dst_str = dst if isinstance(dst, str) else format_mira_value(dst)
            try:
                encoded = json.dumps(payload, default=_json_default, sort_keys=True)
            except (TypeError, ValueError) as exc:
                raise MyraTypeError(f"dtn.create_bundle() payload is not serializable: {exc}") from exc
            return {
                "version": 7,
                "payload": payload,
                "destination": dst_str,
                "priority": prio_val,
                "ttl_s": ttl_val,
                "checksum": hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16],
            }

        def _validate_bundle(bundle):
            return isinstance(bundle, dict) and bundle.get("version") == 7 and "payload" in bundle and "destination" in bundle

        def _bundle_hash(b):
            try:
                encoded = json.dumps(b, default=_json_default, sort_keys=True)
            except (TypeError, ValueError) as exc:
                raise MyraTypeError(f"dtn.bundle_hash() argument is not serializable: {exc}") from exc
            return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

        return {
            "PRIORITIES": {"LOW": 1, "NORMAL": 5, "HIGH": 8, "CRITICAL": 10},
            "create_bundle": _create_bundle,
            "validate_bundle": _validate_bundle,
            "bundle_hash": _bundle_hash,
        }

    if name == "tensor":
        def _dot(a, b):
            if not isinstance(a, list) or not isinstance(b, list) or len(a) != len(b):
                raise MyraTypeError("tensor.dot() expects equal-length lists")
            try:
                return sum(_scalar_num(x, "tensor.dot") * _scalar_num(y, "tensor.dot") for x, y in zip(a, b))
            except MiraPGLError:
                raise
            except (TypeError, ValueError, OverflowError) as exc:
                raise MathError(f"tensor.dot() math error: {exc}") from exc

        def _norm(a):
            if not isinstance(a, list):
                raise MyraTypeError("tensor.norm() expects a list")
            try:
                return math.sqrt(sum(_scalar_num(x, "tensor.norm") ** 2 for x in a))
            except MiraPGLError:
                raise
            except (TypeError, ValueError, OverflowError) as exc:
                raise MathError(f"tensor.norm() math error: {exc}") from exc

        def _add(a, b):
            if not isinstance(a, list) or not isinstance(b, list) or len(a) != len(b):
                raise MyraTypeError("tensor.add() expects equal-length lists")
            try:
                return [_scalar_num(x, "tensor.add") + _scalar_num(y, "tensor.add") for x, y in zip(a, b)]
            except MiraPGLError:
                raise
            except (TypeError, ValueError, OverflowError) as exc:
                raise MathError(f"tensor.add() math error: {exc}") from exc

        def _sub(a, b):
            if not isinstance(a, list) or not isinstance(b, list) or len(a) != len(b):
                raise MyraTypeError("tensor.sub() expects equal-length lists")
            try:
                return [_scalar_num(x, "tensor.sub") - _scalar_num(y, "tensor.sub") for x, y in zip(a, b)]
            except MiraPGLError:
                raise
            except (TypeError, ValueError, OverflowError) as exc:
                raise MathError(f"tensor.sub() math error: {exc}") from exc

        def _scale(a, s):
            if not isinstance(a, list):
                raise MyraTypeError("tensor.scale() expects a list")
            sv = _scalar_num(s, "tensor.scale")
            try:
                return [_scalar_num(x, "tensor.scale") * sv for x in a]
            except MiraPGLError:
                raise
            except (TypeError, ValueError, OverflowError) as exc:
                raise MathError(f"tensor.scale() math error: {exc}") from exc

        def _matmul(A, B):
            if not isinstance(A, list) or not isinstance(B, list) or not A or not B:
                raise MyraTypeError("tensor.matmul() expects non-empty 2D lists")
            if not all(isinstance(r, list) and r for r in A) or not all(isinstance(r, list) and r for r in B):
                raise MyraTypeError("tensor.matmul() expects non-empty 2D lists")
            rows_a, cols_a = len(A), len(A[0])
            rows_b, cols_b = len(B), len(B[0])
            if any(len(r) != cols_a for r in A) or any(len(r) != cols_b for r in B):
                raise MyraTypeError("tensor.matmul() expects rectangular 2D lists")
            if cols_a != rows_b:
                raise MyraTypeError(f"tensor.matmul() shape mismatch: ({rows_a}x{cols_a}) vs ({rows_b}x{cols_b})")
            try:
                return [[sum(A[i][k] * B[k][j] for k in range(cols_a)) for j in range(cols_b)] for i in range(rows_a)]
            except (TypeError, ValueError, OverflowError) as exc:
                raise MyraTypeError(f"tensor.matmul() numeric elements required: {exc}") from exc

        def _argmax(a):
            if not isinstance(a, list) or not a:
                raise BoundsError("tensor.argmax() expects a non-empty list")
            try:
                return max(range(len(a)), key=lambda i: a[i])
            except TypeError as exc:
                raise MyraTypeError(f"tensor.argmax() incomparable elements: {exc}") from exc

        def _softmax(a):
            if not isinstance(a, list) or not a:
                raise BoundsError("tensor.softmax() expects a non-empty list")
            try:
                nums = [_num(x, "tensor.softmax") for x in a]
                m = max(nums)
                exps = [math.exp(x - m) for x in nums]
                s = sum(exps)
                if s == 0.0 or math.isnan(s):
                    raise MathError("tensor.softmax() numerical underflow/NaN")
                return [e / s for e in exps]
            except MiraPGLError:
                raise
            except (TypeError, ValueError, OverflowError, ZeroDivisionError) as exc:
                raise MathError(f"tensor.softmax() math error: {exc}") from exc

        def _zeros(n, cols=None):
            rows = _int_val(n, "tensor.zeros")
            if rows < 0:
                raise BoundsError("tensor.zeros() size cannot be negative")
            if cols is None:
                if rows > 10_000_000:
                    raise BudgetError("tensor.zeros() size exceeds maximum allowed (10,000,000)")
                return [0.0] * rows
            c = _int_val(cols, "tensor.zeros")
            if c < 0:
                raise BoundsError("tensor.zeros() column count cannot be negative")
            if rows * c > 10_000_000:
                raise BudgetError("tensor.zeros() matrix size exceeds maximum allowed (10,000,000)")
            return [[0.0] * c for _ in range(rows)]

        def _relu(x):
            v = _num(x, "tensor.relu")
            return max(0.0, v)

        def _sigmoid(x):
            v = _num(x, "tensor.sigmoid")
            if math.isnan(v):
                raise MathError("tensor.sigmoid() NaN input")
            return 1.0 / (1.0 + math.exp(-max(-500.0, min(500.0, v))))

        return {
            "dot": _dot,
            "norm": _norm,
            "add": _add,
            "sub": _sub,
            "scale": _scale,
            "matmul": _matmul,
            "zeros": _zeros,
            "argmax": _argmax,
            "softmax": _softmax,
            "relu": _relu,
            "sigmoid": _sigmoid,
        }

    if name == "web":
        def _response(status, body, headers=None):
            st = _int_val(status, "web.response")
            return {"status": st, "body": body, "headers": headers or {"Content-Type": "application/json"}}

        def _json_response(data, status=200):
            st = _int_val(status, "web.json_response")
            try:
                encoded = json.dumps(data, default=_json_default)
            except (TypeError, ValueError) as exc:
                raise MyraTypeError(f"web.json_response() data is not JSON serializable: {exc}") from exc
            return {"status": st, "body": encoded, "headers": {"Content-Type": "application/json"}}

        return {
            "response": _response,
            "json_response": _json_response,
            "ok": lambda data: {"status": 200, "body": data},
            "bad_request": lambda msg="Bad request": {"status": 400, "error": format_mira_value(msg)},
            "not_found": lambda msg="Not found": {"status": 404, "error": format_mira_value(msg)},
        }

    if name == "crypto":
        def _sign_envelope(payload, secret):
            try:
                encoded = json.dumps(payload, default=_json_default, sort_keys=True)
            except (TypeError, ValueError) as exc:
                raise MyraTypeError(f"crypto.sign_envelope() payload is not serializable: {exc}") from exc
            sec_str = secret if isinstance(secret, str) else format_mira_value(secret)
            sig = hmac.new(sec_str.encode("utf-8"), encoded.encode("utf-8"), hashlib.sha256).hexdigest()
            return {"payload": payload, "hmac_sha256": sig}

        def _verify_envelope(envelope, secret):
            if not isinstance(envelope, dict) or "payload" not in envelope or "hmac_sha256" not in envelope:
                return False
            try:
                encoded = json.dumps(envelope["payload"], default=_json_default, sort_keys=True)
            except (TypeError, ValueError) as exc:
                raise MyraTypeError(f"crypto.verify_envelope() payload is not serializable: {exc}") from exc
            sec_str = secret if isinstance(secret, str) else format_mira_value(secret)
            expected = hmac.new(sec_str.encode("utf-8"), encoded.encode("utf-8"), hashlib.sha256).hexdigest()
            mac = envelope["hmac_sha256"]
            mac_str = mac if isinstance(mac, str) else format_mira_value(mac)
            return hmac.compare_digest(expected, mac_str)

        def _sha256(s):
            txt = s if isinstance(s, str) else format_mira_value(s)
            return hashlib.sha256(txt.encode("utf-8")).hexdigest()

        def _hmac_fn(k, m):
            ks = k if isinstance(k, str) else format_mira_value(k)
            ms = m if isinstance(m, str) else format_mira_value(m)
            return hmac.new(ks.encode("utf-8"), ms.encode("utf-8"), hashlib.sha256).hexdigest()

        return {
            "sha256": _sha256,
            "hmac_sha256": _hmac_fn,
            "sign_envelope": _sign_envelope,
            "verify_envelope": _verify_envelope,
        }

    raise MyraImportError(f"Unknown built-in package '{name}'")


def install_stdlib(
    env_define: Callable[..., None],
    context: Optional[ExecutionContext] = None,
    call_fn: Optional[Callable[[Any, List[Any], Dict[str, Any]], Any]] = None,
) -> None:
    def _invoke(fn: Any, args: List[Any]) -> Any:
        if call_fn is not None:
            return call_fn(fn, args, {})
        if callable(fn):
            return fn(*args)
        raise MyraTypeError(f"Object {fn!r} is not callable")

    # ---- Math ----
    def _sqrt(x):
        v = _num(x, "math_sqrt")
        if v < 0:
            raise MathError(f"math_sqrt() domain error for negative input {v}")
        return math.sqrt(v)

    def _asin(x):
        v = _num(x, "math_asin")
        if v < -1.0 or v > 1.0:
            raise MathError(f"math_asin() domain error: {v} not in [-1, 1]")
        return math.asin(v)

    def _acos(x):
        v = _num(x, "math_acos")
        if v < -1.0 or v > 1.0:
            raise MathError(f"math_acos() domain error: {v} not in [-1, 1]")
        return math.acos(v)

    def _log(x, base=None):
        v = _num(x, "math_log")
        if v <= 0:
            raise MathError(f"math_log() domain error for non-positive input {v}")
        if base is None:
            return math.log(v)
        b = _num(base, "math_log")
        if b <= 0 or b == 1.0:
            raise MathError(f"math_log() invalid base {b}")
        return math.log(v, b)

    def _pow(x, y):
        if isinstance(x, Quantity):
            return x ** y
        try:
            return math.pow(_num(x, "math_pow"), _num(y, "math_pow"))
        except (ValueError, OverflowError) as exc:
            raise MathError(f"math_pow() math error: {exc}") from exc

    def _exp(x):
        try:
            return math.exp(_num(x, "math_exp"))
        except (ValueError, OverflowError) as exc:
            raise MathError(f"math_exp() math error: {exc}") from exc

    def _sin(x):
        try:
            return math.sin(_num(x, "math_sin"))
        except (ValueError, OverflowError) as exc:
            raise MathError(f"math_sin() math error: {exc}") from exc

    def _cos(x):
        try:
            return math.cos(_num(x, "math_cos"))
        except (ValueError, OverflowError) as exc:
            raise MathError(f"math_cos() math error: {exc}") from exc

    def _tan(x):
        try:
            return math.tan(_num(x, "math_tan"))
        except (ValueError, OverflowError) as exc:
            raise MathError(f"math_tan() math error: {exc}") from exc

    def _floor(x):
        try:
            return math.floor(_num(x, "math_floor"))
        except (ValueError, OverflowError) as exc:
            raise MathError(f"math_floor() math error: {exc}") from exc

    def _ceil(x):
        try:
            return math.ceil(_num(x, "math_ceil"))
        except (ValueError, OverflowError) as exc:
            raise MathError(f"math_ceil() math error: {exc}") from exc

    def _clamp(x, lo, hi):
        try:
            if x < lo:
                return lo
            if x > hi:
                return hi
            return x
        except TypeError as exc:
            raise MyraTypeError(f"clamp() incompatible types: {exc}") from exc

    def _lerp(a, b, t):
        tv = _num(t, "lerp")
        try:
            return a + (b - a) * tv
        except MiraPGLError:
            raise
        except Exception as exc:
            raise MyraTypeError(f"lerp() incompatible arguments: {exc}") from exc

    def _min(*args):
        if not args:
            raise MyraTypeError("min() expected at least 1 argument")
        items_list = list(args[0]) if len(args) == 1 and isinstance(args[0], (list, tuple)) else list(args)
        if not items_list:
            raise BoundsError("min() arg is an empty sequence")
        try:
            best = items_list[0]
            for item in items_list[1:]:
                if item < best:
                    best = item
            return best
        except MiraPGLError:
            raise
        except Exception as exc:
            raise MyraTypeError(f"min() incompatible element types: {exc}") from exc

    def _max(*args):
        if not args:
            raise MyraTypeError("max() expected at least 1 argument")
        items_list = list(args[0]) if len(args) == 1 and isinstance(args[0], (list, tuple)) else list(args)
        if not items_list:
            raise BoundsError("max() arg is an empty sequence")
        try:
            best = items_list[0]
            for item in items_list[1:]:
                if item > best:
                    best = item
            return best
        except MiraPGLError:
            raise
        except Exception as exc:
            raise MyraTypeError(f"max() incompatible element types: {exc}") from exc

    def _sum(seq, *start):
        if not isinstance(seq, (list, tuple)):
            raise MyraTypeError("sum() expects a list")
        if len(start) > 1:
            raise MyraTypeError("sum() takes at most 2 arguments")
        if not seq:
            return start[0] if start else 0
        try:
            acc = start[0] if start else seq[0]
            rest = seq if start else seq[1:]
            for item in rest:
                acc = acc + item
            return acc
        except MiraPGLError:
            raise
        except Exception as exc:
            raise MyraTypeError(f"sum() incompatible element types: {exc}") from exc

    # ---- Vector ----
    def _vec_dot(a, b):
        if not isinstance(a, list) or not isinstance(b, list):
            raise MyraTypeError("vec_dot() expects two lists")
        if len(a) != len(b):
            raise BoundsError(f"vec_dot() length mismatch: {len(a)} vs {len(b)}")
        try:
            return sum(x * y for x, y in zip(a, b))
        except Exception as exc:
            raise MyraTypeError(f"vec_dot() numeric elements required: {exc}") from exc

    def _vec_norm(a):
        if not isinstance(a, list):
            raise MyraTypeError("vec_norm() expects a list")
        try:
            return math.sqrt(sum(x * x for x in a))
        except Exception as exc:
            raise MyraTypeError(f"vec_norm() numeric elements required: {exc}") from exc

    # ---- Collections & Functional ----
    def _sorted(seq, reverse=False, key=None):
        seq = _seq(seq, "sorted")
        items_list = list(seq)
        try:
            if key is not None:
                return sorted(items_list, key=lambda el: _invoke(key, [el]), reverse=bool(reverse))
            return sorted(items_list, reverse=bool(reverse))
        except MiraPGLError:
            raise
        except Exception as exc:
            raise MyraTypeError(f"sorted() cannot compare elements: {exc}") from exc

    def _reversed(seq):
        seq = _seq(seq, "reversed")
        if isinstance(seq, str):
            return seq[::-1]
        return list(reversed(list(seq)))

    def _enumerate(seq, start=0):
        seq = _seq(seq, "enumerate")
        return [[i, v] for i, v in enumerate(seq, start=_int_val(start, "enumerate"))]

    def _zip(*seqs):
        for s in seqs:
            _seq(s, "zip")
        return [list(tup) for tup in zip(*seqs)]

    def _map(fn, seq):
        seq = _seq(seq, "map")
        return [_invoke(fn, [el]) for el in seq]

    def _filter(fn, seq):
        seq = _seq(seq, "filter")
        return [el for el in seq if bool(_invoke(fn, [el]))]

    def _reduce(fn, seq, *initial):
        seq = _seq(seq, "reduce")
        if len(initial) > 1:
            raise MyraTypeError("reduce() takes 2 or 3 arguments")
        it = iter(seq)
        if initial:
            acc = initial[0]
        else:
            try:
                acc = next(it)
            except StopIteration:
                raise BoundsError("reduce() of empty sequence with no initial value")
        for el in it:
            acc = _invoke(fn, [acc, el])
        return acc

    def _keys(d):
        if not isinstance(d, dict):
            raise MyraTypeError("keys() expects a dict")
        return list(d.keys())

    def _values(d):
        if not isinstance(d, dict):
            raise MyraTypeError("values() expects a dict")
        return list(d.values())

    def _items(d):
        if not isinstance(d, dict):
            raise MyraTypeError("items() expects a dict")
        return [[k, v] for k, v in d.items()]

    def _has_key(d, k):
        if not isinstance(d, dict):
            raise MyraTypeError("has_key() expects a dict")
        return k in d

    def _unique(seq):
        seq = _seq(seq, "unique")
        out = []
        for el in seq:
            if el not in out:
                out.append(el)
        return out

    def _pop(container, *args):
        if isinstance(container, list):
            if context is not None:
                context.check_mutable(container)
            if not container:
                raise BoundsError("pop() from empty list")
            idx = _int_val(args[0], "pop") if args else -1
            try:
                return container.pop(idx)
            except IndexError as exc:
                raise BoundsError(f"pop() index {idx} out of range") from exc
        if isinstance(container, dict):
            if context is not None:
                context.check_mutable(container)
            if not args:
                raise MyraTypeError("pop() on dict requires a key")
            k = args[0]
            if k in container:
                return container.pop(k)
            if len(args) > 1:
                return args[1]
            raise BoundsError(f"Key {k!r} not found in dict")
        raise MyraTypeError("pop() expects a list or dict")

    def _extend(lst, other):
        if not isinstance(lst, list):
            raise MyraTypeError("extend() expects a list as first argument")
        if context is not None:
            context.check_mutable(lst)
        _seq(other, "extend")
        lst.extend(other)
        return lst

    # ---- Richer map / list primitives (JSON-policy support) ----
    def _get(d, k, *default):
        if not isinstance(d, dict):
            raise MyraTypeError("get() expects a dict")
        if k in d:
            return d[k]
        if len(default) > 1:
            raise MyraTypeError("get() takes at most 3 arguments")
        return default[0] if default else None

    def _merge(a, b):
        if not isinstance(a, dict) or not isinstance(b, dict):
            raise MyraTypeError("merge() expects two dicts")
        out = dict(a)
        out.update(b)
        return out

    def _map_copy(d):
        if not isinstance(d, dict):
            raise MyraTypeError("map_copy() expects a dict")
        return dict(d)

    def _del_key(d, k):
        if not isinstance(d, dict):
            raise MyraTypeError("del_key() expects a dict")
        if context is not None:
            context.check_mutable(d)
        if k not in d:
            raise BoundsError(f"del_key() key {k!r} not found in dict")
        del d[k]
        return d

    def _index_of(seq, item):
        if not isinstance(seq, (list, tuple)):
            raise MyraTypeError("index_of() expects a list")
        for i, el in enumerate(seq):
            try:
                if el == item:
                    return i
            except MiraPGLError:
                continue
        return -1

    def _insert(lst, idx, item):
        if not isinstance(lst, list):
            raise MyraTypeError("insert() expects a list")
        if context is not None:
            context.check_mutable(lst)
        i = _int_val(idx, "insert")
        if i < 0 or i > len(lst):
            raise BoundsError(f"insert() index {i} out of range for length {len(lst)}")
        lst.insert(i, item)
        return lst

    def _remove_at(lst, idx):
        if not isinstance(lst, list):
            raise MyraTypeError("remove_at() expects a list")
        if context is not None:
            context.check_mutable(lst)
        i = _int_val(idx, "remove_at")
        if i < 0 or i >= len(lst):
            raise BoundsError(f"remove_at() index {i} out of range for length {len(lst)}")
        return lst.pop(i)

    def _first(seq):
        seq = _seq(seq, "first")
        if len(seq) == 0:
            raise BoundsError("first() from empty sequence")
        return seq[0]

    def _last(seq):
        seq = _seq(seq, "last")
        if len(seq) == 0:
            raise BoundsError("last() from empty sequence")
        return seq[-1]

    def _flatten(nested):
        if not isinstance(nested, (list, tuple)):
            raise MyraTypeError("flatten() expects a list of lists")
        out = []
        for el in nested:
            if isinstance(el, (list, tuple)):
                out.extend(el)
            else:
                out.append(el)
        return out

    def _chunk(lst, size):
        if not isinstance(lst, list):
            raise MyraTypeError("chunk() expects a list")
        n = _int_val(size, "chunk")
        if n <= 0:
            raise MathError(f"chunk() size must be positive, got {n}")
        return [lst[i:i + n] for i in range(0, len(lst), n)]

    def _count(seq, item):
        if isinstance(seq, str):
            sub = _str_arg(item, "count")
            return seq.count(sub)
        if isinstance(seq, (list, tuple)):
            n = 0
            for el in seq:
                try:
                    if el == item:
                        n += 1
                except MiraPGLError:
                    continue
            return n
        raise MyraTypeError("count() expects a list or string")

    # ---- Strings ----
    def _str_arg(s, fn_name):
        if not isinstance(s, str):
            raise MyraTypeError(f"{fn_name}() expects a string, got {type(s).__name__}")
        return s

    def _split(s, sep=None):
        s = _str_arg(s, "split")
        if sep is not None:
            sep = _str_arg(sep, "split")
            if sep == "":
                raise MyraTypeError("split() separator cannot be empty")
        return s.split(sep)

    def _join(sep, items_seq):
        sep = _str_arg(sep, "join")
        _seq(items_seq, "join")
        return sep.join(format_mira_value(x) for x in items_seq)

    def _trim(s, chars=None):
        s = _str_arg(s, "trim")
        if chars is not None:
            chars = _str_arg(chars, "trim")
            return s.strip(chars)
        return s.strip()

    def _replace(s, old, new):
        return _str_arg(s, "replace").replace(_str_arg(old, "replace"), _str_arg(new, "replace"))

    def _contains(haystack, needle):
        if isinstance(haystack, str):
            return _str_arg(needle, "contains") in haystack
        if isinstance(haystack, (list, tuple, dict)):
            return needle in haystack
        raise MyraTypeError("contains() expects string, list, or dict")

    def _ord(ch):
        ch = _str_arg(ch, "ord")
        if len(ch) != 1:
            raise MyraTypeError(f"ord() expected a character of length 1, got length {len(ch)}")
        return ord(ch)

    def _chr(code):
        c = _int_val(code, "chr")
        if c < 0 or c > 0x10FFFF:
            raise MathError(f"chr() code point {c} out of range 0..0x10FFFF")
        return chr(c)

    def _substr(s, start, length=None):
        s = _str_arg(s, "substr")
        st = _int_val(start, "substr")
        if length is None:
            return s[st:]
        ln = _int_val(length, "substr")
        if ln < 0:
            return ""
        return s[st:st + ln]

    def _fmt(template, *args):
        template = _str_arg(template, "fmt")
        try:
            if len(template) <= 1000 and _is_plain_template(template):
                return template.format(*args)
            return _SafeFormatter().vformat(template, args, {})
        except BudgetError:
            raise
        except Exception as exc:
            raise MyraTypeError(f"fmt() formatting error: {exc}") from exc

    def _find(s, sub):
        return _str_arg(s, "find").find(_str_arg(sub, "find"))

    def _count_sub(s, sub):
        return _str_arg(s, "count_sub").count(_str_arg(sub, "count_sub"))

    def _repeat(s, n):
        times = _int_val(n, "repeat")
        if times < 0:
            raise MathError(f"repeat() count must be >= 0, got {times}")
        if times * len(_str_arg(s, "repeat")) > 1_000_000:
            raise BudgetError("repeat() result exceeds 1,000,000 characters")
        return s * times

    def _pad_left(s, width, fill=None):
        s = _str_arg(s, "pad_left")
        w = _pad_width(width, "pad_left")
        if fill is None:
            return s.rjust(w)
        f = _str_arg(fill, "pad_left")
        if len(f) != 1:
            raise MyraTypeError("pad_left() fill must be a single character")
        return s.rjust(w, f)

    def _pad_right(s, width, fill=None):
        s = _str_arg(s, "pad_right")
        w = _pad_width(width, "pad_right")
        if fill is None:
            return s.ljust(w)
        f = _str_arg(fill, "pad_right")
        if len(f) != 1:
            raise MyraTypeError("pad_right() fill must be a single character")
        return s.ljust(w, f)

    def _char_at(s, idx):
        s = _str_arg(s, "char_at")
        i = _int_val(idx, "char_at")
        if i < 0 or i >= len(s):
            raise BoundsError(f"char_at() index {i} out of range for length {len(s)}")
        return s[i]

    def _split_lines(s):
        return _str_arg(s, "split_lines").splitlines()

    # ---- Data / Crypto / Time / Bitwise ----
    def _json_encode(obj):
        try:
            return json.dumps(obj, default=_json_default)
        except Exception as exc:
            raise MyraTypeError(f"json_encode() failed: {exc}") from exc

    def _json_decode(s):
        if not isinstance(s, str):
            raise MyraTypeError("json_decode() expects a JSON string")
        try:
            return json.loads(s)
        except Exception as exc:
            raise MyraTypeError(f"json_decode() invalid JSON: {exc}") from exc

    def _csv_parse(text):
        if not isinstance(text, str):
            raise MyraTypeError("csv_parse() expects a string")
        try:
            return list(csv.reader(io.StringIO(text)))
        except csv.Error as exc:
            raise MyraTypeError(f"csv_parse() invalid CSV: {exc}") from exc

    def _csv_encode(rows):
        if not isinstance(rows, list):
            raise MyraTypeError("csv_encode() expects a list of rows")
        buf = io.StringIO()
        try:
            writer = csv.writer(buf, lineterminator="\n")
            for row in rows:
                if isinstance(row, (list, tuple)):
                    writer.writerow(row)
                else:
                    writer.writerow([row])
        except csv.Error as exc:
            raise MyraTypeError(f"csv_encode() failed: {exc}") from exc
        return buf.getvalue()

    def _hmac_sha256(key, msg):
        ks = key if isinstance(key, str) else format_mira_value(key)
        ms = msg if isinstance(msg, str) else format_mira_value(msg)
        return hmac.new(ks.encode("utf-8"), ms.encode("utf-8"), hashlib.sha256).hexdigest()

    def _utc_now():
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _bit_shl(a, s):
        av = _int_val(a, "bit_shl")
        sv = _int_val(s, "bit_shl")
        if sv < 0:
            raise MathError("bit_shl() negative shift count")
        return av << sv

    def _bit_shr(a, s):
        av = _int_val(a, "bit_shr")
        sv = _int_val(s, "bit_shr")
        if sv < 0:
            raise MathError("bit_shr() negative shift count")
        return av >> sv

    # ---- Units & RNG ----
    def _quantity(val, unit):
        v = _num(val, "quantity")
        if not isinstance(unit, str):
            raise MyraTypeError("quantity() unit must be a string")
        return Quantity.from_unit(v, unit, custom_units=context.custom_units if context else None)

    # ---- Result (typed business errors) ----
    def _ok(value):
        return ResultValue(True, payload=value)

    def _err(message):
        if isinstance(message, ResultValue):
            raise MyraTypeError("err() expects an error payload, not a Result")
        return ResultValue(False, error=message)

    def _define_unit(name, scale_qty):
        if context is not None:
            return context.define_unit(name, scale_qty)
        raise UnitError("define_unit() requires an active ExecutionContext")

    def _set_seed(seed):
        s = _int_val(seed, "set_seed")
        if context is not None:
            context.rng.set_seed(s)
        return s

    def _rand():
        if context is not None:
            return context.rng.rand()
        raise MiraPGLError("rand() requires an active ExecutionContext")

    def _rand_range(lo, hi):
        if context is not None:
            return context.rng.rand_range(lo, hi)
        raise MiraPGLError("rand_range() requires an active ExecutionContext")

    # ---- File I/O & FFI (sandbox-enforced) ----
    def _read_file(path):
        _check_io_allowed(context, "read_file")
        p = _resolve_io_path(path, context, "read_file")
        try:
            with open(p, "r", encoding="utf-8") as f:
                return f.read()
        except Exception as exc:
            raise MiraIOError(f"read_file('{path}') failed: {exc}") from exc

    def _write_file(path, content):
        _check_io_allowed(context, "write_file")
        p = _resolve_io_path(path, context, "write_file")
        try:
            parent = os.path.dirname(p)
            if parent:
                os.makedirs(parent, exist_ok=True)
            text = content if isinstance(content, str) else format_mira_value(content)
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
            return len(text)
        except Exception as exc:
            raise MiraIOError(f"write_file('{path}') failed: {exc}") from exc

    def _append_file(path, content):
        _check_io_allowed(context, "append_file")
        p = _resolve_io_path(path, context, "append_file")
        try:
            parent = os.path.dirname(p)
            if parent:
                os.makedirs(parent, exist_ok=True)
            text = content if isinstance(content, str) else format_mira_value(content)
            with open(p, "a", encoding="utf-8") as f:
                f.write(text)
            return len(text)
        except Exception as exc:
            raise MiraIOError(f"append_file('{path}') failed: {exc}") from exc

    def _file_exists(path):
        _check_io_allowed(context, "file_exists")
        p = _resolve_io_path(path, context, "file_exists")
        return os.path.exists(p)

    def _write_bytes(path, data):
        _check_io_allowed(context, "write_bytes")
        p = _resolve_io_path(path, context, "write_bytes")
        try:
            parent = os.path.dirname(p)
            if parent:
                os.makedirs(parent, exist_ok=True)
            if isinstance(data, (bytes, bytearray)):
                raw = bytes(data)
            elif isinstance(data, list):
                raw = bytes(int(b) for b in data)
            elif isinstance(data, str):
                raw = data.encode("utf-8")
            else:
                raise MyraTypeError("write_bytes() expects bytes, list of ints, or string")
            with open(p, "wb") as f:
                f.write(raw)
            return len(raw)
        except MiraPGLError:
            raise
        except Exception as exc:
            raise MiraIOError(f"write_bytes('{path}') failed: {exc}") from exc

    def _ffi_call(mod_name, fn_name, *args):
        is_sandbox = context.sandbox_mode if context is not None else False
        return ffi_call(mod_name, fn_name, *args, sandbox_mode=is_sandbox)

    builtins: Dict[str, Any] = {
        # Math
        "math_sin": _sin,
        "math_cos": _cos,
        "math_tan": _tan,
        "math_asin": _asin,
        "math_acos": _acos,
        "math_atan2": lambda y, x: math.atan2(_num(y, "math_atan2"), _num(x, "math_atan2")),
        "math_sqrt": _sqrt,
        "math_pow": _pow,
        "math_exp": _exp,
        "math_log": _log,
        "math_floor": _floor,
        "math_ceil": _ceil,
        "math_pi": math.pi,
        "math_e": math.e,
        "clamp": _clamp,
        "lerp": _lerp,
        "min": _min,
        "max": _max,
        "sum": _sum,

        # Vector
        "vec_dot": _vec_dot,
        "vec_norm": _vec_norm,

        # Collections & functional
        "sorted": _sorted,
        "reversed": _reversed,
        "enumerate": _enumerate,
        "zip": _zip,
        "map": _map,
        "filter": _filter,
        "reduce": _reduce,
        "any": lambda seq: any(_seq(seq, "any")),
        "all": lambda seq: all(_seq(seq, "all")),
        "keys": _keys,
        "values": _values,
        "items": _items,
        "has_key": _has_key,
        "get": _get,
        "merge": _merge,
        "map_copy": _map_copy,
        "del_key": _del_key,
        "unique": _unique,
        "index_of": _index_of,
        "insert": _insert,
        "remove_at": _remove_at,
        "first": _first,
        "last": _last,
        "flatten": _flatten,
        "chunk": _chunk,
        "count": _count,
        "pop": _pop,
        "extend": _extend,

        # Strings
        "split": _split,
        "join": _join,
        "trim": _trim,
        "upper": lambda s: _str_arg(s, "upper").upper(),
        "lower": lambda s: _str_arg(s, "lower").lower(),
        "replace": _replace,
        "contains": _contains,
        "starts_with": lambda s, p: _str_arg(s, "starts_with").startswith(_str_arg(p, "starts_with")),
        "ends_with": lambda s, p: _str_arg(s, "ends_with").endswith(_str_arg(p, "ends_with")),
        "ord": _ord,
        "chr": _chr,
        "substr": _substr,
        "find": _find,
        "count_sub": _count_sub,
        "repeat": _repeat,
        "pad_left": _pad_left,
        "pad_right": _pad_right,
        "char_at": _char_at,
        "split_lines": _split_lines,
        "fmt": _fmt,

        # Data / Crypto / Time / Bitwise
        "json_encode": _json_encode,
        "json_decode": _json_decode,
        "csv_parse": _csv_parse,
        "csv_encode": _csv_encode,
        "sha256_hash": lambda s: hashlib.sha256(format_mira_value(s).encode("utf-8")).hexdigest(),
        "hmac_sha256": _hmac_sha256,
        "utc_now": _utc_now,
        "bit_and": lambda a, b: _int_val(a, "bit_and") & _int_val(b, "bit_and"),
        "bit_or": lambda a, b: _int_val(a, "bit_or") | _int_val(b, "bit_or"),
        "bit_xor": lambda a, b: _int_val(a, "bit_xor") ^ _int_val(b, "bit_xor"),
        "bit_shl": _bit_shl,
        "bit_shr": _bit_shr,

        # Units, RNG, IO, FFI, Ownership
        "quantity": _quantity,
        "define_unit": _define_unit,
        "ok": _ok,
        "err": _err,
        "set_seed": _set_seed,
        "rand": _rand,
        "rand_range": _rand_range,
        "read_file": _read_file,
        "write_file": _write_file,
        "append_file": _append_file,
        "file_exists": _file_exists,
        "write_bytes": _write_bytes,
        "ffi_call": _ffi_call,
        "move": lambda x: x,
    }
    for name, fn in builtins.items():
        env_define(name, fn, is_const=True)
