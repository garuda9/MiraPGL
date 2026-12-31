# MyraPGL — Functional & UI Specification Ledger (`docs/instructions.md`)

> **Ledger Rules (append-only, immutable):**
> - One file, forever. Never forked, renamed, or replaced. All updates append new rows.
> - No row is ever edited, reordered, or removed. Deletions are appended as `Deleted`.
> - Entry text is plain prose and never struck through. Strikethrough applies only to superseded parent ID segments inside `Re-used` references.
> - IDs are unique and never reused. Modifications take the next sequential slot in the same branch/parent prefix at the same depth.
> - Variants (`V1`, `V2`, ...) are assigned once per completed response; migrations (`Y` branch) are triggered only on explicit user instruction and never bump version digits.
> - `Z` entries are evergreen and never modified or retired by migrations.
> - Cross-linking (I19): every Frontend row names the Application Layer ID(s) triggered by each control; every Application Layer row that reads or writes data cites at least one Backend ID.
> - Every row is verified against the actual current build in `c:\Users\Girish\MiraPGL` before appending.

**Version:** `7.1.0.0.0.0.0.0.0`

<details>
<summary><strong>Table of Contents (Branches)</strong></summary>

- **Backend (Storage & Persistence)**
  - `B` — Specification & Permanent ID Ledger Storage (`spec/`)
  - `C` — Dual-Environment Pipeline Storage (`.myrapgl_env/`)
  - `D` — Project Manifest & Package Lock Storage (`myrapgl.toml`, `myrapgl.lock.json`)
  - `E` — Source Files & Emitted Build Artifacts (`.myrapgl`, `native/myrapgl-rs/`)
- **Application Layer (Logic, Workflows & Tooling)**
  - `F` — Language Front-End & Static Verification (`lexer`, `parser`, `safety`, `fmt`, `diagnostics`)
  - `G` — Execution Engines & Runtime Guarantees (`runtime`, `stdlib`, `ffi`, `interpreter`, `vm`, `rust_codegen`)
  - `H` — Package Manager, Test Runner, Debugger & LSP (`pkg`, `scaffold`, `test_runner`, `debugger`, `lsp`)
  - `J` — Dual-Environment Pipeline, Versioning & ID Governance (`environment`, `spec_loader`, `versions`, `id_mint`, `build_registry`, `dry_check`)
- **Frontend (User Interfaces & Controls)**
  - `A` — Command-Line Interface (`myrapgl/cli.py`, `myrapgl.py`, `myrapgl.cmd`)
  - `K` — Hardened Web Studio IDE (`server/myrapgl_server.py`)
  - `L` — VS Code Extension (`editors/vscode/package.json`, `editors/vscode/extension.js`)
- **Inline Process Flowchart**
  - [J01 Sandbox → Transport Gate → Live Flow](#workflow-j01-sandbox--transport-gate--live)

</details>

---

## Ledger Log

| ID | Timestamp (UTC) | Variant | Entry | Disposition | Reason |
|---|---|---|---|---|---|
| B00 | 31122026-153814 | V1 | Branch B changelog (Backend — Specification & Permanent ID Ledger Storage under `spec/`): initial creation of rows B01–B05 verified against `c:\Users\Girish\MiraPGL\spec\`. | New | — |
| B01 | 31122026-153814 | V1 | Backend: `spec/id_ledger.jsonl` (783,520 bytes; 2,643 JSONL lines). Append-only permanent 256-bit ID ledger storing `{id, key, category, name, bits, minted_at}` with `PYR-ID-<sha256>` identifiers. Integrity rule: append-only, never mutated or truncated in place. | New | — |
| B02 | 31122026-153814 | V1 | Backend: `spec/registry.json` (154,105 bytes). Generated JSON registry mapping MyraPGL symbols, components, and internal Python definitions (`py_defs`) to IDs. Read by audit tools and rebuilt by `build_registry.py`. | New | — |
| B03 | 31122026-153814 | V1 | Backend: `spec/ai_spec.json` (36,113 bytes). Machine-readable authoritative AI coding specification served by `ai-spec` CLI and `/api/ai-spec` endpoint. | New | — |
| B04 | 31122026-153814 | V1 | Backend: `spec/units.json` (4,267 bytes). Single-source-of-truth JSON definitions for 5D `(L, T, M, K, I)` dimensional physics and electrical units, prefixes, and aliases. | New | — |
| B05 | 31122026-153814 | V1 | Backend: `spec/versions.json` (387 bytes). Single-source-of-truth JSON registry of per-mode semantic versions (`myrapgl-lang`, `native-bin`, etc.) loaded by `myrapgl/versions.py`. | New | — |
| C00 | 31122026-153814 | V1 | Branch C changelog (Backend — Dual-Environment Pipeline Storage under `.myrapgl_env/`): initial creation of rows C01–C04 verified against `myrapgl/environment.py`. | New | — |
| C01 | 31122026-153814 | V1 | Backend: `.myrapgl_env/sandbox/inbox/` and `.myrapgl_env/sandbox/rejected/`. File-system directories holding incoming candidate `.myrapgl` submissions and rejected sandbox bundles. | New | — |
| C02 | 31122026-153814 | V1 | Backend: `.myrapgl_env/transport/queue/<bundle_id>.json` and `.myrapgl_env/transport/archive/<bundle_id>.json`. JSON `TransportBundle` records containing `bundle_id`, `version`, `author`, `notes`, `sha256`, `status` (`PENDING`/`PROMOTED`/`REJECTED`), `created_at`, `promoted_at`, `source_name`, `source_code`, `sandbox_report`, and `permanent_id`. | New | — |
| C03 | 31122026-153814 | V1 | Backend: `.myrapgl_env/live/current.myrapgl`, `.myrapgl_env/live/meta.json`, `.myrapgl_env/live/history/v<N>.myrapgl`, and `.myrapgl_env/live/history/v<N>.meta.json`. Updated via atomic temp-file write + `flush()` + `os.replace` (`_atomic_write_text` / `_atomic_write_json`) with temp cleanup on error. | New | — |
| C04 | 31122026-153814 | V1 | Backend: `.myrapgl_env/audit.jsonl` (append-only JSONL audit log of sandbox, submit, promote, and rollback events). When `EnvironmentManager` is constructed with a custom `root_dir` outside default `.myrapgl_env`, it uses `<root_dir>/id_ledger.jsonl` for scoped 256-bit ID minting instead of mutating `spec/id_ledger.jsonl`. | New | — |
| D00 | 31122026-153814 | V1 | Branch D changelog (Backend — Project Manifest & Package Lock Storage): initial creation of rows D01–D02 verified against `myrapgl/pkg.py`. | New | — |
| D01 | 31122026-153814 | V1 | Backend: `<project_dir>/myrapgl.toml`. TOML manifest created by `init_project` with `[package]` (`name`, `version = "0.1.0"`, `edition = "2026"`) and `[dependencies]`. | New | — |
| D02 | 31122026-153814 | V1 | Backend: `<project_dir>/myrapgl.lock.json`. SHA-256 package lockfile initialized as `{"lockfile_version": 1, "packages": {}}`. Write failures raise `MyraIOError` (`PYR-ERR-0018`, category `IO`). | New | — |
| E00 | 31122026-153814 | V1 | Branch E changelog (Backend — Source Files & Emitted Build Artifacts): initial creation of rows E01–E02 verified against repository layout. | New | — |
| E01 | 31122026-153814 | V1 | Backend: UTF-8 `.myrapgl` source files across user workspaces, `examples/`, and `selfhost/`. Non-existent paths, directories, or non-UTF-8 files raise structured `PYR-ERR-0018` (`IO`) diagnostics in CLI `_read_source`. | New | — |
| E02 | 31122026-153814 | V1 | Backend: Emitted Rust 2021 crate files produced by `RustCodegen` and standalone pure-Rust runtime at `native/myrapgl-rs/` (`Cargo.toml`, `build.rs`, `build_ubuntu.sh`, `src/main.rs`). | New | — |
| F00 | 31122026-153814 | V1 | Branch F changelog (Application Layer — Language Front-End & Static Verification): initial creation of rows F01–F04 verified against `myrapgl/`. | New | — |
| F01 | 31122026-153814 | V1 | Application Layer: Lexer and token table (`myrapgl/lexer.py`, `myrapgl/tokens.py`). Tokenizes MyraPGL keywords, operators, literals, units, `f"..."` strings, and indentation blocks; emits structured `LexerError` on invalid input. Reads E01. | New | — |
| F02 | 31122026-153814 | V1 | Application Layer: Recursive-descent parser and AST definitions (`myrapgl/parser.py`, `myrapgl/ast_nodes.py`). Parses statements, expressions, `struct`, `match`, `try/catch/finally`, `budget`, `mission`, `send/receive`, `require/ensure`, `test`, `use`, `import`; emits structured `ParseError` on syntax errors. | New | — |
| F03 | 31122026-153814 | V1 | Application Layer: Static safety checker and linter (`myrapgl/safety.py`). Performs 5D dimensional unit validation, ownership/const checks, loop nesting (`--no-nested-loops` / `PYR-ERR-0006`), parallel-loop gating, sandbox file-I/O/FFI flagging, RAM pre-flight estimation, and lint checks (unused vars, float `==`, unreachable code). Reads B04, E01. | New | — |
| F04 | 31122026-153814 | V1 | Application Layer: Formatter, autofixer, and structured diagnostics (`myrapgl/fmt.py`, `myrapgl/diagnostics.py`). Formats `.myrapgl` source deterministically (`fmt --check`), auto-fixes common dialect/syntax slips (`fix`), and renders `rustc`-style line/col/caret/hint diagnostics in text or JSON. Reads/writes E01. | New | — |
| G00 | 31122026-153814 | V1 | Branch G changelog (Application Layer — Execution Engines & Runtime Guarantees): initial creation of rows G01–G05 verified against `myrapgl/` and `myrapgl/backends/`. | New | — |
| G01 | 31122026-153814 | V1 | Application Layer: Core runtime pillars (`myrapgl/runtime.py`): 5D physics/electrical units (`UNIT_DEFS`, `UNIT_ALIASES`, `canonical_unit`, `format_dim`), TMR triple-replica majority voting with auto-heal and `RadiationError`, interval uncertainty propagation (`+-`, `.min`, `.max`, `.within`), DTN priority/TTL queues, formal contracts (`require`/`ensure`), and non-catchable `BudgetContext` / `BudgetError`. Reads B04. | New | — |
| G02 | 31122026-153814 | V1 | Application Layer: Standard library (`myrapgl/stdlib.py`) and FFI bridge (`myrapgl/ffi.py`), providing `BUILTIN_SIGNATURES`, value formatting (`format_myra_value`), and sandbox-controlled external calls. | New | — |
| G03 | 31122026-153814 | V1 | Application Layer: Reference tree-walk interpreter (`myrapgl/interpreter.py`). Executes validated ASTs with full MyraPGL semantics, `budget_stack` enforcement, DTN simulation clock, and mission telemetry log. Reads B04, E01. | New | — |
| G04 | 31122026-153814 | V1 | Application Layer: Bytecode stack VM (`myrapgl/vm.py`, `MyraPGLVM`). Compiles and executes MyraPGL constructs (`struct`, `match`, `try/catch/finally`, closures, `budget`, `mission`, `send/receive`, `f"..."`, slicing) with runtime `const` immutability; raises `VMUnsupported` if an unsupported node is encountered. Reads B04, E01. | New | — |
| G05 | 31122026-153814 | V1 | Application Layer: Zero-GC Rust codegen backend (`myrapgl/backends/rust_codegen.py`, `RustCodegen`) with offline structural/semantic validation (`validate_emitted_rust`). Reads B04, E01; writes E02. | New | — |
| H00 | 31122026-153814 | V1 | Branch H changelog (Application Layer — Package Manager, Testing, Debugger & LSP): initial creation of rows H01–H04 verified against `myrapgl/`. | New | — |
| H01 | 31122026-153814 | V1 | Application Layer: Package manager and app scaffolder (`myrapgl/pkg.py`, `myrapgl/scaffold.py`). Curated built-in commercial registry (`BUILTIN_REGISTRY`): `astro`, `dtn-bpv7`, `tensor`, `web`, `crypto`. Reads B05; reads/writes D01, D02. | New | — |
| H02 | 31122026-153814 | V1 | Application Layer: Embedded test runner (`myrapgl/test_runner.py`, `run_tests`). Discovers and executes `test "..."` blocks inside `.myrapgl` files and returns pass/fail summaries. Reads E01. | New | — |
| H03 | 31122026-153814 | V1 | Application Layer: Step and breakpoint debugger (`myrapgl/debugger.py`, `DebugSession`). Produces step-by-step execution traces and stops at line breakpoints across `interpreter` and `vm` engines. Reads E01. | New | — |
| H04 | 31122026-153814 | V1 | Application Layer: Zero-dependency JSON-RPC 2.0 Language Server (`myrapgl/lsp.py`). Content-Length framed stdio supporting `initialize`, `initialized`, `textDocument/didOpen`, `didChange`, `didSave`, `didClose`, `publishDiagnostics`, `hover`, `completion`, `formatting`, `shutdown`, and `exit`. Reads B04, B05. | New | — |
| J00 | 31122026-153814 | V1 | Branch J changelog (Application Layer — Dual-Environment Pipeline, Versioning & ID Governance): initial creation of rows J01, J01J01, J02, J03 verified against `myrapgl/`. | New | — |
| J01 | 31122026-153814 | V1 | Application Layer: `SandboxRunner` and `EnvironmentManager` (`myrapgl/environment.py`). Runs untrusted/AI code under hard step/energy `BudgetContext` in sandbox mode, gates promotion via SHA-256 `TransportBundle`, promotes atomically to Live with history snapshots, and supports instant rollback (see inline Mermaid flowchart below). Reads/writes C01, C02, C03, C04, B01. | New | — |
| J01J01 | 31122026-153814 | V1 | Application Layer: Sub-rule of J01 — Sandbox outcomes catch `(MyraPGLError, LexerError, ParseError, BudgetError)` and return `SandboxReport(passed=False, error_type, error_message, elapsed_ms, dropped_bundles)` without uncaught tracebacks. Custom `root_dir` isolates ID minting to `<root_dir>/id_ledger.jsonl` (C04) so production `spec/id_ledger.jsonl` (B01) is untouched. | New | — |
| J02 | 31122026-153814 | V1 | Application Layer: Spec loader and version registry (`myrapgl/spec_loader.py`, `myrapgl/versions.py`). Loads JSON specs and formats per-mode versions (`MODE_VERSIONS`, `format_versions`). Reads B03, B04, B05. | New | — |
| J03 | 31122026-153814 | V1 | Application Layer: Permanent 256-bit ID minter (`myrapgl/id_mint.py`), registry builder (`myrapgl/build_registry.py`), and 15-check DRY/ID audit (`myrapgl/dry_check.py`). Enforces unique IDs and 100% keyword/operator/builtin/unit/error/cli/api/ui/ledger coverage. Reads/writes B01, B02; reads B03, B04, B05, E01. | New | — |
| A00 | 31122026-153814 | V1 | Branch A changelog (Frontend — Command-Line Interface): initial creation of rows A01, A01A01, A02, A03 verified against `myrapgl/cli.py`. | New | — |
| A01 | 31122026-153814 | V1 | Frontend: Core Execution & Verification CLI (`myrapgl/cli.py`, invoked via `myrapgl.py` or `myrapgl.cmd`). Commands: `run <file> [--json] [--sandbox]` triggers F01–F03, G03; `repl` (default with no args) triggers F01–F02, G03; `--demo` runs built-in Mars rover demo via G03; `check <file> [--allow-parallel-processing] [--no-nested-loops\|--flight-mode] [--skip-ram-check] [--sandbox] [--json]` triggers F03; `lint <file> [--json]` triggers F03; `fmt <file>... [--check]` triggers F04; `fix <file> [--write] [--json]` triggers F04; `test [path] [--json]` triggers H02; `debug <file> [--trace] [--break LINE] [--engine interpreter\|vm] [--json]` triggers H03. Valid flows exit `0`; errors return structured text on stderr or JSON (`{passed: false, diagnostics, error}`) with exit `1`. | New | — |
| A01A01 | 31122026-153814 | V1 | Frontend: Interactive REPL block-opener state (child of A01). Recognizes multi-line block openers (`if`, `elif`, `elseif`, `else`, `while`, `for`, `fn`, `match`, `try`, `catch`, `finally`, `budget`, `mission`, `struct`, `test`), executes buffered blocks on blank line, exits on `exit` or `Ctrl+C`. Triggers F01, F02, G03. | New | — |
| A02 | 31122026-153814 | V1 | Frontend: Compilation, IDE, AI Tooling & Health CLI (`myrapgl/cli.py`). Commands: `vm <file> [--json]` triggers G04; `build <file> [--target rust] [--out DIR]` triggers G05; `compile <file> [-o OUTPUT]` triggers G05 + host `rustc` if present; `lsp` triggers H04; `ai-spec [--json\|--markdown]` triggers J02; `doctor` checks local executables (`python3`, `python`, `myrapgl`, `node`, `rustc`, `cargo`, `g++`, `pm2`) and available RAM via F03; `dry-check` triggers J03; `version\|--version` triggers J02; `help\|--help\|-h` displays `HELP_TEXT`. | New | — |
| A03 | 31122026-153814 | V1 | Frontend: Packages, Scaffolding & Pipeline CLI (`myrapgl/cli.py`). Commands: `new <app_name> [--web]` triggers H01; `pkg <init\|add\|list\|catalog> [name]` triggers H01; `sandbox <file> [--steps N] [--json]` triggers J01; `transport <submit\|list\|promote> ...` triggers J01; `live <status\|run\|rollback>` triggers J01; `bot-watch [--interval S] [--no-auto-promote] [--author NAME]` triggers J01; `server [--host H] [--port P]` starts K01/K02 Web Studio HTTP server. | New | — |
| K00 | 31122026-153814 | V1 | Branch K changelog (Frontend — Hardened Web Studio IDE): initial creation of rows K01–K02 verified against `server/myrapgl_server.py`. | New | — |
| K01 | 31122026-153814 | V1 | Frontend: Web Studio HTTP GET routes (`server/myrapgl_server.py`). `/` and `/index.html` serve the built-in HTML5 Canvas Visual Simulator & IDE UI; `/api/version` triggers J02; `/api/ram` triggers F03 RAM probe; `/api/ai-spec` triggers J02; `/download/myrapgl` serves package download; `/api/live/status` and `/api/transport/list` trigger J01. | New | — |
| K02 | 31122026-153814 | V1 | Frontend: Web Studio HTTP POST routes (`server/myrapgl_server.py`). Enforces `Content-Length`, 2 MB body cap (`MAX_BODY_BYTES = 2_097_152`, HTTP 413), valid UTF-8/JSON object (HTTP 400), and integer `steps` in `[1, 1_000_000]` (HTTP 400). `/api/fmt` triggers F04; `/api/aot` triggers G05; `/api/native` triggers F03 + native binary run if available; `/api/check` triggers F03; `/api/lint` triggers F03; `/api/test` triggers H02; `/api/trace` triggers H03 (capped at `MAX_TRACE_EVENTS = 2_000`); `/api/simulate` triggers G03 + `SIM_FRAME ` extraction; `/api/vm` triggers G04; `/api/transport/submit`, `/api/transport/promote`, and `/api/live/run` trigger J01. All errors return structured diagnostic JSON (no raw Python tracebacks). | New | — |
| L00 | 31122026-153814 | V1 | Branch L changelog (Frontend — VS Code Extension): initial creation of row L01 verified against `editors/vscode/package.json`. | New | — |
| L01 | 31122026-153814 | V1 | Frontend: Zero-dependency VS Code extension (`editors/vscode/package.json` v1.0.0, `extension.js`). Activates `onLanguage:myrapgl` for `.myrapgl` files with TextMate grammar and snippets. Commands: `myrapgl.check` triggers A01 (`check`) → F03; `myrapgl.run` triggers A01 (`run`) → G03; `myrapgl.vm` triggers A02 (`vm`) → G04; `myrapgl.fmt` triggers A01 (`fmt`) → F04; `myrapgl.lint` triggers A01 (`lint`) → F03; `myrapgl.test` triggers A01 (`test`) → H02; `myrapgl.aiSpec` triggers A02 (`ai-spec`) → J02. Settings: `myrapgl.pythonPath` (default `"python"`), `myrapgl.cliPath` (default `""`). Live LSP diagnostics/hover/completion/formatting connect to H04. | New | — |
| A04 | 31122026-154704 | V2 | Frontend: Packages, Scaffolding & Pipeline CLI (`myrapgl/cli.py`). Commands: `new <app_name> [--web]` triggers H01; `pkg <init\|add\|list\|catalog> [name]` triggers H01; `sandbox <file> [--steps N] [--json]` triggers J01; `transport <submit\|list\|promote> ...` triggers J01; `live <status\|run\|rollback>` triggers J01; `bot-watch [--interval S] [--no-auto-promote] [--author NAME]` triggers J01; `server [--host H] [--port P]` starts the Web Studio HTTP server serving routes defined in K01/K02 (now present earlier in the log). | Modified → A03 | A03 had forward references to K01 and K02 before those rows existed in the log, violating I19 ordering. |
| K03 | 31122026-154704 | V2 | Frontend: Web Studio HTTP GET routes and all 27 registered UI controls (`server/myrapgl_server.py`, `data-id="PYR-UI-0001"`..`PYR-UI-0027`). GET routes: `/` and `/index.html` serve the IDE & HTML5 Canvas Visual Simulator; `/api/version` triggers J02; `/api/ram` triggers F03 RAM probe; `/api/ai-spec` triggers J02; `/download/myrapgl` serves package download; `/api/live/status` and `/api/transport/list` trigger J01. UI controls: `PYR-UI-0001` (`btn: Load Dog Playing`), `PYR-UI-0002` (`btn: Load Mars Landing`), and `PYR-UI-0003` (`btn: Load Calculator`) populate editor `PYR-UI-0018` (`textarea: code editor`) from `examples/*.myrapgl` (via J02/E01); `PYR-UI-0004` (`btn: Format Code`) triggers `/api/fmt` → F04; `PYR-UI-0005` (`btn: Clear`) clears editor/output views; `PYR-UI-0006` (`chk: Strict flight-mode (block nested loops)`), `PYR-UI-0007` (`chk: Allow parallel processing`), and `PYR-UI-0008` (`chk: Check RAM before running`) set safety flags passed to `/api/check`, `/api/simulate`, `/api/vm`, `/api/aot`, and `/api/native` → F03; `PYR-UI-0009` (`btn: Run AOT Compiled`) triggers `/api/aot` → G05; `PYR-UI-0010` (`btn: Run Native Interp`) triggers `/api/native` → F03/G03; `PYR-UI-0011` (`btn: Run Sandbox`) triggers `/api/simulate` → G03; `PYR-UI-0012` (`btn: Check Safety (myrapgl_check)`) triggers `/api/check` → F03; `PYR-UI-0013` (`btn: Run Bytecode VM`) triggers `/api/vm` → G04; `PYR-UI-0014` (`btn: Submit to Transport`) triggers `/api/transport/submit` → J01; `PYR-UI-0015` (`btn: Versions`) triggers `/api/version` → J02; `PYR-UI-0016` (`btn: View Error Log`) displays `PYR-UI-0022` (`pre: safety/ram/error log`); `PYR-UI-0017` (`span: ramBadge`) shows `/api/ram` → F03; `PYR-UI-0019` (`span: gateBadge`) shows `/api/transport/list` and `/api/live/status` → J01; `PYR-UI-0020` (`canvas: simCanvas`) renders `SIM_FRAME ` frames from G03; `PYR-UI-0021` (`pre: program output`) displays stdout from G03/G04/G05; `PYR-UI-0023` (`btn: Lint`) triggers `/api/lint` → F03; `PYR-UI-0024` (`btn: Run Tests`) triggers `/api/test` → H02; `PYR-UI-0025` (`btn: Trace`) triggers `/api/trace` → H03; `PYR-UI-0026` (`btn: AI Spec`) triggers `/api/ai-spec` → J02; `PYR-UI-0027` (`lnk: Download Linux binary`) triggers `/download/myrapgl` → J02. | Modified → K01 | K01 omitted enumeration of the 27 interactive `PYR-UI-0001`..`PYR-UI-0027` controls and their triggered Application Layer IDs required by §10 and I19. |
| B06 | 31122026-155608 | V3 | Backend: `spec/ai_spec.json` updated to specify `file_extension: ".mj"` and `import "path.mj"`. | Modified → B03 | User mandated `.mj` as the sole source file extension (breaking change removing `.myrapgl`). |
| C05 | 31122026-155608 | V3 | Backend: `.myrapgl_env/live/current.mj` (renamed on disk from `current.myrapgl`), `.myrapgl_env/live/meta.json`, `.myrapgl_env/live/history/v<N>.mj`, and `.myrapgl_env/live/history/v<N>.meta.json`. Updated via atomic temp-file write + `flush()` + `os.replace`. | Modified → C03 | User mandated `.mj` as the sole source file extension (breaking change removing `.myrapgl`). |
| E03 | 31122026-155608 | V3 | Backend: UTF-8 `.mj` source files ONLY across user workspaces, `examples/` (10 files including `solar_microgrid.mj`), and `selfhost/` (4 files). All 14 prior `.myrapgl` files were renamed to `.mj`. | Modified → E01 | User mandated `.mj` as the sole source file extension (breaking change removing `.myrapgl`). |
| F05 | 31122026-155608 | V3 | Application Layer: Formatter, autofixer, and structured diagnostics (`myrapgl/fmt.py`, `myrapgl/diagnostics.py`) operating on `.mj` files (`fmt --check`, `fix`). Reads/writes E03. | Modified → F04 | User mandated `.mj` as the sole source file extension (breaking change removing `.myrapgl`). |
| H05 | 31122026-155608 | V3 | Application Layer: Package manager and app scaffolder (`myrapgl/pkg.py`, `myrapgl/scaffold.py`). Scaffolder emits `app/models/item.mj`, `app/controllers/home.mj`, and `tests/test_app.mj`. Reads B05; reads/writes D01, D02, E03. | Modified → H01 | User mandated `.mj` as the sole source file extension (breaking change removing `.myrapgl`). |
| H06 | 31122026-155608 | V3 | Application Layer: Embedded test runner (`myrapgl/test_runner.py`, `run_tests`). Discovers `*.mj` and `*_test.mj` files exclusively and runs `test "..."` blocks. Reads E03. | Modified → H02 | User mandated `.mj` as the sole source file extension (breaking change removing `.myrapgl`). |
| H07 | 31122026-155608 | V3 | Application Layer: Zero-dependency JSON-RPC 2.0 Language Server (`myrapgl/lsp.py`). Updated hover/docs to reference `.mj` module imports (`import "mod.mj" as m`). Reads B04, B05. | Modified → H04 | User mandated `.mj` as the sole source file extension (breaking change removing `.myrapgl`). |
| J04 | 31122026-155608 | V3 | Application Layer: `SandboxRunner` and `EnvironmentManager` (`myrapgl/environment.py`) using `.mj` exclusively (`candidate.mj`, `current.mj`, `v<N>.mj`, inbox `*.mj`). Reads/writes C01, C02, C05, C04, B01. | Modified → J01 | User mandated `.mj` as the sole source file extension (breaking change removing `.myrapgl`). |
| J04r | 31122026-155608 | V3 | Re-use home for live direct child of J01: J04rJ̶0̶1̶J01. Entry text remains active under J04r with unchanged suffix. | Re-used → J01 | Carries live child J01J01 forward when J01 was superseded by J04 under V3 (I6). |
| A05 | 31122026-155608 | V3 | Frontend: Core Execution & Verification CLI (`myrapgl/cli.py`). Commands accept `<file.mj>` only (`run`, `repl`, `--demo` running `examples/mars_rover.mj`, `check`, `lint`, `fmt`, `fix`, `test`, `debug`), triggering F01–F03, F05, G03, H06, H03. | Modified → A01 | User mandated `.mj` as the sole source file extension (breaking change removing `.myrapgl`). |
| A05r | 31122026-155608 | V3 | Re-use home for live direct child of A01: A05rA̶0̶1̶A01. Entry text remains active under A05r with unchanged suffix. | Re-used → A01 | Carries live child A01A01 forward when A01 was superseded by A05 under V3 (I6). |
| A06 | 31122026-155608 | V3 | Frontend: Compilation, IDE, AI Tooling & Health CLI (`myrapgl/cli.py`). Commands `vm`, `build`, `compile` accept `<file.mj>` only; `lsp` triggers H07; `ai-spec` triggers J02; `doctor` triggers F03; `dry-check` triggers J03; `version` triggers J02. | Modified → A02 | User mandated `.mj` as the sole source file extension (breaking change removing `.myrapgl`). |
| A07 | 31122026-155608 | V3 | Frontend: Packages, Scaffolding & Pipeline CLI (`myrapgl/cli.py`). Commands `new` and `pkg` trigger H05; `sandbox`, `transport`, `live`, `bot-watch` accept `<file.mj>` only and trigger J04; `server` serves routes K04/K02. | Modified → A04 | User mandated `.mj` as the sole source file extension (breaking change removing `.myrapgl`). |
| K04 | 31122026-155608 | V3 | Frontend: Web Studio HTTP GET routes and all 27 registered UI controls (`server/myrapgl_server.py`, `PYR-UI-0001`..`PYR-UI-0027`) updated to `.mj` (`dog_playing.mj`, `calculator.mj`, `mars_descent_visual.mj`, `api_candidate.mj`, temp suffix `.mj`). Controls map to F03, F05, G03, G04, G05, H06, H03, J02, J04, and E03 as defined in K03. | Modified → K03 | User mandated `.mj` as the sole source file extension (breaking change removing `.myrapgl`). |
| L02 | 31122026-155608 | V3 | Frontend: Zero-dependency VS Code extension (`editors/vscode/package.json`, `extension.js`). Registers file extension `".mj"` ONLY (removed `".myrapgl"`; TextMate `scopeName: "source.myrapgl"` preserved). Commands trigger A05 (`check`, `run`, `fmt`, `lint`, `test`), A06 (`vm`, `ai-spec`), and LSP H07. | Modified → L01 | User mandated `.mj` as the sole source file extension (breaking change removing `.myrapgl`). |
| E04 | 31122026-164553 | V4 | Backend: UTF-8 `.mj` source files ONLY across `examples/` (10 files) and `selfhost/` (4 files), plus media assets renamed to `examples/ai_village_mirapgl.mp4` and `examples/ai_village_mirapgl_video_only.mp4`. GitHub remote standardized to `https://github.com/garuda9/MiraPGL`. | Modified → E03 | User chose `MiraPGL` as the single brand/repo/asset spelling with `.mj` as the sole source extension. |
| L03 | 31122026-164553 | V4 | Frontend: Zero-dependency VS Code extension (`editors/vscode/package.json`, `extension.js`). Display name, description, command titles, and setting descriptions standardized to `MiraPGL` with file extension `".mj"` ONLY. Commands trigger A05 (`check`, `run`, `fmt`, `lint`, `test`), A06 (`vm`, `ai-spec`), and LSP H07. | Modified → L02 | User chose `MiraPGL` as the single brand spelling across docs, repo, and extension metadata. |
| B07 | 31122026-195700 | V5 | Backend: spec/versions.json registers mirapgl-lang and vscode-ext 1.1.0, with independent component versions retained. | Modified → B05 | The developer tools and language distribution now ship together at 1.1.0. |
| E05 | 31122026-195701 | V5 | Backend: UTF-8 .mj sources (E04 conventions) include 220 examples/library exercises and benchmarks/reference answers. mirapgl/knowledge stores the MIT JSONL dataset with topic, request, code and expected output and the consolidated language guide. | New | — |
| E06 | 31122026-195702 | V5 | Backend: the Windows bundle includes the wheel, VSIX and Eclipse JAR. Default installation stores runtime/Scripts and hello.mj under the per-user LocalAppData MiraPGL folder. IntelliJ uses a separate JAR. | New | — |
| H08 | 31122026-195703 | V5 | Application Layer: mirapgl.mcp ranks E05 records by token overlap for generation and retrieval. It validates named text arguments, checks, formats, runs under J04 with 10000 steps or executes H06 tests in a temporary directory. File imports are disabled. A six-second process timeout or CLI error returns isError. Diagnostic hints match error categories. scripts/evaluate.py checks completions against three input cases per task. | New | — |
| H09 | 31122026-195704 | V5 | Application Layer: Install.ps1 locates Python 3.10+, requests WinGet Python if absent, creates the E06 private environment and smoke-tests hello.mj before registering user PATH and detected editors. Wizard handlers create a new folder and main.mj (E05). Run and check invoke G03 and F03 via A05, debug invokes H03 with selected executable line or breakpoints. | New | — |
| A08 | 31122026-195705 | V5 | Frontend: mirapgl-mcp on stdio exposes mirapgl_generate, mirapgl_examples, mirapgl_docs, mirapgl_check, mirapgl_run, mirapgl_test, mirapgl_format and mirapgl_explain_error through H08. Agent guides and the AI cookbook describe correction and rerun. | New | — |
| L04 | 31122026-195706 | V5 | Frontend: VS Code retains L03 check, run, lint, format, test, VM, AI guide and LSP commands via A05, A06 and H07. Command palette New Project, Install Runtime, editor Run and Debug and F5 invoke H09. A debug terminal accepts step, inspect and continue via H03. Untrusted workspaces disable the extension. | Modified → L03 | Adds runtime discovery, project creation and breakpoint debugging. |
| L05 | 31122026-195707 | V5 | Frontend: Install.cmd invokes H09. Eclipse File → New → Other → MiraPGL Project and IntelliJ Tools → MiraPGL → New Project invoke H09. Both menus expose run, check and debug via H09 and H03. Missing files show an editor message. Eclipse uses an IOConsole and IntelliJ a separate input and output window. | New | — |
| E07 | 31122026-200526 | V5 | Backend: E06 bundle also includes install.py, welcome.mj and the IntelliJ JAR. The AnyCPU setup executable embeds the ZIP. The Pages build copies all six preview files with SHA256SUMS.txt. | New | — |
| H10 | 31122026-200527 | V5 | Application Layer: Setup.cs finds Python 3.10+ or requests WinGet and extracts E07 in a unique temporary folder. install.py creates E06 and runs welcome.mj before updating PATH and detected editors. Smoke mode skips persistent integration. Wizard and CLI dispatch retain E05, G03, F03 and H03. | Modified → H09 | Windows PowerShell blocked the script during the executable test. The replacement uses the Python runtime directly. |
| L06 | 31122026-200528 | V5 | Frontend: Windows Setup and the Python-dependent Install.cmd invoke H10. Eclipse and IntelliJ project, check, run and debug controls retain L05 behavior via H10 and H03. VS Code saves dirty source before CLI runs. | Modified → L05 | Standalone setup handles Python discovery and includes all three editor packages. |
| E08 | 31122026-201245 | V6 | Backend: examples/library and the MIT request, code and expected output JSONL contain 230 verified programs. The wheel stores the consolidated guide and dataset in mirapgl/knowledge. The site exports eight AI resources including docs/gpt-instructions.txt. Evaluation answers remain in benchmarks/reference. | Modified → E05 | Requests for binary search, sales tax and other common tasks lacked matching recipes. The published index also needed links independent of main. |
| H11 | 31122026-201246 | V6 | Application Layer: H08 tool dispatch now ranks E08 recipes by request, topic and source matches with weights 3, 2 and 1. No match yields a tool error for generation and example retrieval. Documentation search reports a missing section. CLI execution retains J04 and H06 limits and diagnostics. | Modified → H08 | Zero-overlap generation previously returned an unrelated first program. |
| A09 | 31122026-201247 | V6 | Frontend: the eight A08 stdio tools invoke H11. The AI assistants page links downloadable author instructions, the language guide and dataset generated from E08 by scripts/site.py. The warehouse conversation starter asks for the threshold decision and tests. | Modified → A08 | Developers need reusable GPT setup materials and explicit feedback on missing examples. |

---

## Workflow Diagrams (Inline)

### Workflow: H08 assisted development and H09 editor execution

```mermaid
flowchart LR
    Query["A09 recipe request"] --> Rank["H11 score E08 recipes"]
    Rank --> Match{"Positive score?"}
    Match -->|Yes| Return["Return ranked source to the assistant"]
    Match -->|No| Error["Report missing recipe and suggest a refined query"]
```

```mermaid
flowchart TD
    Start["Choose editor or assistant"] --> Mode{"Entry point"}
    Mode -->|Editor| Setup["H09 detect runtime and create main.mj"]
    Mode -->|Assistant| Query["H08 retrieve E05 recipe"]
    Setup --> Check["A05 check source"]
    Query --> Check
    Check --> Pass{"Checks pass?"}
    Pass -->|No| Fix["Inspect diagnostic and correct source"]
    Fix --> Check
    Pass -->|Yes| Run{"Execution mode"}
    Run -->|Assistant| Budget["J04 bounded sandbox"]
    Run -->|Debug| Debug["H03 breakpoint and inspection"]
    Run -->|Run| Interpreter["G03 interpreter"]
    Budget --> Result{"Expected output?"}
    Debug --> Result
    Interpreter --> Result
    Result -->|No| Fix
    Result -->|Yes| Tests["H06 run boundary tests"]
```

### Workflow: J01 Sandbox → Transport Gate → Live

```mermaid
flowchart TD
    S[User / Bot submits .mj] --> SR["SandboxRunner.run() with BudgetContext (J04)"]
    SR --> CHK{"Errors or budget exceeded?"}
    CHK -- Yes --> REJ["Store rejected bundle (C01) & log audit.jsonl (C04)"]
    REJ --> RET_FAIL["Return SandboxReport(passed=False)"]
    CHK -- No --> Q["Mint PYR-ID (B01/C04), SHA-256 hash & queue TransportBundle (C02)"]
    Q --> PROM{"transport promote?"}
    PROM -- No --> WAIT["Status: PENDING in queue (C02)"]
    PROM -- Yes --> ARCH["Archive bundle (C02), snapshot history/vN (C05), atomic os.replace live/current.mj (C05)"]
    ARCH --> AUD["Append event to audit.jsonl (C04)"]
    AUD --> RB{"live rollback requested?"}
    RB -- Yes --> REST["Restore prior history/vN snapshot atomically (C05) & log audit (C04)"]
    RB -- No --> LIVE["Live ready (C05)"]
```
