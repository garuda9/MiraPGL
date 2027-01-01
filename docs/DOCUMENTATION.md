# MiraPGL Documentation

Version 1.0.0 | Source extension: `.mj` | License: MIT (`MiraPGL`)

MiraPGL is a programming language and toolchain for robotics, aerospace, embedded control, and AI-assisted coding workflows. It runs on the Python standard library with zero external runtime dependencies, and ships with a bytecode VM, a static safety checker, a Rust code generator, a standalone Rust runtime, a local web IDE, and a VS Code extension.

Every source file uses the `.mj` extension. The older `.mirapgl` file extension was removed in v1.0.0.

---

## Companion Specification Skill

If you build software with MiraPGL or ask an AI coding agent to write and maintain specs for your project, use the companion ledger skill:

- **Repository:** https://github.com/garuda9/mira-one-stop-skills

It keeps an application's functional and UI specification in a single append-only ledger (`docs/instructions.md`) with unique IDs, UTC timestamps, derived version numbers, and cross-links across Frontend, Application Layer, and Backend. This repository uses that exact ledger at [`docs/instructions.md`](instructions.md).

---

## 1. Requirements and Installation

- **Python 3.10 or newer** (no `pip` packages needed to run the core language, CLI, VM, LSP, or web server).
- **Optional: Rust (`rustc` / `cargo`)** if you want to compile emitted Rust crates or build the standalone binary in `native/mirapgl-rs/`.
- **Optional: Node.js** if you want to check or run the VS Code extension source in `editors/vscode/`.

Run directly from a clone:

```powershell
git clone https://github.com/garuda9/MiraPGL.git
cd MiraPGL
python mirapgl.py --demo
```

Check your local toolchain:

```powershell
python mirapgl.py doctor
python mirapgl.py version
```

`doctor` lists which tools are present (`python3`, `python`, `mirapgl`, `node`, `rustc`, `cargo`, `g++`, `pm2`) and prints available system RAM.

---

## 2. Writing `.mj` Programs

### Variables and constants

Use `let` for mutable values and `const` for immutable ones. Booleans and null are lowercase: `true`, `false`, `none`.

```text
let count = 0
const MARS_G = 3.72 m/s2
count += 5
count = count // 2
let power = 2 ** 8
```

Assigning to a `const` variable or mutating a `const` list or dict is rejected by both the static checker and the VM.

### Functions and contracts

Functions use `fn`, 4-space indentation, and optional unit or type annotations. Add `require` for preconditions and `ensure` for postconditions.

```text
fn solar_power(voltage: V, current: A) -> W:
    require voltage >= 0 V, "Voltage must be non-negative"
    require current >= 0 A, "Current must be non-negative"
    let watts = voltage * current
    ensure watts >= 0 W, "Power cannot be negative"
    return watts
```

If a `require` or `ensure` check fails, MiraPGL raises a structured `ContractError` with line and column numbers.

### Control flow

`if`, `elif`, `elseif`, `else if`, `else`, `for`, `while`, `break`, `continue`, `match`, and `try`/`catch`/`finally` are supported across the interpreter and bytecode VM.

```text
for i in range(0, 6):
    if i == 2:
        continue
    if i == 5:
        break
    print(i)

let phase = "EDL"
match phase:
    "CRUISE" => print("Cruising")
    "EDL" => print("Entry, Descent, Landing")
    _ => print("Standby")
```

### Structs, lambdas, strings, and slicing

```text
struct MicrogridState:
    site: str
    battery: Wh = 1200 Wh

let grid = MicrogridState(site="Pune-Rooftop-01")
grid.battery -= 180 Wh
print(f"{grid.site}: {grid.battery.to('kWh')}")

let nums = [10, 20, 30, 40]
let double = (x) => x * 2
print(nums[-1], nums[1:3], map(double, nums))
```

### Linear ownership

Move a value with `move(x)` when you want to enforce single-owner semantics. Reading the original variable after a move fails static checking (`PYR-ERR-0002`).

---

## 3. Built-In Engineering Features

### 5D physical and electrical units

MiraPGL tracks five base dimensions: length (`m`), time (`s`), mass (`kg`), temperature (`K`), and electric current (`A`). Adding meters to seconds fails with `UnitError` before or during execution.

| Quantity | Units |
| :--- | :--- |
| Length | `m`, `cm`, `mm`, `km`, `au`, `ft`, `mi` |
| Time | `s`, `ms`, `min`, `hr`, `sol` |
| Mass | `kg`, `g`, `t`, `lb` |
| Temperature | `K`, `degC` |
| Velocity and acceleration | `mps` (`m/s`), `kmh` (`km/h`), `mps2` (`m/s2`) |
| Force, energy, power | `N`, `kN`, `lbf`, `J`, `kJ`, `MJ`, `Wh`, `kWh`, `W`, `kW` |
| Pressure | `Pa`, `kPa`, `MPa`, `bar`, `atm`, `psi` |
| Electrical | `V`, `A`, `mA`, `ohm` |

Convert between compatible units with `.to("unit")`, for example `(48 V * 12 A).to("kW")`. You can define custom units with `define_unit(...)`.

### Triple Modular Redundancy (TMR)

`tmr(value, label)` stores three copies of a value. Calling `read(v)` runs majority voting. If one replica is corrupted, MiraPGL returns the healthy value and increments `v.healed`. If two or more disagree, it raises `RadiationError`.

```text
let bat = tmr(1200 Wh, "bank_a")
inject_fault(bat, 1, -500 Wh)
print(read(bat), "healed:", bat.healed)
```

### Interval uncertainty

Attach sensor error bounds with `+-`. Arithmetic propagates the bounds and exposes `.min`, `.max`, and `.within(...)`.

```text
let forecast = 4.5 kWh +- 0.3 kWh
let reserve = 1.2 kWh +- 0.1 kWh
let net = forecast - reserve
print(net, net.min, net.max)
```

### Delay-Tolerant Networking (DTN)

Model delayed links with priority and time-to-live (TTL):

```text
link_delay("ops_center", 5 min)
send "NOMINAL" -> "ops_center" priority=8, ttl=1 hr
advance_clock(5 min)
print(receive "ops_center")
```

Expired bundles are dropped and counted on the DTN queue.

### Energy and step budgets

Wrap work in `budget energy=..., steps=...:` and record energy usage with `spend(...)`. When a budget hits zero, `BudgetError` is raised and cannot be swallowed by `catch`.

```text
budget energy=500 Wh, steps=50:
    spend(180 Wh)
    print("Within budget")
```

### Built-in packages (`use`)

No external downloads are needed for these five modules:

- `astro` — gravity constants, orbital velocity, escape velocity, Hohmann delta-V, vis-viva.
- `dtn-bpv7` — bundle creation, validation, priority constants, hashing.
- `tensor` — `dot`, `norm`, `add`, `sub`, `scale`, `matmul`, `argmax`, `softmax`, `relu`, `sigmoid`.
- `web` — HTTP response helpers (`ok`, `bad_request`, `not_found`, `json_response`).
- `crypto` — `sha256`, `hmac_sha256`, `sign_envelope`, `verify_envelope`.

### Embedded tests

Write unit tests directly inside `.mj` files:

```text
test "power calculation":
    require solar_power(24 V, 5 A) == 120 W, "Expected 120 W"
```

Run them with `python mirapgl.py test examples/solar_microgrid.mj`.

---

## 4. Audit Trails and Permanent IDs

MiraPGL keeps two separate audit records so both code changes and language surface symbols remain traceable:

1. **Dual-environment deployment log (`.mirapgl_env/`):**
   Every candidate goes through `Sandbox -> SHA-256 Transport Gate -> Atomic Live` with history snapshots (`live/history/v<N>.mj`), instant rollback, and an append-only `.mirapgl_env/audit.jsonl` log.
2. **Permanent 256-bit ID ledger (`spec/id_ledger.jsonl` and `spec/registry.json`):**
   Keywords, operators, builtins, package exports, units, error codes, CLI commands, HTTP routes, and Web Studio UI controls each carry a permanent ID (`PYR-KW-*`, `PYR-OP-*`, `PYR-FN-*`, `PYR-PKG-*`, `PYR-UNIT-*`, `PYR-ERR-*`, `PYR-CLI-*`, `PYR-API-*`, `PYR-UI-*`, `PYR-ID-*`).

Run the 15-check audit at any time:

```powershell
python mirapgl/dry_check.py
```

When `EnvironmentManager` is instantiated with a custom `root_dir`, it writes a scoped `id_ledger.jsonl` inside that directory instead of touching `spec/id_ledger.jsonl`.

---

## 5. Command-Line Reference

| Command | Purpose |
| :--- | :--- |
| `mirapgl run <file.mj> [--json] [--sandbox]` | Run with the reference interpreter |
| `mirapgl vm <file.mj> [--json]` | Run on the bytecode stack VM |
| `mirapgl repl` | Start the interactive REPL (default with no args) |
| `mirapgl --demo` | Run the Mars rover mission demo |
| `mirapgl check <file.mj> [--no-nested-loops\|--flight-mode] [--sandbox] [--skip-ram-check] [--json]` | Static unit, ownership, loop, and RAM check |
| `mirapgl lint <file.mj> [--json]` | Lint for unused variables, float `==`, unreachable code |
| `mirapgl fmt <file.mj>... [--check]` | Format source or verify formatting |
| `mirapgl fix <file.mj> [--write] [--json]` | Auto-fix common syntax slips |
| `mirapgl test [path] [--json]` | Run `test "..."` blocks in `.mj` files |
| `mirapgl debug <file.mj> [--trace] [--break LINE] [--engine interpreter\|vm] [--json]` | Step trace or breakpoint debugging |
| `mirapgl build <file.mj> [--target rust] [--out DIR]` | Generate a standalone Rust 2021 crate |
| `mirapgl compile <file.mj> [-o OUTPUT]` | Compile to native binary via `rustc` |
| `mirapgl lsp` | Start the stdio JSON-RPC 2.0 language server |
| `mirapgl ai-spec [--json\|--markdown]` | Print the machine-readable AI coding spec |
| `mirapgl new <app_name> [--web]` | Scaffold a new MiraPGL web app |
| `mirapgl pkg <init\|add\|list\|catalog> [name]` | Manage `mirapgl.toml` and `mirapgl.lock.json` |
| `mirapgl sandbox <file.mj> [--steps N] [--json]` | Execute inside a bounded sandbox |
| `mirapgl transport <submit\|list\|promote> ...` | Submit, inspect, or promote SHA-256 bundles |
| `mirapgl live <status\|run\|rollback>` | Inspect, execute, or roll back the live release |
| `mirapgl bot-watch [--interval S] [--no-auto-promote] [--author NAME]` | Watch `sandbox/inbox/` for new `.mj` files |
| `mirapgl server [--host H] [--port P]` | Start the local Web Studio IDE |
| `mirapgl dry-check` | Verify DRY rules and unique ID coverage |
| `mirapgl doctor` | Check installed tools and available RAM |
| `mirapgl version` | Print per-component versions from `spec/versions.json` |

Valid commands exit with code `0`. Invalid input or runtime failures print structured diagnostics (or JSON with `--json`) and exit with code `1` without raw Python tracebacks.

---

## 6. Deployment Pipeline: Sandbox to Live

```powershell
# 1. Test candidate code with a step cap
python mirapgl.py sandbox examples/solar_microgrid.mj --steps 10000

# 2. Submit to the SHA-256 transport queue
python mirapgl.py transport submit examples/solar_microgrid.mj --author ops --notes "initial grid controller"

# 3. Inspect queue and promote atomically to Live
python mirapgl.py transport list
python mirapgl.py transport promote

# 4. Run or roll back Live
python mirapgl.py live status
python mirapgl.py live run
python mirapgl.py live rollback
```

Writes to `.mirapgl_env/live/current.mj` go through a temp file, `flush()`, and `os.replace()`, so readers never see a half-written file.

---

## 7. Web Studio Server and HTTP API

Start locally:

```powershell
python mirapgl.py server --host 127.0.0.1 --port 8765
```

- **GET routes:** `/`, `/index.html`, `/api/version`, `/api/ram`, `/api/ai-spec`, `/download/mirapgl`, `/api/live/status`, `/api/transport/list`.
- **POST routes:** `/api/check`, `/api/lint`, `/api/fmt`, `/api/test`, `/api/trace`, `/api/simulate`, `/api/vm`, `/api/aot`, `/api/native`, `/api/transport/submit`, `/api/transport/promote`, `/api/live/run`.

POST requests require `Content-Length`, enforce a 2 MB body cap (HTTP `413`), require a valid UTF-8 JSON object (HTTP `400`), and bound `steps` to `[1, 1_000_000]` (HTTP `400`). Traces are capped at `2,000` events.

Do not expose `/api/native`, `/api/aot`, or `/api/simulate` directly to the public internet without authentication and container isolation. See [`SECURITY.md`](../SECURITY.md).

---

## 8. VS Code Extension and LSP

`editors/vscode/` provides a zero-dependency VS Code extension for `.mj` files with syntax highlighting, snippets, hover docs, autocomplete, live diagnostics, formatting, and commands (`MiraPGL: Run Static Safety Check`, `Run Active File`, `Run in Bytecode VM`, `Format Document`, `Lint Active File`, `Run Test Blocks`, `Open AI Spec Prompt Guide`).

The LSP server (`python mirapgl.py lsp`) speaks JSON-RPC 2.0 over stdio using Python's standard library.

---

## 9. Testing and CI

Run the full local test suite:

```powershell
python test_mirapgl.py
python test_environment.py
python test_v03.py
python -m unittest tests/test_commercial_r1.py tests/test_ai_first_shot_r2.py tests/test_gate2_regressions.py
python mirapgl/dry_check.py
python benchmarks/top20_programs.py
python benchmarks/ai_first_shot_eval.py
```

On Windows PowerShell 5.1, wildcard globs are not expanded automatically for CLI arguments. Pass expanded paths when checking formatting:

```powershell
$files = (Get-ChildItem examples\*.mj).FullName
python mirapgl.py fmt --check @files
```

GitHub Actions (`.github/workflows/mirapgl-ci.yml`) runs the Python 3.11 test suites, `dry_check.py`, a release build of `native/mirapgl-rs/` with `cargo build --release`, and native binary smoke tests on `calculator.mj` and `mars_edl_flight_computer.mj`.

---

## 10. Known Limitations

- MiraPGL has not completed an independent third-party security audit.
- Compiling native binaries locally requires `rustc` and `cargo` on the host machine (the CI runner builds on Ubuntu).
- Python package wheels are not automatically hosted in GitHub Packages because GitHub Packages does not provide a PyPI registry; installable archives are attached to GitHub Releases instead.

---

## 11. License and Credits

Licensed under the [MIT License](../LICENSE) — Copyright (c) 2026-2027 **MiraPGL**.

- **Maintainer / Contact:** MiraPGL (`admin@mirapgl.com` ? `bugs@mirapgl.com`)
- **Companion Skill:** [mira-one-stop-skills](https://github.com/garuda9/mira-one-stop-skills) (MIT License)
