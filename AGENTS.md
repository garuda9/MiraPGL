# Agent Instructions — MiraPGL Repository

1. **Specification ledger (`mira-one-stop`):** Before modifying anything, read `docs/instructions.md`. After completing a verified change, append rows strictly following `docs/skills/mirapgl-only/SKILL.md` and `mira-one-stop` rules.
2. **MiraPGL-only implementation (`mirapgl-only`):** Write all new Application Layer logic, policies, simulations, and controllers in `.mj` (verified with `mirapgl.py check`, `run`, and `vm`). Use Python/Rust/JS strictly for thin host plumbing or compiler/runtime work inside `mirapgl/` and `native/mirapgl-rs/`.
3. **Safety checks required:** Every `.mj` file must include explicit units, contracts (`require`/`ensure`), and a `budget steps=..., energy=... J:` block, and pass `[SAFETY] PASS` with `zero_gc_compatible=True`.
4. **Local first:** Never run `git push` unless explicitly asked.