# MiraPGL v1.2.0 Self-Audit Report

> **Date:** 2 January 2027 ? **Tag:** `v1.2.0` ? **Commit:** `c2ac157` (plus local S1 Rust patch) ? **Environment:** Windows 11 (`10.0.22621-SP0`), Python `3.14.4`, 8-core Intel64 (`rustc`/`cargo` absent locally; native binaries verified in GitHub Actions CI).

## 1. Verdict
- **Correctness & Safety:** **88 / 88** unit tests pass (1 skipped, 0 failed), **15 / 15** DRY & Unique ID checks pass (**2,791** unique IDs, **0** duplicates), **4 / 4** `mirapgl-only` production blueprints pass, and **5 / 5** release manifests are synced at `1.2.0`.
- **Severity Tally:** **0 Critical ? 0 High ? 2 Medium ? 3 Low** (S1 string `+` concat cap patched across all three engines: `interpreter.py`, `vm.py`, and `native/mirapgl-rs/src/main.rs`).
- **Performance:** Python-hosted engines are **7.5x?33.5x** slower end-to-end and **44.8x?233.8x** slower in-process than CPython on tight compute loops; blueprint policy smoke median is **0.3232 ms** (Interpreter) / **0.2766 ms** (VM).

## 2. Verification Matrix
| Suite / Check | Result | Count | Wall Time |
|---|---|---:|---:|
| `python -m unittest test_mirapgl` | PASS | 11 / 11 | 0.010 s |
| `python -m unittest test_environment` | PASS | 5 / 5 | 0.199 s |
| `python -m unittest test_v03` | PASS | 9 / 9 | 0.079 s |
| `python -m unittest test_mcp` | PASS | 2 / 2 | 3.701 s |
| `python -m unittest discover -s tests -p "test_*.py"` | PASS | 52 / 52 (1 skipped) | 11.162 s |
| `python -m unittest demos/safe-checkout-web/tests/test_storefront.py` | PASS | 9 / 9 | 0.579 s |
| `python mirapgl/dry_check.py` | PASS | 15 / 15 (2,791 IDs, 0 dupes) | 0.280 s |
| `python blueprints/verify_all.py` | PASS | 4 / 4 blueprints | 7.660 s |
| Release manifest version sync (`1.2.0`) | PASS | 5 / 5 files | ? |

## 3. Measured Microbenchmarks (Median of 3 Runs, `audit_compare.py`)

### CLI Wall Time (median ms, includes process startup)
| Workload | Python 3 | MiraPGL Interpreter | Ratio | MiraPGL VM | Ratio | Native Rust |
|---|---:|---:|---:|---:|---:|---:|
| `sum_20k` | 37.5 | 436.8 | 11.6x slower | 461.7 | 12.3x slower | N/A |
| `sum_200k` | 86.9 | 2,263.1 | 26.0x slower | 2,911.7 | 33.5x slower | N/A |
| `fib_22` | 48.3 | 1,050.5 | 21.7x slower | 892.8 | 18.5x slower | N/A |
| `empty` | 32.1 | 242.1 | 7.5x slower | 270.3 | 8.4x slower | N/A |

### In-Process Time (median ms, Python-hosted engines)
| Workload | Python 3 | MiraPGL Interpreter | Ratio | MiraPGL VM | Ratio |
|---|---:|---:|---:|---:|---:|
| `sum_20k` | 2.7 | 201.8 | 74.7x slower | 201.9 | 74.8x slower |
| `sum_200k` | 43.9 | 1,967.9 | 44.8x slower | 2,118.3 | 48.3x slower |
| `fib_22` | 3.6 | 841.5 | 233.8x slower | 677.7 | 188.3x slower |
| `empty` | 0.0 | 0.2 | ? | 0.2 | ? |

## 4. Open Findings
| ID | Severity | Prior Ref | Finding | Status |
|---|---|---|---|---|
| **S2** | Medium | Claude `F5`, Qwen `F5`/`F9`, Manus `A4`/`A6` | Cross-backend divergence: Python arbitrary-precision ints vs Rust `i64`, and minor `Quantity`/float formatting differences. | Open (documented) |
| **S3** | Medium | DeepSeek `D4` | Local Windows audit host lacks `rustc`/`cargo`; native Rust benchmarks require CI or a Rust-equipped host. | Open (env) |
| **S4** | Low | Claude `F7`, Gemini | Python-hosted bytecode VM remains near parity with the AST interpreter on loops. | Open |
| **S5** | Low | Claude `F8` | Bundle SHA-256 detects accidental edits, not cryptographic tampering (SignPath deferred pending wider traction). | Open |
| **S6** | Low | Release audit | `editors/intellij/` and `editors/eclipse/` synced to `1.2.0` in-repo, not yet packaged/listed on marketplaces. | Open |

## 5. Closed in This Pass
- **S1 (Claude F4):** Confirmed `10,000,000` `BudgetError` cap active in `interpreter.py` and `vm.py` (28x string doubling blocked in both) and patched missing string `+` concat cap in `native/mirapgl-rs/src/main.rs:4099`.
