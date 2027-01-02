# Rust embedding client (Stage 1)

Rust hosts embed the runtime directly through the `rlib` target:

```toml
[dependencies]
mirapgl = { path = "../../mirapgl-rs" }   # library name: mirapgl_native
```

```rust
fn main() {
    let evaluation = mirapgl_native::evaluate("mission \"smoke\":\n    print(40 + 2)\n");
    println!("{:?} in {:.3} ms", evaluation.result, evaluation.elapsed_ms);
}
```

Notes:
- The `rlib` target is produced by the same `cargo build --release` as the
  cdylib/staticlib (see `mirapgl-rs/Cargo.toml`, which declares the lib
  target with `crate-type = ["cdylib", "staticlib", "rlib"]`).
- `evaluate` returns the program's print output as `Result<Vec<String>, String>`
  without touching process stdout. It is sandboxed: no file I/O, no network, and
  at most 1,000,000 steps.
- Each call uses a fresh runtime, so it is safe to call from multiple threads.
