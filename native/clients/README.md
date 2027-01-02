# MiraPGL Native Clients (Stage 1 — C-ABI & Daemon)

`native/mirapgl-rs/` exposes MiraPGL as:

1. **CLI** — `mirapgl <file.mj>`, `mirapgl serve --host H --port P`, `mirapgl repl`.
2. **C-ABI shared library** — `cdylib`/`staticlib` targets callable from
   Python, Node, Go, Java, Rust, and any FFI-capable host.
3. **JSON daemon** — `mirapgl serve` with:
   - `GET  /health` → `{"status":"ok","version":"..."}`
   - `POST /v1/evaluate` → body `{"source": "...", "req": <JSON>?}`; the daemon
     binds `req` as the variable `__req` (it is never spliced into source), runs
     the program with captured output, and returns
     `{"passed":true,"elapsed_ms":...,"output":[...]}` (or a structured error).
   - `GET  /metrics` → Prometheus text exposition (`mirapgl_requests_total`,
     `mirapgl_evaluations_total`, `mirapgl_evaluation_failures_total`,
     `mirapgl_evaluate_latency_ms` histogram).
   - One structured JSON audit line per request on stdout — timestamps and
     sizes only, never request payload content (I23 privacy_hygiene).

## Build

Requires the Rust toolchain (`cargo`/`rustc` — not bundled):

```
cargo build --release --manifest-path native/mirapgl-rs/Cargo.toml
```

Artifacts (`native/mirapgl-rs/target/release/`):

| Platform | Shared library | CLI binary |
|---|---|---|
| Windows | `mirapgl_native.dll` | `mirapgl.exe` |
| Linux | `libmirapgl_native.so` | `mirapgl` |
| macOS | `libmirapgl_native.dylib` | `mirapgl` |

The library and CLI compile from the same source tree; `Cargo.toml` declares
the lib target (`cdylib`, `staticlib`, `rlib`) alongside the bin target.

## C-ABI contract

```c
const char* mirapgl_cabi_version(void);              // "mirapgl-cabi-1"
const char* mirapgl_version(void);                   // "mirapgl-native-1.0.0"
char*       mirapgl_eval_source(const char* source); // JSON status, caller frees
void        mirapgl_free_string(char* ptr);
```

- All strings are UTF-8; returned buffers are owned by the caller and must be
  released with `mirapgl_free_string`.
- Each evaluation creates a fresh `Runtime` — calls are independent and safe
  from multiple threads.
- File I/O is disabled on the library surface (sandbox); the daemon likewise
  evaluates with `allow_file_io = false`.

## Clients

| Language | Client | Binding |
|---|---|---|
| Python | `clients/python/mirapgl_native.py` | ctypes (stdlib) |
| Node.js | `clients/node/mirapgl_native.js` | koffi (`npm install koffi`) |
| Go | `clients/go/mirapgl_native.go` | cgo |
| Java | `clients/java/MirapglNative.java` | Foreign Function & Memory API (Java 22+) |
| Rust | `clients/rust/README.md` | direct rlib link |

All clients are thin transport plumbing — business logic stays in `.mj`.
Every client degrades with an explicit "library not found / not built"
message when the Rust toolchain has not produced the artifact on this machine.

## Daemon quick check

```
mirapgl serve --port 8081 &
curl -s http://127.0.0.1:8081/health
curl -s -X POST http://127.0.0.1:8081/v1/evaluate \
     -H "Content-Type: application/json" \
     -d '{"source":"mission \"t\":\n    print(6 * 7)\n"}'
curl -s http://127.0.0.1:8081/metrics | head
```

## Limits

- The C-ABI, daemon and wasm surfaces disable file I/O and network builtins and
  stop a program after 1,000,000 steps. Steps bound work, not memory: run the
  daemon under an operating-system memory limit for untrusted programs.
- The daemon has no authentication or TLS and binds to 127.0.0.1 by default. Put
  a reverse proxy in front of it before exposing it. Request bodies are limited
  to 64 KiB and concurrent connections to 64.
- `http_get`, `http_post`, `redis_command` and `pg_query` are experimental,
  native-CLI-only builtins behind `MIRAPGL_ALLOW_NET=1`. They have no TLS, and
  PostgreSQL supports only trust and cleartext password authentication.

## Verification status

`tests/test_native_runtime.py` exercises the CLI, daemon, Python client and
network builtins against a built binary (CI runs it after `cargo build`). The
Go and Java clients have not been executed in CI.
