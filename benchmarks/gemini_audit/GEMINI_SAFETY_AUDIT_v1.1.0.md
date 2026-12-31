# Independent Safety & Feature Benchmark Audit ? MiraPGL `v1.1.0`

**Date:** 2027-01-01
**Target:** `garuda9/MiraPGL` (`v1.1.0`, local Windows 11 / CPython 3.14.4; Linux CI verified green on `main`)
**Scope:** Independent technical audit of Section 7.1 (*Feature & Safety Comparison*) and measured in-process millisecond (`ms`) benchmarks across all 5 executable safety pillars.

## 1. Executive Summary

All 5 executable safety pillars claimed in Section 7.1?5D dimensional units, interval uncertainty (`+-`), non-catchable compute budgets (`budget`), software triple-modular redundancy (`tmr()`), and runtime contracts (`require`/`ensure`)?are implemented, verified, and executed cleanly on both the MiraPGL AST Interpreter and Bytecode VM in `v1.1.0`.

Measured latency on CPython 3.14.4 spans **7.13 ms to 40.41 ms** per 2,000 iterations on the Interpreter (`3.6?20.2 ?s/iter`) and **12.89 ms to 52.25 ms** per 2,000 iterations on the Bytecode VM (`6.4?26.1 ?s/iter`). This envelope is practical for agent guardrails, orchestration, validation scripts, and low-rate control loops (10?100 Hz), while kHz real-time workloads should target the AOT Rust backend (`mirapgl compile`), which is verified compiling and passing CI on Linux.

## 2. Measured Feature Benchmarks (Milliseconds)

**Environment:** Windows 11, CPython 3.14.4, MiraPGL `v1.1.0`
**Workload:** `N = 2,000` iterations per feature, median of 5 in-process runs

| Feature Benchmark (2,000 iters) | Py3 Baseline (ms) | MiraPGL Interp (ms) | MiraPGL VM (ms) | Interp / Py3 | VM / Py3 | VM / Interp |
|---|---:|---:|---:|---:|---:|---:|
| 1. Dimensional units (`10 m / 2 s`) | 0.11 | 25.92 | 37.71 | 235.6x | 342.8x | 1.45x |
| 2. Interval uncertainty (`+-`, `.min`/`.max`) | 0.63 | 31.11 | 43.67 | 49.4x | 69.3x | 1.40x |
| 3. Compute budget (`budget steps=50000`) | 0.15 | 7.61 | 12.89 | 50.7x | 85.9x | 1.69x |
| 4. Fault-tolerant TMR (`tmr(42)`) | 0.15 | 7.13 | 13.60 | 47.5x | 90.7x | 1.91x |
| 5. Contracts (`require` / `ensure`) | 0.22 | 40.41 | 52.25 | 183.7x | 237.5x | 1.29x |

### Methodology Notes
- **MiraPGL Interpreter:** Timed AST execution on a pre-parsed `Program`.
- **MiraPGL Bytecode VM:** Timed `MiraPGLVM().run(src)`, which includes lexing, parsing, bytecode compilation, and execution (~0.5?1 ms compile overhead on 6?9 line scripts).
- **Python 3 Baseline:** Timed raw unchecked float math and manual stdlib logic (no external `pint` or `uncertainties` packages). Against checked third-party Python libraries (`pint`, `mpmath.iv`/`uncertainties`), MiraPGL's relative overhead is substantially narrower.

## 3. Row-by-Row Technical Audit of Section 7.1

| Capability | Audit Assessment | Recommended Precision / Caveat |
|---|---|---|
| **Dimensional unit checking** | **Verified.** Zero-import literal syntax (`10 m / 2 s`) works natively with static and runtime checks. | Note that Rust crates (`uom`) erase units at compile time with zero runtime cost, whereas MiraPGL carries runtime `Quantity` structs. |
| **Interval uncertainty (`+-`)** | **Verified.** Worst-case corner-bound arithmetic (`.min` / `.max`) executes natively. | Distinguish MiraPGL's worst-case interval enclosures from Python `uncertainties`'s first-order statistical/Gaussian error propagation. |
| **Non-catchable budgets** | **Verified.** `BudgetError` is non-catchable inside `.mj` `try/catch` blocks. | Keep the boundary explicit: in-process language metering is complementary to?not a replacement for?OS/container memory and syscall isolation. |
| **Fault-tolerant state (TMR)** | **Verified.** `tmr()` majority voting and healing work natively. | Clarify that `tmr()` is in-process software redundancy (ideal for simulation/testing), not hardware ECC or lockstep CPU isolation. |
| **Formal contracts** | **Verified.** `require` and `ensure` are always enforced at runtime (non-strippable). | Prefer **"Runtime Design-by-Contract (`require` / `ensure`, non-strippable)"** rather than "formal contracts," which implies static/SMT proofs (SPARK, Dafny, Kani). |
| **Compile-time memory & concurrency safety** | **Honest and accurate.** Explicitly marked `Not claimed`. | Emitted AOT Rust uses `Rc<RefCell<...>>` (single-threaded memory safety without static `Send`/`Sync` concurrency). |
| **Runtime dependencies** | **Needs apples-to-apples wording.** | Separate *core runtime dependencies* (zero external packages for all three stdlibs) from *built-in safety coverage* (native in MiraPGL vs. external PyPI/crates.io packages in Python/Rust). |

## 4. Key Performance Findings

1. **Bytecode VM vs. AST Interpreter on CPython (`1.29x?1.91x` slower on VM):** Even discounting parse/compile time inside `VM.run(src)`, CPython's per-opcode dispatch and stack manipulation make the Python-hosted VM slower than the tree-walk Interpreter on short safety-heavy loops. Position the VM as a portable bytecode target and **AOT Rust (`mirapgl compile`)** as the performance engine.
2. **Primary per-iteration cost drivers:** Runtime contracts (`40.41 ms` Interp / `52.25 ms` VM) and dimensional units (`25.92 ms` Interp / `37.71 ms` VM) are the heaviest features due to per-call frame allocation + triple contract checks and per-operation `Quantity` object allocation.
3. **CI & Release Status (`v1.1.0`):** `MiraPGL Release` (`v1.1.0`) published all 7 assets, and `MiraPGL CI` on `main` is green across Python tests, DRY/ID checks (2,791 unique IDs), zero-warning native Rust build, and `rustc` AOT codegen compilation.
