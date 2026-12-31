# MiraPGL Architecture & Technical Reference

This document summarizes the three-layer architecture of **MiraPGL** (`.mj`), aligned with the append-only specification ledger in `docs/instructions.md` (`v5.1.0.0.0.0.0.0.0`).

---

## System Overview

```mermaid
flowchart LR
    subgraph Frontend
        CLI["CLI (myrapgl/cli.py)"]
        WEB["Web Studio IDE (server/myrapgl_server.py)"]
        VSC["VS Code Extension (editors/vscode/)"]
    end

    subgraph Application_Layer["Application Layer (myrapgl/)"]
        FE["Front-End: lexer, parser, safety, fmt, diagnostics"]
        ENG["Engines: interpreter, vm, rust_codegen, runtime, stdlib, ffi"]
        DEV["Tooling: pkg, scaffold, test_runner, debugger, lsp"]
        ENV["Governance: environment, spec_loader, versions, id_mint, dry_check"]
    end

    subgraph Backend["Backend (Storage & Artifacts)"]
        SPEC["spec/ (id_ledger.jsonl, registry.json, ai_spec.json, units.json, versions.json)"]
        PIPE[".myrapgl_env/ (sandbox, transport, live, audit.jsonl)"]
        PKG["Manifests (myrapgl.toml, myrapgl.lock.json)"]
        SRC[".mj Sources & native/myrapgl-rs/"]
    end

    CLI --> FE & ENG & DEV & ENV
    WEB --> FE & ENG & DEV & ENV
    VSC --> CLI & DEV

    FE --> SPEC & SRC
    ENG --> SPEC & SRC
    DEV --> SPEC & PKG & SRC
    ENV --> SPEC & PIPE
```

---

## 1. Backend Layer (Storage & Persistence)

| Branch | Storage Path | Purpose & Integrity Rules |
|---|---|---|
| `B` | `spec/id_ledger.jsonl` | Append-only permanent 256-bit ID ledger (`PYR-ID-<sha256>`). Never mutated or truncated in place. |
| `B` | `spec/registry.json` | Generated symbol/component registry rebuilt by `myrapgl/build_registry.py`. |
| `B` | `spec/ai_spec.json` | Machine-readable AI coding specification (`file_extension: ".mj"`), served by `ai-spec` and `/api/ai-spec`. |
| `B` | `spec/units.json` | Single source of truth for 5D `(L, T, M, K, I)` physics and electrical units, prefixes, and aliases. |
| `B` | `spec/versions.json` | Per-mode semantic version registry (`myrapgl-lang`, `native-bin`, etc.). |
| `C` | `.myrapgl_env/` | Dual-environment storage: `sandbox/inbox/`, `sandbox/rejected/`, `transport/queue/`, `transport/archive/`, `live/current.mj`, `live/history/v<N>.mj`, and append-only `audit.jsonl`. Live updates use atomic temp-file write + `flush()` + `os.replace`. |
| `D` | `myrapgl.toml`, `myrapgl.lock.json` | Project manifest (`edition = "2026"`) and SHA-256 package lockfile (`PYR-ERR-0018` on IO failure). |
| `E` | `*.mj`, `native/myrapgl-rs/` | UTF-8 `.mj` source files (`examples/`, `selfhost/`) and emitted/standalone Rust 2021 crates. |

---

## 2. Application Layer (Logic, Engines & Governance)

### Front-End & Static Verification (`F`)
- **Lexer (`myrapgl/lexer.py`, `tokens.py`)**: Tokenizes keywords, operators, literals, dimensional units, `f"..."` strings, and indentation blocks (`LexerError`).
- **Parser (`myrapgl/parser.py`, `ast_nodes.py`)**: Recursive-descent AST builder supporting `struct`, `match`, `try/catch/finally`, `budget`, `mission`, `send/receive`, `require/ensure`, `test`, `use`, `import` (`ParseError`).
- **Safety Checker & Linter (`myrapgl/safety.py`)**: Validates 5D dimensional units, ownership/`const`, nested loop restrictions (`--no-nested-loops` / `PYR-ERR-0006`), parallel-loop gating, sandbox I/O/FFI restrictions, RAM pre-flight checks, and lint warnings.
- **Formatter, Autofixer & Diagnostics (`myrapgl/fmt.py`, `diagnostics.py`)**: Deterministic formatting (`fmt --check`), dialect/syntax autofix (`fix`), and `rustc`-style line/col/caret/hint diagnostics in text or JSON.

### Execution Engines & Runtime (`G`)
- **Runtime Pillars (`myrapgl/runtime.py`)**: 5D unit algebra, TMR majority voting with auto-heal (`RadiationError`), interval uncertainty (`+-`, `.min`, `.max`, `.within`), DTN queues, formal contracts, and non-catchable `BudgetContext` / `BudgetError`.
- **Standard Library & FFI (`myrapgl/stdlib.py`, `ffi.py`)**: `BUILTIN_SIGNATURES`, value formatting, and sandbox-controlled external calls.
- **Tree-Walk Interpreter (`myrapgl/interpreter.py`)**: Reference AST execution with DTN simulation clock and telemetry log.
- **Bytecode Stack VM (`myrapgl/vm.py`)**: Stack-based VM with runtime `const` immutability (`VMUnsupported` on unsupported AST nodes).
- **Zero-GC Rust Codegen (`myrapgl/backends/rust_codegen.py`)**: Emits Rust 2021 crates verified by `validate_emitted_rust`.

### Developer Tooling (`H`)
- **Package Manager & Scaffolder (`pkg.py`, `scaffold.py`)**: Curated built-in registry (`astro`, `dtn-bpv7`, `tensor`, `web`, `crypto`) and project generator emitting `.mj` MVC/test layouts.
- **Embedded Test Runner (`test_runner.py`)**: Discovers `*.mj` and `*_test.mj` files and runs `test "..."` blocks.
- **Debugger (`debugger.py`)**: Step-by-step traces and line breakpoints across both `interpreter` and `vm` engines.
- **Language Server (`lsp.py`)**: Zero-dependency JSON-RPC 2.0 stdio server supporting diagnostics, hover, completion, and formatting.

### Dual-Environment Pipeline & ID Governance (`J`)
- **`SandboxRunner` & `EnvironmentManager` (`environment.py`)**: Executes candidate `.mj` programs under hard step/energy budgets, catches `(MyraPGLError, LexerError, ParseError, BudgetError)` cleanly into `SandboxReport`, queues SHA-256 `TransportBundle` records, promotes atomically to Live, and supports instant rollback.
- **15-Check DRY & ID Audit (`dry_check.py`, `id_mint.py`, `build_registry.py`)**: Enforces 100% unique 256-bit ID coverage across keywords, operators, builtins, units, errors, CLI commands, API endpoints, UI controls, and the spec ledger.

---

## 3. Frontend Layer (Interfaces)

### CLI (`myrapgl/cli.py`)
- **Execution & Verification**: `run`, `repl`, `--demo`, `check`, `lint`, `fmt`, `fix`, `test`, `debug`
- **Compilation & Tooling**: `vm`, `build`, `compile`, `lsp`, `ai-spec`, `doctor`, `dry-check`, `version`, `help`
- **Packages & Pipeline**: `new`, `pkg`, `sandbox`, `transport`, `live`, `bot-watch`, `server`

### Hardened Web Studio IDE (`server/myrapgl_server.py`)
- Enforces `Content-Length`, 2 MB POST body cap (`HTTP 413`), UTF-8 JSON object validation (`HTTP 400`), integer `steps` in `[1, 1_000_000]`, and trace cap at `2,000` events.
- Returns structured diagnostic JSON on all errors (zero raw Python tracebacks).
- Exposes 27 registered interactive UI controls (`PYR-UI-0001`–`PYR-UI-0027`).

### VS Code Extension (`editors/vscode/`)
- Activates `onLanguage:myrapgl` for `.mj` files only (`scopeName: "source.myrapgl"`).
- Commands: `myrapgl.check`, `myrapgl.run`, `myrapgl.vm`, `myrapgl.fmt`, `myrapgl.lint`, `myrapgl.test`, `myrapgl.aiSpec`.
- Connects directly to `myrapgl lsp` for live editor intelligence.
