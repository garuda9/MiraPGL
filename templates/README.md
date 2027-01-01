# MiraPGL Deployable Templates

Starter projects you can copy, customize, and verify immediately with `mirapgl check`, `mirapgl run`, `mirapgl vm`, and `mirapgl sandbox`.

| Template | Purpose | Key Primitives Used |
| :--- | :--- | :--- |
| `ai-agent-guard/` | Bounded AI agent action policy | `budget steps/energy`, `require`/`ensure`, `test` |
| `robotics-controller/` | Safe sensor & actuator step loop | Dimensional units (`m`, `s`), `+-` interval uncertainty, `tmr()` |
| `sim-starter/` | Resource-constrained mission sim | Energy budgets (`Wh`), contracts, deterministic step budget |

## Quick Run (from repo root)
    python mirapgl.py check templates/ai-agent-guard/main.mj
    python mirapgl.py run templates/ai-agent-guard/main.mj
    python mirapgl.py sandbox templates/ai-agent-guard/main.mj --steps 5000