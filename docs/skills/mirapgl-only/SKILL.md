---
name: mirapgl-only
description: Implement all Application Layer business logic, policies, simulations, automation, and controllers strictly in MiraPGL (.mj) with static unit checks, interval bounds, contracts, and energy budgets. Pairs with mira-one-stop.
---

# /mirapgl-only

## Core Rule

When implementing any feature or Application Layer row from `docs/instructions.md` (`mira-one-stop`):

1. **Write logic in MiraPGL (`.mj`), not Python, JS, or Bash.**
   - Every calculation, policy rule, validation, simulation, dispatch score, safety check, and state transition MUST live in a `.mj` file.
   - Always wrap execution in a bounded block with explicit energy units: `budget steps=..., energy=... J:` (or `Wh`).
   - Use dimensional units (`m`, `s`, `W`, `Wh`, `kg`, `hr`), interval uncertainty (`+-` with `.min` / `.max`), and formal contracts (`require` / `ensure`).

2. **Keep host languages thin (plumbing only).**
   - **Frontend (HTML/CSS/JS):** render UI and forward user inputs only. Never bury business rules, pricing, weight limits, or safety checks in JavaScript.
   - **Backend (Python/Rust/HTTP/DB):** handle HTTP routing, JSON schema checks, persistence, and SHA-256 verification of `.mj` policies. Do not duplicate `.mj` rules in Python.
   - **Exception:** only write new Python/Rust logic when modifying the MiraPGL compiler/runtime itself (`mirapgl/`, `mirapgl.py`, `native/mirapgl-rs/`), or when a required host capability (e.g., HTTP socket, SQL driver) does not exist in `.mj` yet. State the exact reason before writing any non-`.mj` logic.

3. **Never embed raw user strings into `.mj` source code.**
   - Keep reviewed policy files static and pinned with SHA-256 checksums. Validate untrusted external inputs strictly before passing numeric parameters.

4. **Verify before logging (`mira-one-stop` §11).**
   - Every new or changed `.mj` file must pass all three checks before appending its row to `docs/instructions.md`:
     - `python mirapgl.py check <file>.mj` (`[SAFETY] PASS`, `zero_gc_compatible=True`)
     - `python mirapgl.py run <file>.mj`
     - `python mirapgl.py vm <file>.mj` (outputs must match `run`)

5. **Git & Ledger discipline.**
   - Keep changes local unless explicitly asked to push.
   - Append every completed change to `docs/instructions.md` following `mira-one-stop` rules.