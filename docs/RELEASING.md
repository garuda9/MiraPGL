# Releasing & Packaging MiraPGL

This guide covers building, verifying, and publishing official **MiraPGL** releases across GitHub Releases, Python packaging (wheel/sdist), native Rust binaries, and the VS Code extension (`.vsix`).

---

## 1. Pre-Release Checklist

1. **Resolve Repository Naming Alignment**
   - Confirm whether the GitHub repository slug is `garuda9/MiraPGL` (matching `docs/instructions.md` V4 `E04`) or `garuda9/MyraPGL` (shown in CI Run `53001797981`).
   - Update `.github/workflows/*.yml` badge/workflow names so CI and docs match.
2. **Verify All Checks Locally**
   ```bash
   python3 -m unittest test_myrapgl.py test_environment.py test_v03.py
   python3 myrapgl/dry_check.py
   cd native/myrapgl-rs && cargo build --release
   ./target/release/myrapgl version --json
   ./target/release/myrapgl run ../../examples/calculator.mj
   ./target/release/myrapgl run ../../examples/mars_edl_flight_computer.mj
   ```
3. **Sync Versions**
   - Verify `spec/versions.json`, `pyproject.toml`, `native/myrapgl-rs/Cargo.toml`, and `editors/vscode/package.json` reflect the release version (e.g., `0.3.0` or your chosen tag).
   - Update `CHANGELOG.md` with the release date and verified changes.

---

## 2. Automated GitHub Release (Recommended)

Once `.github/workflows/release.yml` is committed to the repository, pushing a semantic version tag triggers a full multi-platform release build:

```bash
git tag -a v0.3.0 -m "MiraPGL v0.3.0"
git push origin v0.3.0
```

The workflow automatically:
1. Runs Python 3.11 test suites (`test_myrapgl.py`, `test_environment.py`, `test_v03.py`) and `myrapgl/dry_check.py`.
2. Builds the Python wheel & sdist (`dist/*.whl`, `dist/*.tar.gz`).
3. Builds standalone native Rust binaries (`native/myrapgl-rs`) for Linux (`x86_64`), macOS (`aarch64`/`x86_64`), and Windows (`x86_64`).
4. Packages the VS Code extension (`editors/vscode/*.vsix`).
5. Computes `SHA256SUMS.txt` and publishes a GitHub Release with all artifacts attached.

---

## 3. Manual Packaging Commands

### Python Package (Wheel / PyPI)
```bash
python3 -m pip install --upgrade build twine
python3 -m build
python3 -m twine check dist/*
# Optional publish to PyPI:
# python3 -m twine upload dist/*
```

### Native Rust Standalone Binary
```bash
cd native/myrapgl-rs
cargo build --release
```

### VS Code Extension (`.vsix`)
```bash
cd editors/vscode
npx @vscode/vsce package
# Output: mirapgl-1.0.0.vsix (install via: code --install-extension mirapgl-1.0.0.vsix)
```

### Manual GitHub Release via GitHub CLI (`gh`)
```bash
gh release create v0.3.0 \
  dist/* \
  editors/vscode/*.vsix \
  native/myrapgl-rs/target/release/myrapgl \
  --title "MiraPGL v0.3.0" \
  --notes-file CHANGELOG.md
```
