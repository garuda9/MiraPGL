# Changelog

All notable changes to **MiraPGL** are documented in this file.
For the authoritative, append-only functional and UI specification history, see `docs/instructions.md`.

## [1.2.0] - 2027-01-02

### Added
- **Production Blueprints:** Added comprehensive production blueprints for `marketplace-order-guard`, `ride-dispatch-guard`, `inventory-allocation-guard`, and `device-ota-gate` under `blueprints/`. Each includes a static SHA-256 pinned policy, hardened stdlib-based HTTP service, unit tests, and performance benchmarks.
- **Shared Blueprint Runtime:** Centralized blueprint logic into `blueprints/_shared/` with `PolicyRuntime` (SHA-256 integrity, static safety, cached parsing), `http_service` (hardened error mapping, connection management), and `bench_support`.
- **Safe Checkout Storefront:** Added a runnable e-commerce storefront demo in `demos/safe-checkout-web/` with real-time policy evaluation and interactive UI.
- **Blueprint Verification:** Added `blueprints/verify_all.py` to validate all production blueprints in a single pass, integrated into CI.

### Fixed
- **HTTP Robustness:** Hardened `blueprints/_shared/http_service.py` to force connection closure on HTTP 413 (Payload Too Large), preventing potential `WinError 10053` flakes on Windows during oversized body rejection.
- **Local Privacy:** Added `opencode.json` to `.gitignore` to prevent accidental commitment of local path configurations.

### Changed
- **Version Bump:** Promoted release to v1.2.0 across all components, installers, and documentation.

## [1.1.0] - 2027-01-01

### Added
- **Developer & Editor Tooling:** Added VS Code workbench updates, Eclipse and IntelliJ editor plugins (`editors/eclipse/`, `editors/intellij/`), Windows setup/runtime installer (`install/windows/`), MCP stdio server (`mirapgl/mcp.py`, `test_mcp.py`), and 230 verified example programs in `examples/library/`.
- **Benchmarks & Audits:** Added Qwen4-Max High (`benchmarks/qwen_audit/`), DeepSeek V4.1 Flash Free High (`benchmarks/deepseek_audit/`), and Manus 2.0 Lite (`benchmarks/manus_audit/`) verification reports, plus the consolidated comparative self-audit (`docs/AUDIT.md`, structured around the Self-Audit suggested by DeepSeek and GitHub Copilot) and updated `docs/BENCHMARKS_AND_AUDIT.md`.
- **Upgraded Benchmark Harness & Parity Tests:** Expanded `benchmarks/compare_mirapgl_python_rust.py` to 4 workloads (`sum_loop`, `fib`, `unit_safety`, `knapsack_n14`) plus empty-program startup with `--kernels`, `--runs`, `--out`, commit SHA, min/max dispersion, and output oracle checks; added `tests/test_engine_parity.py` for automated Interpreter/VM/Native parity testing.

### Fixed
- **Rust Codegen (`mirapgl/backends/rust_codegen.py`):** Converted `RUST_RUNTIME_PRELUDE` to a raw string so emitted Rust escape sequences compile cleanly, replaced `x.pow(y as u32)` with checked `i64` exponentiation (`OverflowError` + exponent cap), and fixed positional arguments in `Quantity` `format!("{0:.1$} {2}", ...)`.
- **Bytecode VM (`mirapgl/vm.py`):** Ported the 10,000,000 sequence-repetition guard (`BudgetError`) and >100,000 integer exponent cap (`MathError`) to the general `*` and `**` paths for full parity with `mirapgl/interpreter.py`.
- **Native Rust Runtime (`native/mirapgl-rs/src/main.rs`):** Replaced `wrapping_pow` with `checked_pow` + exponent cap (`OverflowError`), added `str * int` / `int * str` repetition with a 10,000,000 size guard, and cleared the two dead-code warnings on `impl Quantity` and `enum Stmt` for a zero-warning release build.
- **CI, Tests & Metadata:** Expanded `.github/workflows/mirapgl-ci.yml` to run `unittest discover -s tests`, verify `str * int` on the native binary, and compile codegen output via `mirapgl compile`; updated `tests/test_commercial_r1.py` (`>= 10` examples), aligned `1.1.0` version fallbacks in `cli.py`/`lsp.py`/`pkg.py`, and reworded library-capable labels in `benchmarks/simulate_comparison.py`.

## [1.0.0] - 2026-12-31

### Added
- Complete MiraPGL `1.0.0` toolchain across all 16 components in `spec/versions.json` (`mirapgl-lang`, `interpreter`, `vm`, `safety`, `env-transport`, `rust-backend`, `pkg`, `scaffold`, `ffi`, `stdlib`, `fmt`, `vscode-ext`, `sim-server`, `native-bin`, `dry-check`, `selfhost`).
- Standardized `.mj` as the sole source file extension (`docs/instructions.md` V3).
- Standardized brand, repository (`https://github.com/garuda9/MiraPGL`), CI workflow display name (`MiraPGL CI`), VS Code extension metadata, and demo media assets (`examples/ai_village_mirapgl*.mp4`) in commit `3302233` (`docs/instructions.md` V4).
- Added `docs/ARCHITECTURE.md`, `docs/RELEASING.md`, `CHANGELOG.md`, and `.github/workflows/release.yml` for automated multi-platform GitHub Releases.

### Fixed
- Resolved Rust borrow-checker error `E0503` in `native/mirapgl-rs/src/main.rs:386` (`read_fstring`) in commit `aa50a11`, bringing `MiraPGL CI` to 100% GREEN (`3302233`, 42s).
