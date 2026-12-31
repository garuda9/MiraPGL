# Changelog

All notable changes to **MiraPGL** are documented in this file.
For the authoritative, append-only functional and UI specification history, see `docs/instructions.md`.

## [1.0.0] - 2026-12-31

### Added
- Complete MiraPGL `1.0.0` toolchain across all 16 components in `spec/versions.json` (`myrapgl-lang`, `interpreter`, `vm`, `safety`, `env-transport`, `rust-backend`, `pkg`, `scaffold`, `ffi`, `stdlib`, `fmt`, `vscode-ext`, `sim-server`, `native-bin`, `dry-check`, `selfhost`).
- Standardized `.mj` as the sole source file extension (`docs/instructions.md` V3).
- Standardized brand, repository (`https://github.com/garuda9/MiraPGL`), CI workflow display name (`MiraPGL CI`), VS Code extension metadata, and demo media assets (`examples/ai_village_mirapgl*.mp4`) in commit `3302233` (`docs/instructions.md` V4).
- Added `docs/ARCHITECTURE.md`, `docs/RELEASING.md`, `CHANGELOG.md`, and `.github/workflows/release.yml` for automated multi-platform GitHub Releases.

### Fixed
- Resolved Rust borrow-checker error `E0503` in `native/myrapgl-rs/src/main.rs:386` (`read_fstring`) in commit `aa50a11`, bringing `MiraPGL CI` to 100% GREEN (`3302233`, 42s).
