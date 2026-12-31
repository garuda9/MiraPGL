# MyraPGL v1.0.0 — Open-Source Safety-Critical & Aerospace Engineering Language

**MyraPGL** is an open-source, production-grade engineering programming language, static verifier, bytecode VM, zero-GC Rust compiler backend, and IDE/Studio suite designed for robotics, aerospace, embedded control, and autonomous AI coding pipelines.

---

## Six Next-Gen Pillars Built Into MyraPGL

| Pillar | Syntax / API | Engineering Guarantee |
| :--- | :--- | :--- |
| **5D Dimensional Physics & Electrical Units** | `899 kg`, `3.72 m/s2`, `24 V * 2 A`, `100 kPa`, `.to("kmh")` | Tracks `(L, T, M, K, I)` dimensions statically and at runtime; rejects mismatched units immediately (`UnitError`). |
| **Radiation-Hardened Memory (TMR)** | `tmr(420 Wh, "bat")`, `read(x)`, `inject_fault(...)` | Triple-replica majority voting auto-heals single-event upsets (`healed` counter) and raises `RadiationError` on multi-bit divergence. |
| **Interval Uncertainty Propagation** | `18.4 m +- 0.6 m`, `a + b`, `.min`, `.max`, `.within(...)` | Propagates sensor error bars across `+`, `-`, `*`, `/` and validates safety corridors. |
| **Delay-Tolerant Networking (DTN)** | `link_delay("earth", 14 min)`, `send ... -> ... priority=10, ttl=1 sol`, `receive ...` | NASA Bundle Protocol priority & TTL semantics for high-latency space/edge links. |
| **Formal Safety Contracts** | `require cond, "msg"`, `ensure cond, "msg"` | Enforceable pre/post-conditions integrated with `try/catch/finally` recovery. |
| **Hard Energy & Compute Budgets** | `budget energy=100 Wh, steps=5000:`, `spend(12 Wh)` | Deterministic step & energy caps that cannot be bypassed by `catch` (`BudgetError` always propagates). |

---

## Key Features in v1.0.0

- **Zero-Traceback Error Diagnostics**: `rustc`-style line/column/caret/fix-it diagnostics (`--json` mode supported) across CLI, Interpreter, VM, Static Checker, and Web Studio.
- **Full Bytecode VM Parity**: `MyraPGLVM` executes all MyraPGL constructs (`struct`, `match`, `try/catch/finally`, closures/lambdas, `budget`, `mission`, `send/receive`, `f"..."`, slicing) with runtime `const` immutability.
- **Zero-GC Rust Compilation (`myrapgl build --target rust`)**: Transpiles MyraPGL programs to self-contained Rust 2021 crates + includes a standalone pure-Rust runtime (`native/myrapgl-rs/`).
- **LSP & Zero-Dependency VS Code Extension (`editors/vscode/`)**: Live diagnostics, hover docs, autocomplete, formatting, snippets, and commands over JSON-RPC 2.0.
- **Built-In Packages (`use`)**: `astro`, `dtn-bpv7`, `tensor`, `web`, and `crypto` backed by `myrapgl pkg` (`myrapgl.toml` + SHA-256 `myrapgl.lock.json`).
- **Hardened Web Studio (`myrapgl server`)**: Sandboxed simulation, HTTP body/steps validation, lint, test runner, execution trace viewer, and HTML5 canvas visual simulator.
- **First-Shot AI Grounding**: Machine-readable `spec/ai_spec.json` and concise `PROMPT_GUIDE.md` so AI agents write valid `.mj` code on the first try.

---

## Quick Start

```powershell
# Run the Mars Rover autonomous demo
python myrapgl.py --demo

# Run static safety checks, linter, formatter, and embedded tests
python myrapgl.py check examples/mars_rover.mj
python myrapgl.py lint examples/mars_rover.mj
python myrapgl.py fmt --check examples/mars_rover.mj
python myrapgl.py test examples/mars_rover.mj

# Execute via fast Bytecode VM or interactive REPL
python myrapgl.py vm examples/mars_rover.mj
python myrapgl.py repl

# Launch the hardened Web Studio IDE
python myrapgl.py server --port 8765

# Run automated test suites & DRY audit
python test_myrapgl.py
python test_environment.py
python test_v03.py
python myrapgl/dry_check.py
```

---

## Dual-Environment Deployment: Sandbox → SHA-256 Transport Gate → Live

```text
[Developer / AI Bot] -> [Static Check + Sandbox] -> [Transport Gate (SHA-256)] -> [Atomic Live + Instant Rollback]
```

```powershell
python myrapgl.py sandbox examples/mars_rover.mj --steps 10000
python myrapgl.py transport submit examples/mars_rover.mj --author flight-eng --notes "sol 142 update"
python myrapgl.py transport list
python myrapgl.py transport promote
python myrapgl.py live status
python myrapgl.py live run
python myrapgl.py live rollback
```

---

## Example Program

```python
use astro

struct Telemetry:
    rover: str
    battery: Wh = 420 Wh

mission "ARES-7 Sol 142 Surface Traverse":
    let state = Telemetry(rover="ARES-7")
    let weight = 899 kg * astro.MARS_G
    let battery = tmr(state.battery, "primary_battery")
    let obstacle = 18.4 m +- 0.6 m

    link_delay("earth_link", 14 min)
    send f"{state.rover} weight={weight:.0f}" -> "earth_link" priority=10, ttl=1 sol
    advance_clock(14 min)
    print(receive "earth_link", "| range:", obstacle)
```

---

## Further Reading

- **[PROMPT_GUIDE.md](PROMPT_GUIDE.md)** — Single-document authoritative AI coding guide (`spec/ai_spec.json` for JSON).
- **[COOKBOOK.md](COOKBOOK.md)** — Production engineering recipes across physics, electrical, TMR, uncertainty, DTN, edge AI, and testing.
- **[MYRAPGL.md](MYRAPGL.md)** — Full language reference, architecture, and CLI documentation.

---

## License & Credits

Licensed under the **MIT License** ([LICENSE](LICENSE)) — Copyright (c) 2026 **Girish Babu Boddu**.

- **Author / Creator:** Girish Babu Boddu
