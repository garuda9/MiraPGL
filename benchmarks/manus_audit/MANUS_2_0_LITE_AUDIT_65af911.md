# Manus 2.0 Lite Independent Audit: MiraPGL vs Python vs Rust

> **Provenance:** External verification audit executed with Manus 2.0 Lite at the maintainer's request against commit `65af911717e59887384e19eb1ff6a19159fbe30c` (`2027-01-01`) of `garuda9/MiraPGL`. All measurements below were reproduced on the audit host from a clean clone.

## 1. Environment

| Item | Value |
| :--- | :--- |
| Repository commit | `65af911717e59887384e19eb1ff6a19159fbe30c` |
| Host | `linux-aarch64` (ARM64 sandbox, 6 cores, ~9 GB RAM) |
| CPython | `3.12.3` |
| `rustc` / `cargo` | `1.97.1` |
| MiraPGL native binary | Built locally via `cargo build --release --manifest-path native/mirapgl-rs/Cargo.toml` (773 KB, zero external crates, 2 dead-code warnings on `Stmt` fields) |
| Method | Median of 5 runs per cell (7 for startup), `perf_counter` |

## 2. Benchmarks (Median ms)

### 2.1 End-to-End Subprocess (Includes Startup)

| Workload | Rust (`rustc -O`) | MiraPGL Native | Python 3.12 | MiraPGL VM | MiraPGL Interpreter |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `sum_loop(20000)` | 0.79 | 13.75 | 15.33 | 312.37 | 344.43 |
| `fib(25)` | 1.15 | 519.58 | 29.78 | 2523.94 | 5092.37 |
| `unit_safety(2000)` | 0.78 | 7.74 | 14.17 | 203.38 | 199.46 |
| `knapsack_n14` | 0.80 | 1893.88 | 18.66 | 1333.46 | 1687.18 |

### 2.2 In-Process (Excludes Startup)

| Workload | Python 3.12 | MiraPGL VM | MiraPGL Interpreter |
| :--- | ---: | ---: | ---: |
| `sum_loop(20000)` | 1.59 | 191.93 | 211.91 |
| `fib(25)` | 15.49 | 2370.12 | 4358.88 |
| `unit_safety(2000)` | 0.70 | 67.58 | 67.70 |
| `knapsack_n14` | 4.89 | 1202.12 | 1537.15 |

### 2.3 Startup Overhead (Empty Program, Subprocess, Median of 7)

| Python 3.12 | MiraPGL Interpreter | MiraPGL VM | MiraPGL Native | Rust (`rustc -O`) |
| ---: | ---: | ---: | ---: | ---: |
| 14.20 ms | 138.73 ms | 139.92 ms | 0.92 ms | 0.78 ms |

## 3. Test Suites & Cross-Engine Parity at `65af911`

- Root CI suites: `test_mirapgl.py` (11/11), `test_v03.py` (9/9), `test_environment.py` (5/5), `mirapgl/dry_check.py` (15/15; 2,791 unique IDs, 0 duplicates).
- `tests/` discovery: **47/49 PASS, 2 FAIL** (`test_zero_traceback_on_huge_pow_range_and_str_mul` and `test_linter_formatter_and_fixer`).
- **11-example × 3-engine parity:** Interpreter and VM produced identical stdout on all 11 examples (exit codes matched across all 3 engines). Native stdout differed cosmetically on 8 files (float formatting such as `3344 N` vs `3344.28 N`, `SIM_FRAME` JSON key ordering, and error prefix text), which caused `mars_edl_flight_computer.mj` telemetry hashes to differ (`744dfad1...` vs `16040273...`).

## 4. Ranked Findings (`A1`–`A9`)

| ID | Severity | Location | Finding | Status at `65af911` |
| :--- | :--- | :--- | :--- | :--- |
| **A1** | CRITICAL | `mirapgl/backends/rust_codegen.py` | `RUST_RUNTIME_PRELUDE` is a non-raw string; emitted Rust fails `rustc -O` with 18 errors. | Open (Qwen F1) |
| **A2** | HIGH | `mirapgl/vm.py` | VM lacks 10M repetition guard and >100,000 exponent cap present in `interpreter.py`. | Open (Qwen F2/F3) |
| **A3** | HIGH | `native/mirapgl-rs/src/main.rs:4074`; `rust_codegen.py:560` | `wrapping_pow` silently wraps `2 ** 63` to `-9223372036854775808` and `2 ** 10_000_000` to `0`. | Open (Qwen F4) |
| **A4** | MEDIUM | Cross-backend | Integer range divergence: arbitrary-precision ints (Python engines) vs `i64` (native Rust). | Open (Qwen F5) |
| **A5** | MEDIUM | `native/mirapgl-rs/src/main.rs` | Native runtime rejects `str * int` (`MyraTypeError`). | Open (Qwen F6) |
| **A6** | MEDIUM | Cross-backend | `Quantity` float formatting divergence (`2.001e+06 m` vs `2001000 m`; `3344 N` vs `3344.28 N`), affecting hash-chained formatted output. | Open (Qwen F9) |
| **A7** | MEDIUM | `.github/workflows/mirapgl-ci.yml` | CI did not run `tests/` or compile Rust codegen output with `rustc`. | Open (Qwen F7) |
| **A8** | LOW | `tests/test_commercial_r1.py:338` | Hardcoded `len(examples/*.mj) == 10` fails with 11 examples. | Open (Qwen F8 / DeepSeek D1) |
| **A9** | LOW | `native/mirapgl-rs/src/main.rs` | `cargo build --release` emits 2 dead-code warnings on `Stmt` fields. | New in this audit |
