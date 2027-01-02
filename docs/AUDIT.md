# MiraPGL vs Python vs Rust: Comparative Engineering Self-Audit

> **Author:** Girish Babu Boddu (`garuda9`) — MiraPGL maintainer  
> **Nature of this document:** Maintainer self-audit incorporating structure and checklists from the **Self-Audit suggested by DeepSeek** and the **Self-Audit suggested by GitHub Copilot**, backed by measured runs from Qwen4-Max High, DeepSeek V4.1 Flash Free High, and Manus 2.0 Lite. Not an independent third-party security certification.  
> **Last verified:** 2027-01-01  
> **Code License:** MIT (`LICENSE`)

## 1. Scope and Methodology

### 1.1 What this document covers
- Feature and safety-model comparison of MiraPGL against Python 3 and Rust for bounded automation, robotics, IoT, and agent controllers.
- Reproducible multi-engine benchmark harness (`benchmarks/compare_mirapgl_python_rust.py`) and cross-engine differential parity tests (`tests/test_engine_parity.py`).
- Honest disclosure of current performance trade-offs, cross-backend boundaries, and ecosystem limitations.

### 1.2 What this document does not cover
- General-purpose web/ML/GUI language suitability (where Python's ecosystem dominates).
- Compile-time memory and concurrency safety (Rust's borrow checker is strictly stronger in that domain; MiraPGL makes no such claim).
- Operating-system kernel or container isolation (MiraPGL's `sandbox` enforces language-level compute and energy budgets, not OS-level process/filesystem/network isolation).

### 1.3 Verification Sources
| Claim Category | Verification Artifact |
| :--- | :--- |
| Language & runtime behavior | `test_mirapgl.py`, `test_v03.py`, `test_environment.py`, `test_mcp.py`, `tests/` |
| Cross-engine parity | `tests/test_engine_parity.py` (Interpreter vs VM, plus Native Rust in CI) |
| Unique ID & DRY integrity | `mirapgl/dry_check.py` (2,791 unique IDs, 0 duplicates) |
| Measured benchmarks | `benchmarks/compare_mirapgl_python_rust.py` + `benchmarks/qwen_audit/`, `benchmarks/deepseek_audit/`, `benchmarks/manus_audit/` |

## 2. Feature & Safety Comparison Matrix

Legend: **Native** = first-class language primitive · **Lib** = external library/crate (opt-in) · **Manual** = custom application or infrastructure code.

| Capability | MiraPGL | Python 3 | Rust (`rustc -O`) |
| :--- | :--- | :--- | :--- |
| Dimensional units | **Native** (static + runtime `UnitError`) | Lib (`pint`, `astropy`) | Lib (`uom`, `dimensioned`) |
| Interval uncertainty (`+-`) | **Native** (`.min` / `.max`) | Lib (`uncertainties`) | Lib / Manual |
| Hard compute/energy budgets | **Native**, non-catchable (`BudgetError`) | Manual (OS/container limits) | Manual (WASM fuel / OS limits) |
| Fault-tolerant state (TMR) | **Native** (`tmr()`, `.healed`) | Manual | Manual |
| Formal contracts | **Native** (`require` / `ensure`) | `assert` (strippable with `-O`) | `assert!` / `debug_assert!` |
| Timed network queues (DTN) | **Native** (`send`, `link_delay`, `ttl`) | Lib | Lib |
| Sandbox -> transport -> live gate | **Native** (SHA-256 tamper gate + rollback) | External CI/CD | External CI/CD |
| Compile-time memory safety | Not claimed | GC-based | **Native** (borrow checker) |
| Execution backends | Interpreter · Bytecode VM · Rust AOT (`compile`/`build`) · Native Rust runtime | CPython · PyPy · C extensions | LLVM native |

## 3. Measured Benchmark Summary

Full environment metadata, raw JSON/TXT outputs, and reproduction scripts live in [`docs/BENCHMARKS_AND_AUDIT.md`](BENCHMARKS_AND_AUDIT.md):

- **Startup & short CLI workloads (Manus 2.0 Lite, `linux-aarch64`, `rustc 1.97.1`, median of 5/7 runs):**
  - Empty startup: Rust `0.78 ms`, MiraPGL Native `0.92 ms`, Python 3.12 `14.20 ms`, MiraPGL Interp `138.73 ms`, MiraPGL VM `139.92 ms`.
  - `unit_safety(2000)` subprocess: Rust `0.78 ms`, MiraPGL Native `7.74 ms`, Python 3.12 `14.17 ms`, MiraPGL VM `203.38 ms`, MiraPGL Interp `199.46 ms`.
- **Compute-heavy workloads (`fib(25)` / `knapsack_n14`):**
  - Rust (`rustc -O`) is 1–3 orders of magnitude faster (`0.80–1.15 ms`).
  - Python 3.12 (`18.66–29.78 ms`) beats MiraPGL Native (`519.58–1893.88 ms`) because the standalone native binary is a tree-walk interpreter rather than AOT-compiled machine code.
  - Python-hosted MiraPGL engines (`1333–5092 ms`) prioritize bounded execution and safety diagnostics over raw throughput.

## 4. Ecosystem & Maturity Assessment

| Dimension | MiraPGL | Python 3 | Rust |
| :--- | :--- | :--- | :--- |
| Project stage | Early-stage (`v1.x`, single maintainer) | 30+ years, foundation-backed | 10+ years, foundation-backed |
| Runtime dependencies | Zero (`pyproject.toml` & `Cargo.toml`) | Extensive PyPI ecosystem | Mature crates.io ecosystem |
| Built-in examples | 11 core `examples/*.mj` + 230 `examples/library/*.mj` | Massive | Large |
| Editor & protocol tooling | VS Code, Eclipse, IntelliJ, LSP, MCP | Mature | Mature (`rust-analyzer`) |
| Third-party registry | None (built-in catalog only) | PyPI | crates.io |

## 5. Known Boundaries & Threats to Validity

1. **Maintainer bias:** This self-audit and all linked model audits were initiated by the maintainer (`garuda9`). External users should treat them as reproducible engineering reports rather than third-party certifications.
2. **Sandbox isolation boundary:** `mirapgl sandbox` enforces language-level step/energy/recursion budgets; it is **not** an OS-level security sandbox. Pair it with OS containers or restricted processes for untrusted code.
3. **Integer width (`i64` vs arbitrary precision):** Python-hosted engines use arbitrary-precision integers; native Rust and Rust AOT use checked `i64` and raise `OverflowError` on overflow.
4. **Formatted telemetry parity:** Floating-point and `Quantity` string formatting can differ slightly between Python and native Rust; hash-chained telemetry workflows should pin a single engine per deployment.
5. **Single maintainer & cross-host variance:** Long-term maintenance rests on a single maintainer, and benchmark timings vary across CPUs, OSes, and Python/Rust versions.

## 6. Reproduce Locally

```bash
git clone https://github.com/mirapgl/MiraPGL
cd MiraPGL
python -m pip install -e .

# Core checks, tests, and cross-engine parity
python test_mirapgl.py
python test_environment.py
python test_v03.py
python test_mcp.py
python -m unittest discover -s tests -p "test_*.py"
python mirapgl/dry_check.py

# Example verification
python -m mirapgl check examples/mars_edl_flight_computer.mj
python -m mirapgl run examples/ai_agent_guard.mj

# Reproducible benchmark harness (JSON output with commit SHA & min/median/max)
python benchmarks/compare_mirapgl_python_rust.py \
    --kernels sum_loop,fib,unit_safety,knapsack_n14,startup \
    --runs 5 \
    --out benchmarks/results/local_run.json
```

## v1.2.0 Self-Audit
- **v1.2.0 Self-Audit:** [`benchmarks/self_audit_v1.2.0.md`](../benchmarks/self_audit_v1.2.0.md) (live `c2ac157` verification + S1 Rust string `+` cap closure).
- **Cross-Backend Parity (S2, V19):** [`docs/BACKEND_PARITY.md`](BACKEND_PARITY.md) (i64 vs arbitrary-precision integers with checked native overflow, Quantity `.4g` display deltas, offset-unit uncertainty alignment, unary negative literals, error taxonomy) plus the reproducible head-to-head harness [`benchmarks/head_to_head.py`](../benchmarks/head_to_head.py) (p50/p95/p99, interpreter vs VM vs native daemon vs OPA/Rego with honest availability reporting).
