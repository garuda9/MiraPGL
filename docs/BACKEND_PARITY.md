# Cross-Backend Parity — Python Interpreter, Bytecode VM, Native Rust

Status: living document. Established by S2 (V19). Each difference lists the
affected backends, the exact behavior, and the resolution (`Aligned`,
`Documented`, or `Guarded`).

Backends covered:

- **Interpreter** — `mirapgl/interpreter.py` (reference implementation, CPython semantics).
- **VM** — `mirapgl/vm.py` (bytecode stack machine, runs in CPython).
- **Native runtime** — `native/mirapgl-rs/`, the standalone binary. The daemon, the C ABI
  and the browser (wasm) runtime are the same engine.
- **Rust emitter** — `mirapgl/backends/rust_codegen.py` (`mirapgl compile`), which turns one
  program into a Rust crate. Where the two differ, the row says so.

---

## 1. Integers: arbitrary precision (Python) vs `i64` (Rust) — `Guarded` + `Documented`

| Aspect | Interpreter / VM | Native (i64) |
|---|---|---|
| Range | unlimited (CPython bignum) | −2⁶³ … 2⁶³−1 |
| Overflow | never | `+`, `−`, `*` stop with an integer-overflow error instead of silently wrapping |
| Exponentiation | bignum `pow` (exponent cap 100,000) | checked `i64` power: `3 ** 39` is exact, `3 ** 40` stops with `OverflowError` |
| `//` and `%` with negatives | round toward −∞; `%` takes the divisor's sign | the same since 1.2.1 (`-7 // 2` is `-4`, `-7 % 3` is `2`); earlier releases truncated toward zero |

Rules for portable `.mj` programs:

1. Keep integer magnitudes within the signed 64-bit range in code that is
   intended for the native backend.
2. Integer overflow on the native backend is a hard runtime error, never a
   wrapped value. This matches MiraPGL's fail-fast safety philosophy; the
   Python engines raise `BudgetError`/`MemoryError` guards for runaway
   growth at far larger magnitudes (see the 10,000,000 `BudgetError` cap for
   string concatenation in `mirapgl/interpreter.py`, `mirapgl/vm.py`, and
   `native/mirapgl-rs/src/main.rs`).
3. Hex/binary/octal literals parse identically on all backends.

Resolution: overflow behavior is **guarded** (checked arithmetic emitted by
`rust_codegen.py`: `rt_checked_add/sub/mul`); remaining bignum capability
difference is **documented** here. Python engines keep full bignum support.

## 2. Quantity float formatting — `Documented`

| Aspect | Interpreter / VM | Native |
|---|---|---|
| Quantity display | `{val:.4g}` (4 significant digits; scientific below `0.001` and from `10000`), e.g. `60 cm`, `0.45 kg`, `12345 g` → `1.234e+04 g` | rounded to 4 decimals with trailing zeros removed, e.g. `60 cm`, `0.45 kg`, `12345 g`. Small magnitudes lose digits: `0.00005 kg` displays as `0.0001 kg`, so print `.value` or a smaller unit |
| Bare float display | Python `str()` (shortest-roundtrip) | the same digits, never in exponent form: `1e20` prints `100000000000000000000`, `1.5e-7` prints `0.00000015` |
| Map display | insertion order, `{'b': 1, 'a': 2}` | key order, `{"a": 2, "b": 1}` |

Consequences and rules:

1. **Never branch on `print` output.** Display formatting is not a stable
   interface across backends. Compare `.value` numbers or quantities instead.
2. `.value`, `.min`, `.max`, `.number`, and `.to(unit)` return/produce
   IEEE-754 doubles identically on all backends; comparisons use the same
   `rel_tol=1e-9`-style closeness on Quantity `==` in all engines.
3. Tests that assert display text must use tolerance comparisons
   (`> lo` / `< hi`) rather than `==` on displayed strings.
4. The native display differences above are open. They affect printed text
   only, and every stored value is unchanged.

## 3. Uncertainty intervals with offset units — `Aligned` (V19)

`uncertain(x, tol)` treats `tol` as a *delta*. Offset units (`degC`) no
longer leak their offset into the spread: `uncertain(20 degC, 1 degC)` spans
`19 degC … 21 degC` on the Interpreter, VM, and the native backend
(`_tolerance_as_delta` in `runtime.py`, `rt_tolerance_delta` in the emitted
Rust). The tolerance re-displays in the dimension's base unit (`K`) on all
backends.

## 4. Unary negative quantity literals — `Aligned` (V19)

`-10 degC` parses as the literal `quantity(-10, "degC")` (`263.15 K`), not
`-(10 degC)`. The fix lives in the shared parser (`parse_unary` in `parser.py`), so the Interpreter, VM, and the Rust AOT emitter all see the
same AST. Applies to compound units (`-30 m/s`) and plain numbers.
The standalone native runtime has its own parser and follows the same rule since 1.2.1.
Precedence is unaffected: `-2 ** 2` is still `-4`.

## 5. Error taxonomy — `Aligned`

| Error | Interpreter / VM | Native |
|---|---|---|
| `ContractError` (`require`/`ensure`) | `CONTRACT` | panic `ContractError:` |
| `MathError` (division by zero, overflow, domain) | `MATH` | panic `MathError:` |
| `BudgetError` (steps/energy, 10M string cap) | `BUDGET` | panic `BudgetError:` |
| `UnitError` (dimension mismatch) | `UNIT` | panic `UnitError:` |

`BudgetError` is non-catchable on all backends (`try/catch` cannot intercept
it); it terminates execution.

## 6. Known non-differences (verified identical)

- DTN/TMR semantics, budget accounting, and contract evaluation order.
- The 21 richer map/list/string primitives added in V19
  (`merge`, `get`, `map_copy`, `del_key`, `index_of`, `insert`, `remove_at`,
  `first`, `last`, `flatten`, `chunk`, `count`, `find`, `count_sub`,
  `repeat`, `pad_left`, `pad_right`, `char_at`, `split_lines`) behave
  identically on the Interpreter, the VM and the native runtime (see
  `tests/test_language_fixes_r2.py` and `tests/test_native_runtime.py`).
  The Rust emitter does not support them yet: `mirapgl compile` on a program
  that calls one fails with an unresolved symbol rather than misbehaving.
