# Qwen4-Max High Technical Audit (v1.0.2 Snapshot)

> **Provenance:** Automated verification and stress-test audit executed with Qwen4-Max High against commit `ae49fb8` (`v1.0.2`) on `linux-x86_64` (2027-01-01). Commissioned by the maintainer; not a third-party security review.

## 1. Environment & Verified Artifacts

- **Repository commit:** `ae49fb8` (`v1.0.2`)
- **Host platform:** `linux-x86_64`
- **Runtimes tested:** CPython `3.13.13`, `rustc 1.85.0`, official `mirapgl-v1.0.2-linux-x86_64` release binary (SHA-256 verified against `SHA256SUMS.txt`)
- **Reproducible runner:** `benchmarks/qwen_audit/benchmark_runner.py`
- **Raw recorded timings:** `benchmarks/qwen_audit/benchmark_results_v1.0.2.txt`

## 2. Test Suite Results at `ae49fb8`

| Suite | In CI? | Result | Notes |
| :--- | :--- | :--- | :--- |
| `test_mirapgl.py` | Yes | 11 / 11 PASS | Core language, units, intervals, TMR, budgets |
| `test_v03.py` | Yes | 9 / 9 PASS | Codegen test checks substrings only (does not invoke `rustc`) |
| `test_environment.py` | Yes | 5 / 5 PASS | Environment & runtime checks |
| `mirapgl/dry_check.py` | Yes | 15 / 15 PASS | 2,791 registry IDs, 0 duplicates |
| `tests/test_ai_first_shot_r2.py` | No | 6 / 6 PASS | End-to-end safety scenarios |
| `tests/test_gate2_regressions.py` | No | 22 / 23 (1 FAIL) | Fails `test_zero_traceback_on_huge_pow_range_and_str_mul` (see F2/F3) |
| `tests/test_commercial_r1.py` | No | 19 / 20 (1 FAIL) | Stale assertion `len(examples/*.mj) == 10`; repo has 11 (see F8) |

### Verified Core Guarantees
- Compile-time dimensional analysis (`W * hr -> Wh`, unit-consistent comparisons)
- Interval uncertainty propagation (`+-` conservative bounds)
- Triple Modular Redundancy (TMR majority voting, auto-heal, `RadiationError` on 2-of-3 divergence)
- Non-catchable `BudgetError` across all three execution engines
- Sandbox gate, SHA-256 transport tamper rejection, and zero third-party runtime dependencies
- End-to-end validation of `night_shift.mj` across `check`, `lint`, `fmt`, `run`, `vm`, `test`, and `sandbox` (`Science score: 25`, `150 Wh`)

## 3. Measured Benchmarks (Median of 3 Runs, ms)

*Single-platform (`linux-x86_64`) median-of-3 timings on a shared host; treat ratios as directional rather than absolute.*

| Workload | Rust (`rustc -O`) | MiraPGL Native (`v1.0.2`) | Python 3.13 (subproc / in-proc) | MiraPGL VM (subproc / in-proc) | MiraPGL Interp (subproc / in-proc) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `sum_loop(20000)` | 1.15 ms | 7.25 ms | 11.46 / 1.41 ms | 228.34 / 127.15 ms | 281.56 / 182.28 ms |
| `fib(25)` | 1.30 ms | 302.24 ms | 23.11 / 13.18 ms | 2081.06 / 1983.37 ms | 3240.93 / 3121.27 ms |
| `unit_safety(2000)` | 0.85 ms | 4.59 ms | 11.74 / 0.85 ms | 149.70 / 52.66 ms | 166.38 / 63.93 ms |

**Key takeaway:** The standalone Rust binary beats CPython end-to-end on short CLI runs (`sum_loop` and `unit_safety`) due to near-zero startup overhead, but is ~13x slower than CPython on recursive `fib(25)` because `mirapgl-rs` is still a tree-walk interpreter rather than an AOT-compiled binary. Fixing **F1** unlocks native `rustc`-compiled output.

## 4. Ranked Findings & Tracking Status

| ID | Severity | Location | Finding | Status |
| :--- | :--- | :--- | :--- | :--- |
| **F1** | CRITICAL | `mirapgl/backends/rust_codegen.py:80` | `RUST_RUNTIME_PRELUDE = """\` is a non-raw Python string; Rust escape sequences (`'\\'`, `"\\\""`, `'\n'`) are consumed before emission, causing `rustc` to fail with 18 errors even on `print(1)`. | Open (`ae49fb8`) |
| **F2** | HIGH | `mirapgl/vm.py:1453-1454` | Bytecode VM lacks the 10M sequence-repetition guard present in `interpreter.py:1076-1082` (`"a" * 1_000_000_000` allocates ~1 GB; `[1,2] * 50_000_000` allocates 100M elements). | Open (`ae49fb8`) |
| **F3** | HIGH | `mirapgl/vm.py:1467-1470` | Bytecode VM lacks the exponent cap (>100,000) present in `interpreter.py:1107` (`2 ** 10_000_000` is evaluated). | Open (`ae49fb8`) |
| **F4** | HIGH | `native/mirapgl-rs/src/main.rs:4074` | Native exponentiation uses `a.wrapping_pow(b as u32)`, silently wrapping `2 ** 63` to `-9223372036854775808` and `2 ** 10_000_000` to `0` (`rust_codegen.py:560` also uses `x.pow(y as u32)`). Should use `checked_pow` and raise `OverflowError`. | Open (`ae49fb8`) |
| **F5** | MEDIUM | Cross-backend | Integer range divergence: Python-hosted engines use arbitrary-precision integers while the Rust native runtime uses `i64`. | Open (`ae49fb8`) |
| **F6** | MEDIUM | `native/mirapgl-rs/src/main.rs` | Native runtime rejects `str * int` (`MyraTypeError: expected number, got a`). | Open (`ae49fb8`) |
| **F7** | MEDIUM | `.github/workflows/mirapgl-ci.yml` | CI does not execute the `tests/` suite or compile emitted Rust codegen output with `rustc`. | Open (`ae49fb8`) |
| **F8** | LOW | `tests/test_commercial_r1.py:338` | Hardcoded assertion `len(examples/*.mj) == 10` fails now that `examples/` contains 11 programs. | Open (`ae49fb8`) |
| **F9** | LOW | Cross-backend | `Quantity` display formatting diverges (`2.001e+06 m` in interpreter vs. `2001000 m` in native). | Open (`ae49fb8`) |
