# DeepSeek V4.1 Flash Free (High) Technical Audit (Windows 11 / Python 3.14.4)

> **Provenance:** Automated verification and benchmark audit executed with DeepSeek V4.1 Flash Free (`high` variant) on 2027-01-01 against local checkout `aa4ab49`. Commissioned by the maintainer; not a third-party certification or security review.

## 1. Executive Summary

| Area | Result |
| :--- | :--- |
| Core safety features | **Verified** — static unit checking, interval uncertainty, non-catchable step/energy budgets, TMR self-healing, DTN priority/TTL, and sandbox/transport tamper gating all behaved as documented in the tests run. |
| Test suite | **73 / 74 tests passed.** One test fails because it hardcodes an outdated example count (`10` expected, `11` present). |
| `night_shift.mj` sample | **Passed** static check, lint, format check, embedded tests (2/2), interpreter, bytecode VM, sandbox, and Rust codegen emission. |
| Performance (Python-hosted engines) | **MiraPGL interpreter and VM are 11–33x slower end-to-end and 51–222x slower in-process than CPython 3.14** on the tested microbenchmarks. Outputs matched exactly. |
| Bytecode VM vs interpreter | **Near parity.** VM was ~10% faster on recursive `fib(22)` but 12–18% slower on loop workloads; it is not a consistent speedup. |
| Rust / native Rust | **Not verified in this environment.** `rustc`, `cargo`, and a prebuilt native binary were absent. Rust codegen emits a crate, but it could not be compiled or timed here. |
| Documentation accuracy | **Several discrepancies found** (see Findings). Most notably, `docs/BENCHMARKS_AND_AUDIT.md` claims three workloads are measured while `compare_mirapgl_python_rust.py` measures only one. |

## 2. Environment and Methodology

| Item | Value |
| :--- | :--- |
| OS | Windows 11 (build 22621) |
| CPU | Intel Core i5-8265U @ 1.60 GHz, 4 cores / 8 logical processors |
| Python | 3.14.4 (CPython) |
| MiraPGL | Local checkout `aa4ab49`; CLI help banner prints `v1.0.0`; `version` reports `mirapgl-lang v1.1.0` |
| Rust | `rustc` and `cargo` not installed; no `native/mirapgl-rs/target/release` binary present |
| Runs | 5 executions per engine/workload; median reported |
| Raw results | `benchmarks/deepseek_audit/benchmark_results_2027-01.json` |
| Reproducible runner | `benchmarks/deepseek_audit/audit_compare.py` |

- **CLI timing** measures full subprocess wall time (process startup + import + parse/compile + execution).
- **In-process timing** removes process startup. For Python, source is compiled first and `exec` is timed. For MiraPGL, `Interpreter.run_source` / `MiraPGLVM.run_source` is timed, which includes lexing, parsing, and execution.
- **Output equivalence:** every non-empty workload produced identical final output across Python, MiraPGL interpreter, and MiraPGL VM (`199990000`, `19999900000`, `17711`).
- Run-to-run variance was observed on this laptop (one VM `sum_200k` CLI run was an outlier at ~3.6 s); medians are reported.

Reproduce with:

```bash
python benchmarks/deepseek_audit/audit_compare.py --runs 5
python benchmarks/deepseek_audit/audit_compare.py --runs 5 --json audit_results.json
```

## 3. Performance Results

### 3.1 End-to-End CLI Wall Time (Median ms, Includes Process Startup)

| Workload | Python 3 | MiraPGL Interpreter | Ratio vs Python | MiraPGL VM | Ratio vs Python | Rust (`rustc -O`) | MiraPGL Native Rust |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `sum_loop(20_000)` | 37.1 | 429.6 | 11.6x slower | 429.1 | 11.6x slower | N/A* | N/A* |
| `sum_loop(200_000)` | 73.0 | 2181.5 | 29.9x slower | 2377.4 | 32.6x slower | N/A* | N/A* |
| `fib(22)` | 39.8 | 959.0 | 24.1x slower | 880.5 | 22.1x slower | N/A* | N/A* |
| Empty baseline | 34.3 | 251.1 | 7.3x slower | 262.8 | 7.7x slower | N/A* | N/A* |

*\* `rustc`/`cargo` were not installed and no native MiraPGL release binary was present in this checkout.*

### 3.2 In-Process Execution Time (Median ms, Process Startup Excluded)

| Workload | Python 3 | MiraPGL Interpreter | Ratio vs Python | MiraPGL VM | Ratio vs Python |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `sum_loop(20_000)` | 2.71 | 171.32 | 63.2x slower | 191.13 | 70.5x slower |
| `sum_loop(200_000)` | 36.33 | 1843.93 | 50.8x slower | 2173.69 | 59.8x slower |
| `fib(22)` | 3.31 | 735.75 | 222.3x slower | 659.06 | 199.1x slower |
| Empty baseline | ~0.00 | 0.43 | — | 0.51 | — |

### 3.3 Interpretation

1. **Startup cost:** MiraPGL's CLI startup overhead is ~250 ms per invocation versus ~34 ms for Python due to importing the Python-hosted toolchain.
2. **Compute cost:** Python-hosted interpreter and VM modes are 51–222x slower than CPython on these microbenchmarks.
3. **VM parity:** The bytecode VM is near parity with the tree-walk interpreter (~10% faster on `fib(22)`, 12–18% slower on loops) and should not be framed as a general speedup.
4. **Existing repo script:** Running `python benchmarks/compare_mirapgl_python_rust.py` on the same machine yielded Python `95.1 ms`, MiraPGL Interpreter `805.1 ms`, and MiraPGL VM `804.5 ms` (median of 3, includes startup).

## 4. Verification Evidence

### 4.1 Test Suites

| Suite | Result |
| :--- | :--- |
| `python -m unittest test_mirapgl` | 11 / 11 passed (0.014 s) |
| `python -m unittest test_environment` | 5 / 5 passed (0.401 s) |
| `python -m unittest test_v03` | 9 / 9 passed (0.106 s) |
| `python -m unittest tests.test_ai_first_shot_r2` | 6 / 6 passed (6.957 s) |
| `python -m unittest tests.test_commercial_r1` | **19 / 20 passed; 1 failed** (11.892 s) — line 338 expects 10 examples, found 11 |
| `python -m unittest tests.test_gate2_regressions` | 23 / 23 passed (1.167 s) |
| `python mirapgl/dry_check.py` | **PASS** — 15 checks, 2,791 unique IDs, 0 duplicates |
| **Total** | **73 / 74 passed** |

### 4.2 Safety Spot Checks

- **Static unit mismatch:** `python mirapgl.py check examples/unit_mismatch.mj` exited `1` with `error[PYR-ERR-0001] (UNIT): Static dimensional mismatch for '+': cannot combine [m] with [s]`.
- **Non-catchable budgets:** `try/catch` wrapping an infinite loop inside `budget steps=100` and `spend(2 Wh)` inside `budget energy=1 Wh` both terminated with `BudgetError` (exit `1`) on both interpreter and VM; `catch` never ran.
- **Interval uncertainty:** `2.4 m +- 0.15 m` produced `min=2.25 m max=2.55 m`; multiplying by `2` produced `y_min=4.5 m y_max=5.1 m` on both interpreter and VM.
- **`night_shift.mj` sample:** Passed `check`, `lint`, `fmt --check`, `test` (2/2), `run`, `vm`, `sandbox --steps 20000` (20.7 ms), and `build --target rust` (crate emitted). Brute-force verification over all 32 subsets confirmed `Science score: 25` at `420 Wh` is the unique optimum; lowering energy budget to `419 Wh` triggered `BudgetError`, step budget `500` triggered `BudgetError`, and `1000` succeeded.

## 5. Findings and Recommendations

| # | Severity | Finding | Recommendation | Status |
| :--- | :--- | :--- | :--- | :--- |
| **D1** | Medium | `tests/test_commercial_r1.py:338` hardcodes `len(examples/*.mj) == 10`; repo now has 11 examples. | Update expected count dynamically (or to 11) and run `tests/` in CI. | Open (`aa4ab49`) |
| **D2** | Medium | `docs/BENCHMARKS_AND_AUDIT.md` states `compare_mirapgl_python_rust.py` measures 3 workloads, but it only runs `sum_loop(20000)`. | Implement missing workloads or align the documentation. | Open (`aa4ab49`) |
| **D3** | Low-Medium | Version metadata mismatch across `pyproject.toml` (`1.1.0`), CLI help banner (`v1.0.0`), `mirapgl version` (mixed `1.1.0`/`1.0.0`), `CHANGELOG.md` (`1.0.0`), and `README.md`. | Align release metadata and changelog before tagging the next release. | Open (`aa4ab49`) |
| **D4** | Medium | Rust / native Rust targets unverified in this environment (`rustc`/`cargo` absent). | Publish CI-generated Rust benchmark artifacts with toolchain versions. | Open (`aa4ab49`) |
| **D5** | Low | `benchmarks/simulate_comparison.py` marks library-capable Python tasks as `FAIL` because they are not built into stdlib. | Reword to `"Not built-in (requires library or custom code)"` and reserve `FAIL` for unsafe defaults. | Open (`aa4ab49`) |
| **D6** | Low | `docs/BENCHMARKS_AND_AUDIT.md` previously lacked measured numeric tables. | Keep measured tables and reproducible JSON links updated in docs. | Addressed |
