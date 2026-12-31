#!/usr/bin/env bash
set -euo pipefail

echo "[1/4] Checking Rust compiler (rustc/cargo)..."
if ! command -v cargo >/dev/null 2>&1; then
    sudo apt-get update -y
    sudo apt-get install -y rustc cargo build-essential
fi
rustc --version
cargo --version

echo "[2/4] Building standalone zero-Python MiraPGL binary (release)..."
cd "$(dirname "$0")"
cargo build --release

echo "[3/4] Installing binary to /usr/local/bin/mirapgl..."
sudo cp target/release/mirapgl /usr/local/bin/mirapgl
sudo chmod +x /usr/local/bin/mirapgl

echo "[4/4] Verifying standalone binary (zero Python!)..."
mirapgl version
mirapgl ../../examples/mars_rover.mj
echo "DONE! MiraPGL is now a standalone native binary at /usr/local/bin/mirapgl"
