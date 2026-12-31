# MiraPGL vs. Python vs. Rust — Comparison & Independent Audit

This document compares **MiraPGL** against **Python 3** and **Rust** on real engineering criteria and provides an honest independent audit of where MiraPGL stands today, including its current limitations.

---

## 1. Head-to-Head Engineering Comparison

| Criterion | MiraPGL (`.mj`) | Python 3 | Rust |
| :--- | :--- | :--- | :--- |
| **Primary Strength** | Built-in safety primitives (units, budgets, TMR, sandbox gate) with simple Python-like syntax | Massive library ecosystem (AI/ML, web, data) and rapid prototyping | Maximum native performance, zero-cost abstractions, compile-time memory safety |
| **Dimensional Units** | Native 5D `(L, T, M, K, I)` checking in language & runtime | External libraries (`pint`, `astropy`); runtime overhead | External crates (`uom`, `dimensioned`); verbose type signatures |
| **Non-Catchable Compute Budgets** | Native (`budget steps=..., energy=...`); `BudgetError` cannot be caught | No native step budget; requires OS-level sandboxing or containers | Requires custom instrumentation or WASM fuel metering |
| **Interval Uncertainty (`+-`)** | Built-in syntax and propagation | External libraries (`uncertainties`) | External crates |
| **Fault-Tolerant State (TMR)** | Built-in (`tmr`, majority voting, auto-heal) | Manual implementation | Manual implementation |
| **Sandbox → Live Gating** | Built-in (`sandbox`, SHA-256 `transport`, atomic `live` + `rollback`) | External CI/CD tooling | External CI/CD tooling |
| **Execution Options** | Interpreter, Bytecode VM, Rust AOT codegen, standalone Rust binary | CPython interpreter (plus C extensions / PyPy) | Native LLVM-compiled machine code |
| **Runtime Dependencies** | Zero external Python or Rust dependencies in core toolchain | Large stdlib; heavy third-party dependency graphs common | Cargo ecosystem (crates.io) |
| **Raw Compute Speed** | Fast in native Rust binary / AOT Rust; slower in Python-hosted interpreter/VM | Slow in pure Python; very fast via NumPy/C/Rust extensions | Fastest baseline across general workloads |
| **Ecosystem Maturity** | Early (v1.0, small built-in package set) | Mature, industry standard | Mature, fast-growing systems standard |

---

## 2. Reproducible Benchmark Suite

Instead of publishing unverified marketing numbers, MiraPGL ships a reproducible benchmark script you can run directly on your own machine:

```bash
python benchmarks/compare_mirapgl_python_rust.py
```

The script times identical workloads across:
1. **Python 3** (local `python` runtime)
2. **MiraPGL Interpreter** (`mirapgl/interpreter.py`)
3. **MiraPGL Bytecode VM** (`mirapgl/vm.py`)
4. **MiraPGL Native Rust Binary** (`native/mirapgl-rs/target/release/mirapgl`, when built)
5. **Native Rust (`rustc -O`)** (when `rustc` is installed locally)

Workloads measured:
- **Loop arithmetic** (integer/float accumulation)
- **Recursive Fibonacci** (function call overhead)
- **Unit & contract safety check** (dimensional math + `require` validation)

---

## 3. Independent Technical Audit (v1.0)

### Verified Strengths
1. **Cohesive Safety Model:** Putting dimensional units, interval bounds, contracts, and non-catchable execution budgets directly into the language removes an entire class of integration bugs in robotics, IoT, and AI agent guardrails.
2. **Clean Zero-Dependency Core:** Both the Python toolchain (`pyproject.toml`, `dependencies = []`) and the standalone Rust runtime (`native/mirapgl-rs/Cargo.toml`, zero crates) build and pass CI cleanly across Linux, macOS, and Windows.
3. **Disciplined Governance:** The 15-check `dry_check.py` audit, append-only `spec/id_ledger.jsonl`, and automated multi-platform release workflow provide strong engineering hygiene for a v1.0 project.
4. **Multi-Target Execution:** Having a reference interpreter, a bytecode VM, and a Rust backend makes semantics easier to test and verify across engines.

### Honest Limitations & Risks Today
1. **Small Third-Party Ecosystem:** Unlike Python (PyPI) or Rust (crates.io), MiraPGL currently ships only 5 built-in packages (`web`, `tensor`, `crypto`, `dtn-bpv7`, `astro`) and does not yet host a public package registry.
2. **Interpreter/VM Overhead:** When running via `python mirapgl.py`, MiraPGL's interpreter and bytecode VM sit on top of Python and will be slower than CPython native loops or compiled Rust. Performance-sensitive workloads should use the native Rust binary or `mirapgl build --target rust`.
3. **Early Tooling & Community Adoption:** While the VS Code extension and LSP work out of the box, debugger ergonomics, formatter edge cases, and multi-file module resolution need real-world stress testing by external contributors.
4. **Single-Maintainer Risk:** The repository is currently maintained by a single author, so onboarding external contributors and publishing clear issue templates and RFCs will matter for long-term adoption.

### When to Choose Which
- **Choose MiraPGL** when you want a compact, readable language with built-in execution budgets, unit safety, and sandbox-to-live gating for AI agents, chatbot policies, robotics controllers, or edge automation.
- **Choose Python** when you need deep ML/LLM libraries (PyTorch, Transformers, FastAPI, pandas) and broad team familiarity.
- **Choose Rust** when you need maximum low-level performance, fine-grained memory control, and production systems libraries.
## 4. Qwen4-Max High Audit (v1.0.2 Snapshot)

An automated verification and stress-test audit was executed with Qwen4-Max High against commit `ae49fb8` (`v1.0.2`) on `linux-x86_64` (CPython `3.13.13`, `rustc 1.85.0`, official `mirapgl-v1.0.2-linux-x86_64` binary). Commissioned by the maintainer; not a third-party security review.

- **Full Audit Report & Findings Tracker (`F1`–`F9`):** [`benchmarks/qwen_audit/QWEN4_MAX_AUDIT_v1.0.2.md`](../benchmarks/qwen_audit/QWEN4_MAX_AUDIT_v1.0.2.md)
- **Portable 3-Workload Benchmark Runner:** [`benchmarks/qwen_audit/benchmark_runner.py`](../benchmarks/qwen_audit/benchmark_runner.py)
- **Recorded `v1.0.2` Timings:** [`benchmarks/qwen_audit/benchmark_results_v1.0.2.txt`](../benchmarks/qwen_audit/benchmark_results_v1.0.2.txt)

| Workload | Rust (`rustc -O`) | MiraPGL Native (`v1.0.2`) | Python 3.13 (subproc / in-proc) | MiraPGL VM (subproc / in-proc) | MiraPGL Interp (subproc / in-proc) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `sum_loop(20000)` | 1.15 ms | 7.25 ms | 11.46 / 1.41 ms | 228.34 / 127.15 ms | 281.56 / 182.28 ms |
| `fib(25)` | 1.30 ms | 302.24 ms | 23.11 / 13.18 ms | 2081.06 / 1983.37 ms | 3240.93 / 3121.27 ms |
| `unit_safety(2000)` | 0.85 ms | 4.59 ms | 11.74 / 0.85 ms | 149.70 / 52.66 ms | 166.38 / 63.93 ms |
## 5. DeepSeek V4.1 Flash Free (High) Audit (Windows 11 / Python 3.14.4)

An automated verification and benchmark audit was executed with DeepSeek V4.1 Flash Free (`high` variant) on 2027-01-01 on Windows 11 (Intel Core i5-8265U, CPython `3.14.4`, `rustc`/`cargo` absent, local checkout `aa4ab49`). Commissioned by the maintainer; not a third-party certification or security review.

- **Full Audit Report & Findings (`D1`–`D6`):** [`benchmarks/deepseek_audit/DEEPSEEK_V4_1_FLASH_AUDIT_2027-01.md`](../benchmarks/deepseek_audit/DEEPSEEK_V4_1_FLASH_AUDIT_2027-01.md)
- **Portable Benchmark Harness:** [`benchmarks/deepseek_audit/audit_compare.py`](../benchmarks/deepseek_audit/audit_compare.py)
- **Recorded 5-Run Median JSON Results:** [`benchmarks/deepseek_audit/benchmark_results_2027-01.json`](../benchmarks/deepseek_audit/benchmark_results_2027-01.json)

| Workload | Python 3 CLI / in-proc | MiraPGL Interp CLI / in-proc | MiraPGL VM CLI / in-proc | Rust / Native |
| :--- | ---: | ---: | ---: | ---: |
| `sum_loop(20_000)` | 37.1 / 2.71 ms | 429.6 / 171.32 ms | 429.1 / 191.13 ms | N/A |
| `sum_loop(200_000)` | 73.0 / 36.33 ms | 2181.5 / 1843.93 ms | 2377.4 / 2173.69 ms | N/A |
| `fib(22)` | 39.8 / 3.31 ms | 959.0 / 735.75 ms | 880.5 / 659.06 ms | N/A |
| Empty baseline | 34.3 / ~0.00 ms | 251.1 / 0.43 ms | 262.8 / 0.51 ms | N/A |
