# Contributing to MiraPGL

## Required Checks Before Any PR
```bash
python3 test_mirapgl.py
python3 test_environment.py
python3 test_v03.py
python3 mirapgl/dry_check.py
python3 mirapgl/build_registry.py
```

## Rules
1. Never duplicate version numbers or unit definitions outside `spec/versions.json` and `spec/units.json`.
2. Every new keyword, operator, builtin, unit, CLI command, API route, or UI control must have a unique ID in `spec/registry.json`.
3. Never reuse a retired ID.
4. Keep `native/mirapgl-rs/` free of external crate dependencies and zero compiler warnings.
