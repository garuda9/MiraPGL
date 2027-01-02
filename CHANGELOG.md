# Changelog

All notable changes to **MiraPGL** are documented in this file.
For the authoritative, append-only functional and UI specification history, see `docs/instructions.md`.

## [1.2.2] - 2027-01-02

Security release. Upgrade if you run `.mj` code you did not write.

### Security
- **`fmt()` could read data from the host process.** A placeholder could follow Python attributes out of the sandbox and read environment variables, including through `mirapgl sandbox` and the MCP `run` and `test` tools. The interpreter and bytecode VM in all earlier versions are affected. Placeholders can now read list items, map keys and the plain data fields of MiraPGL values only. If you ran untrusted programs on an earlier version, replace any secrets that were in that process's environment.
- **Padding is limited to 10,000,000 characters** in `fmt()`, f-strings, text `%`, `pad_left` and `pad_right`. Before, one short call could build a far larger string inside a small step budget.

### Fixed
- `"%d items" % 0` gives `0 items`. It was reported as a modulo by zero.

### Changed
- GitHub Actions are pinned to exact commits, and native builds use the committed `Cargo.lock`.

## [1.2.1] - 2027-01-02

Programs, blueprint requests and storefront requests written for 1.2.0 keep their verdicts, except where a 1.2.0 result was wrong. Those corrections are listed under "Corrected results".

### Added
- **21 builtins** for maps, lists and strings (`merge`, `get`, `map_copy`, `del_key`, `index_of`, `insert`, `remove_at`, `first`, `last`, `flatten`, `chunk`, `count`, `find`, `count_sub`, `repeat`, `pad_left`, `pad_right`, `char_at`, `split_lines` and others) on the interpreter, VM and native runtime. A program that already defines a function with one of these names keeps using its own. `mirapgl compile` does not support them yet.
- **Native runtime surfaces:** `mirapgl serve` (loopback HTTP daemon), a C ABI with clients for Python, Node, Java, Go and Rust, opt-in HTTP, Redis and Postgres access (`MIRAPGL_ALLOW_NET`), and a browser build used by the website Playground. Only the Python client has been run.
- **Blueprints:** Prometheus `/metrics` and payload-free JSON audit lines. `marketplace-order-guard` and the storefront also accept an itemized cart with per-item bounds, promo caps and velocity limits.
- **Editors:** Neovim, Sublime Text, Zed and Notepad++ support files.
- `docs/BACKEND_PARITY.md` lists the known differences between engines.

### Corrected results
- `-10 degC` is now minus ten degrees Celsius. 1.2.0 negated the kelvin value.
- `uncertain(20 degC, 1 degC)` now spans 19 to 21 degC. 1.2.0 added the Celsius offset to the tolerance.
- `7 km // 2` is now `3 km`. 1.2.0 returned `0.003 km`.
- On the native runtime and in compiled programs, `//` rounds down and `%` takes the divisor's sign, as the reference interpreter always did.
- Integer overflow in compiled programs stops with an error instead of wrapping.

### Fixed
- Blueprint policies failed their SHA-256 check on a fresh Windows clone because Git rewrote line endings. `.gitattributes` now pins them to LF.
- Blueprint and storefront servers read and drop the body of a rejected request and close the connection. Before, the body could be parsed as the next request, or the client could see a reset instead of the 413 reply.
- The checker reports a fractional exponent on a quantity before the program runs.
- Native JSON parsing handles UTF-8, `\uXXXX` and control characters, and deep nesting reports an error instead of crashing.
- Download and documentation links that returned 404.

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
