# MIRAPGL.md — MiraPGL v1.0.0 Architecture, Language Spec & AI Context

> **Upload this file (or `PROMPT_GUIDE.md` / `spec/ai_spec.json`) to any AI or coding agent** so it can write zero-error `.mj` code on the first try and understand MiraPGL's complete toolchain.

---

## 1. Identity & Release (`v1.0.0`)

**MiraPGL** is an open-source, production-grade, safety-critical engineering programming language, verifier, bytecode VM, zero-GC Rust compiler backend, and IDE/Studio suite. It treats **5D physical & electrical dimensional correctness, radiation-hardened TMR memory, interval uncertainty propagation, delay-tolerant networking (DTN), formal contracts, hard energy/step budgets, and SHA-256 Sandbox → Live deployment** as first-class language primitives.

Run `python mirapgl.py version` to inspect live component versions loaded from `spec/versions.json`.

---

## 2. Capabilities & Tooling

| Subsystem | Module / Entrypoint | Capability |
| :--- | :--- | :--- |
| **Core Language & 5D Units** | `mirapgl/lexer.py`, `parser.py`, `runtime.py` | 5D SI/Electrical/Pressure/Thermal dimensions `(L, T, M, K, I)`, custom units (`define_unit`), `struct`, closures, `try/catch/finally`, `match`, `f"..."`, slicing, `break`/`continue` |
| **Bytecode VM (100% Parity)** | `mirapgl/vm.py` (`mirapgl vm`) | Full AST parity with reference `Interpreter` (`20/20` Top-20 native execution), frame-local iterators, runtime `const` immutability |
| **Flow-Sensitive Verifier & Linter** | `mirapgl/safety.py` (`mirapgl check`, `lint`) | Static 5D unit inference, typed `fn`/`let` verification, branch-aware `move()` ownership, zero-divisor checks, `--no-nested-loops` flight mode, `--json` rustc-style caret diagnostics |
| **Formatter & Auto-Fixer** | `mirapgl/fmt.py` (`mirapgl fmt`, `fix`) | Idempotent formatting preserving `key=val` options and compound units; deterministic `fix` for `def`→`fn`, `True/False/None`→`true/false/none`, `===`→`==`, `&&/||`→`and/or` |
| **Zero-GC Rust Backend** | `mirapgl/backends/rust_codegen.py` (`mirapgl build`) | Self-contained Rust 2021 crate generation (`20/20` benchmark lowering) + standalone pure-Rust runtime (`native/mirapgl-rs/`) |
| **LSP & VS Code Extension** | `mirapgl/lsp.py`, `editors/vscode/` | Zero-dependency Node.js LSP client (`textDocument/publishDiagnostics`, hover, completion, formatting) + commercial snippets & TextMate grammar |
| **Built-In Packages** | `mirapgl/stdlib.py`, `pkg.py` | `use astro`, `use dtn-bpv7`, `use tensor`, `use web`, `use crypto` + `mirapgl.toml` / SHA-256 `mirapgl.lock.json` |
| **Test Runner & Debugger** | `mirapgl/test_runner.py`, `debugger.py` | `test "..."` blocks (`mirapgl test`) and step-trace debugger (`mirapgl debug --trace`) |
| **Hardened Web Studio** | `server/mirapgl_server.py` (`mirapgl server`) | Sandboxed execution, strict HTTP 400/413 validation, `/api/check`, `/api/lint`, `/api/test`, `/api/trace`, `/api/ai-spec`, HTML5 visual simulator |
| **Dual-Env Pipeline** | `mirapgl/environment.py` | Step/energy-bounded Sandbox → SHA-256 Transport Gate → atomic Live swap + instant rollback + `bot-watch` |

---

## 3. Exact MiraPGL Syntax & Grammar Reference

### Core & Contextual Keywords
- **Core keywords**: `let`, `const`, `create`, `variable`, `constant`, `update`, `show`, `fn`, `return`, `if`, `elif`, `elseif`, `else`, `while`, `for`, `in`, `match`, `and`, `or`, `not`, `true`, `false`, `none`, `require`, `ensure`, `budget`, `mission`, `send`, `receive`, `fail`, `break`, `continue`, `try`, `import`, `as`
- **Contextual keywords** (valid as variable names outside header position): `struct`, `use`, `test`, `catch`, `finally`
- **Operators**: `+`, `-`, `*`, `/`, `//`, `%`, `**`, `+=`, `-=`, `*=`, `/=`, `==`, `!=`, `<`, `>`, `<=`, `>=`, `+-`, `->`, `=>`, `in`, `not in`, `and`, `or`, `not`

### 5D Physical & Electrical Units (`spec/units.json`)
- **Length (`L`)**: `m`, `cm`, `mm`, `km`, `au`, `ft`, `mi`
- **Time (`T`)**: `s`, `ms`, `min`, `hr`, `sol` (`88775.244 s`)
- **Mass (`M`)**: `kg`, `g`, `t`, `lb`
- **Temperature (`K`)**: `K`, `degC`
- **Current (`I`)**: `A`, `mA`
- **Derived Mechanics & Pressure**: `m/s` (`mps`), `km/h` (`kmh`), `m/s2` (`mps2`), `N`, `kN`, `lbf`, `J`, `kJ`, `MJ`, `Wh`, `kWh`, `W`, `kW`, `Pa`, `kPa`, `MPa`, `bar`, `atm`, `psi`, `Hz`, `kHz`, `MHz`, `rpm`
- **Electrical**: `V`, `mV`, `ohm` (`V * A == W`, `V / A == ohm`)
- **Data & Dimensionless**: `B`, `KB`, `MB`, `GB`, `pct`, `rad`, `deg`
- **Quantity API**: `.to("unit")`, `.si`, `.value`, `.unit`, `quantity(val, "unit")`, `define_unit(name, scale_qty)`

### Next-Gen Primitives & Language Features
```python
# 1. Dimensional physics & electrical units
const MARS_G = 3.72 m/s2
let weight = 899 kg * MARS_G            # -> 3344 N
let power = 24 V * 2.5 A                # -> 60 W

# 2. Interval uncertainty (+-) with arithmetic propagation
let a = 18.4 m +- 0.6 m
let b = 1.6 m +- 0.2 m
let total = a + b                       # 20 m +- 0.8 m
require total.within(19.0 m, 21.0 m), "sensor range out of bounds"

# 3. Radiation-hardened Triple Modular Redundancy (TMR)
let bat = tmr(420 Wh, "primary_battery")
inject_fault(bat, 1, -999 Wh)           # cosmic-ray upset
let safe = read(bat)                    # auto-heals -> 420 Wh; bat.healed == 1

# 4. Typed functions, formal contracts & error handling
fn safe_div(a: m, b: s) -> m/s:
    require b > 0 s, "positive duration required"
    let r = a / b
    ensure r >= 0 m/s, "non-negative speed"
    return r

try:
    let _r = safe_div(10 m, 0 s)
catch err:
    print(f"Handled {err.code}: {err.message}")

# 5. Energy & compute budgets (BudgetError cannot be caught by try/catch)
budget energy=100 Wh, steps=5000:
    spend(12 Wh)

# 6. Delay-Tolerant Networking (DTN)
link_delay("earth_dsn", 14 min)
send "ALERT" -> "earth_dsn" priority=10, ttl=1 sol
advance_clock(14 min)
let msg = receive "earth_dsn"

# 7. Typed structs, lambdas, slicing, and f-strings
struct Rover:
    name: str
    energy: Wh = 400 Wh

let rover = Rover(name="Ares-7")
let nums = [10, 20, 30, 40]
let tail = map((x) => x * 2, nums[-2:])
print(f"{rover.name}: {rover.energy:.1f}, tail={tail}")

# 8. Built-in packages & unit tests
use astro
test "mars gravity check":
    require astro.MARS_G == 3.72 m/s2, "unexpected Mars gravity"
```

---

## 4. Honest Scope & Hardware Boundaries

- **Software simulation of TMR & DTN**: `tmr()` executes triple-replica majority voting in process memory (not physically isolated radiation-hardened SRAM banks), and DTN simulates NASA Bundle Protocol priority/TTL queues in-memory rather than live RF/UDP hardware sockets.
- **Native Rust builds**: Exporting zero-GC native binaries (`mirapgl build --target rust` or `native/mirapgl-rs`) requires `rustc`/`cargo` on the target build host.
- **Ecosystem**: Built-in `use` packages (`astro`, `dtn-bpv7`, `tensor`, `web`, `crypto`) run in both standard and sandboxed modes; host Python interop (`ffi_call`) and host file I/O (`read_file`/`write_file`) are explicitly blocked in sandbox mode.

---

## 5. Complete CLI Reference

```powershell
python mirapgl.py version                     # Per-mode versions from spec/versions.json
python mirapgl.py <file.mj>             # Run via reference Interpreter
python mirapgl.py vm <file.mj>          # Run via Bytecode VM
python mirapgl.py check <file.mj>       # Static safety & 5D unit check (--json, --no-nested-loops)
python mirapgl.py lint <file.mj>        # Static linter warnings (--json)
python mirapgl.py fmt <file.mj>         # Format code (--check)
python mirapgl.py fix <file.mj>         # Auto-fix common Python/JS syntax slips (--write)
python mirapgl.py test <file_or_dir>         # Run embedded `test "..."` blocks (--json)
python mirapgl.py debug <file.mj>       # Step trace debugger (--trace, --json)
python mirapgl.py build <file.mj> --target rust  # Emit compilable zero-GC Rust crate
python mirapgl.py ai-spec [--json|--markdown]        # Emit authoritative AI spec
python mirapgl.py lsp                        # Start JSON-RPC 2.0 Language Server
python mirapgl.py sandbox <file.mj>     # Step-bounded sandbox execution
python mirapgl.py transport <submit|list|promote>     # SHA-256 Transport Gate
python mirapgl.py live <status|run|rollback>  # Atomic Live management
python mirapgl.py server                     # Launch hardened Web Studio IDE
```
