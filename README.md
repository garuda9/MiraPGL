<p align="center">
 <img src="https://raw.githubusercontent.com/mirapgl/.github/main/mirapgl-banner.png" alt="MiraPGL" width="100%">
</p>

# MiraPGL (`.mj`)

[Editor setup](docs/developers.md) · [AI assistants and MCP](AI_COOKBOOK.md) · [230 exercises](examples/library) · [Language reference](MIRAPGL.md) · [Wiki](https://github.com/mirapgl/MiraPGL/wiki)

### Try the developer tools from source

[Website](https://mirapgl.com/) · [Downloads](docs/developers.md#downloads)

With Python 3.10+ in an activated virtual environment, run these commands from the repository root.

```sh
python -m pip install .
mirapgl run examples/library/000-basics.mj
mirapgl sandbox examples/library/219-robotics.mj --steps 10000
```

The first program prints Hello, World! The warehouse controller prints STOP because an obstacle may be closer than the stopping distance. The [AI cookbook](AI_COOKBOOK.md) walks through changing the input and checking the result.

[![MiraPGL CI](https://github.com/mirapgl/MiraPGL/actions/workflows/mirapgl-ci.yml/badge.svg)](https://github.com/mirapgl/MiraPGL/actions)
[![Latest Release](https://img.shields.io/github/v/release/mirapgl/MiraPGL)](https://github.com/mirapgl/MiraPGL/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

MiraPGL is an open-source programming language (`.mj`) with a static checker, bytecode VM, Rust code generator, standalone native Rust runtime, LSP server, and web playground.

The core safety ideas were inspired by fault-tolerant aerospace software (like Mars mission systems), where silent bugs and runaway loops are unacceptable. MiraPGL brings those same guarantees to everyday software development: backend services, AI agents, chatbots, robotics controllers, IoT devices, and automated code pipelines.

## Why Developers Use MiraPGL

| Capability | Syntax / Tooling | Practical Benefit |
| :--- | :--- | :--- |
| Physical & Electrical Units | `1.5 m/s`, `120 Wh`, `24 V * 2 A`, `.to("kmh")` | Catches unit conversion bugs before code runs (`UnitError`). Useful in robotics, IoT, energy, and hardware control. |
| Hard Execution Budgets | `budget energy=25 Wh, steps=5000:` | Caps compute steps and resource usage. `BudgetError` cannot be swallowed by `try/catch`, which makes running untrusted or dynamically generated code safer. |
| Sandbox-to-Live Gate | `mirapgl sandbox`, `transport`, `live rollback` | Verifies candidate `.mj` scripts in a bounded sandbox, hashes them with SHA-256, promotes atomically, and rolls back in one command. |
| Interval Uncertainty | `2.4 m +- 0.15 m`, `.min`, `.max`, `.within(...)` | Propagates sensor tolerance and measurement bounds automatically through arithmetic. |
| Fault-Tolerant State (TMR) | `tmr(val, "label")`, `read(x)` | Triple-replica voting detects and heals corrupted state values automatically. |
| Formal Contracts | `require cond, "msg"`, `ensure cond, "msg"` | Expresses preconditions and postconditions directly in code without external assertion frameworks. |
| Priority & TTL Queues | `send ... -> "bus" priority=10, ttl=30 s` | Models delayed or intermittent network links for edge devices, bots, and background workers. |

## What Ships in v1.0

- **Multiple Execution Backends:** Tree-walk interpreter (`mirapgl run`), bytecode stack VM (`mirapgl vm`), Rust 2021 codegen (`mirapgl build --target rust`), and a zero-dependency native Rust binary (`native/mirapgl-rs/`).
- **Clear Diagnostics:** Line, column, caret, and fix hints in both plain-text and `--json` formats.
- **Zero-Dependency VS Code Extension & LSP:** Syntax highlighting, hover docs, autocomplete, formatting, and live diagnostics for `.mj` files (`editors/vscode/`).
- **Built-In Web Studio:** Run `mirapgl server --port 8765` for a local browser IDE with sandbox checks, formatter, linter, test runner, and step tracer.
- **Built-In Package Manager:** `mirapgl pkg` manages `mirapgl.toml` and SHA-256 `mirapgl.lock.json` with built-in modules (`web`, `tensor`, `crypto`, `dtn-bpv7`, `astro`).

## Installation

Install from PyPI, or install the v1.2.2 wheel from its GitHub Release:

```bash
pip install mirapgl
pip install https://github.com/mirapgl/MiraPGL/releases/download/v1.2.2/mirapgl-1.2.2-py3-none-any.whl
```

Or run the container image from GitHub Packages (published automatically on release tags):

```bash
docker run --rm ghcr.io/mirapgl/mirapgl:latest version --json
```

Standalone native binaries for Linux, macOS, and Windows plus the VS Code `.vsix` extension are available on the [Releases page](https://github.com/mirapgl/MiraPGL/releases).

## Quick Start

```bash
# Run an everyday calculator or AI/robotics safety guard example
python mirapgl.py run examples/calculator.mj
python mirapgl.py run examples/ai_agent_guard.mj

# Static safety check, lint, format, and run embedded tests
python mirapgl.py check examples/ai_agent_guard.mj
python mirapgl.py lint examples/ai_agent_guard.mj
python mirapgl.py fmt --check examples/ai_agent_guard.mj
python mirapgl.py test examples/ai_agent_guard.mj

# Execute on the bytecode VM or open the interactive REPL
python mirapgl.py vm examples/ai_agent_guard.mj
python mirapgl.py repl

# Start the local Web Studio IDE
python mirapgl.py server --port 8765

# Run the repository test suite and DRY/ID checks
python test_mirapgl.py
python test_environment.py
python test_v03.py
python mirapgl/dry_check.py
```

## Dual-Environment Deployment: Sandbox → SHA-256 Transport Gate → Live

When deploying scripts written by teammates, automation pipelines, or AI coding agents, you can run them through a local verification gate before they touch production:

```text
[Developer / Chatbot / CI] -> [Bounded Sandbox] -> [SHA-256 Transport Queue] -> [Atomic Live + Rollback]
```

```bash
# 1. Test candidate logic inside a strict step budget
python mirapgl.py sandbox examples/ai_agent_guard.mj --steps 10000

# 2. Queue a SHA-256 verified bundle for review/promotion
python mirapgl.py transport submit examples/ai_agent_guard.mj --author backend-dev --notes "update safety threshold"
python mirapgl.py transport list

# 3. Promote atomically to live, inspect, run, or roll back instantly
python mirapgl.py transport promote
python mirapgl.py live status
python mirapgl.py live run
python mirapgl.py live rollback
```

## Example Program

Below is a small controller (`examples/ai_agent_guard.mj`) for a warehouse robot or edge AI agent that validates sensor clearance with tolerance intervals, protects battery state against corruption, and enforces a hard step/energy budget:

```mj
struct BotConfig:
    service_name: str
    max_speed: m/s = 1.5 m/s
    battery: Wh = 120 Wh

fn check_clearance(distance, min_safe):
    require distance.min >= min_safe, "Obstacle closer than safe stopping distance"
    return true

mission "AI Agent & Edge Bot Safety Controller":
    let cfg = BotConfig(service_name="warehouse-bot-04")

    let lidar_range = 2.4 m +- 0.15 m
    check_clearance(lidar_range, 1.0 m)

    let battery_state = tmr(cfg.battery, "pack_reserve")
    inject_fault(battery_state, 1, -500 Wh)

    budget energy=25 Wh, steps=5000:
        spend(4 Wh)
        link_delay("control_bus", 2 s)
        send f"{cfg.service_name} clearance={lidar_range} battery={read(battery_state)}" -> "control_bus" priority=10, ttl=30 s
        advance_clock(2 s)
        print("Delivered:", receive "control_bus")
        print("TMR auto-heals:", battery_state.healed)
```

## Benchmarks, Audit & Documentation

- **[MiraPGL vs. Python vs. Rust — Comparison & Independent Audit](docs/BENCHMARKS_AND_AUDIT.md)** — Honest feature comparison, strengths, current limitations, and reproducible benchmark runner (`benchmarks/compare_mirapgl_python_rust.py`).
- See [`docs/AUDIT.md`](docs/AUDIT.md) for the comparative self-audit (MiraPGL vs Python vs Rust).
- **[Architecture Reference](docs/ARCHITECTURE.md)** — Full 3-layer system architecture (Frontend, Application Layer, Backend).
- **[Releasing & Packaging Guide](docs/RELEASING.md)** — How releases, native binaries, wheels, `.vsix`, and container packages are built.
- **[Language Reference](MIRAPGL.md)** & **[Cookbook](COOKBOOK.md)** — Detailed syntax guide and practical recipes.
- **[Specification Ledger](docs/instructions.md)** — Append-only functional and UI specification history.

## License

MIT License (`LICENSE`) — Copyright (c) 2026-2027 MiraPGL.

## Code signing policy

Free code signing provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/) *(application submitted; pending review)*.

- **Signed artifacts:** Windows release binaries (mirapgl.exe) built from public source via GitHub Actions in [mirapgl/MiraPGL](https://github.com/mirapgl/MiraPGL).
- **Committers, reviewers & approvers:** Maintainers of the [mirapgl](https://github.com/mirapgl) GitHub organization approve each release signing request manually.
- **Privacy & verification:** The MiraPGL CLI does not collect or transmit user data. Verify downloaded releases against SHA256SUMS.txt on [GitHub Releases](https://github.com/mirapgl/MiraPGL/releases).