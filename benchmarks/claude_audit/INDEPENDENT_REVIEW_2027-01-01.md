# MiraPGL v1.1.0: Independent AI Review

**Date:** 1 January 2027 · **Commit:** `036e36a` · **Reviewer:** Claude (AI), at the author's request

This review was produced by running the code. It is not a third-party security certification.

## Verdict

The language's safety primitives work as tested, all 230 library examples agree across engines, and the release files match their checksums. **It is not yet safe to treat the transport gate or the local server as a security boundary** (F1 to F3), and output is not identical across engines (F5).

| ID | Severity | Finding |
|---|---|---|
| F1 | High | A program that passes the gate can write files when run live |
| F2 | Medium | The local server accepts requests with a foreign `Origin` and `Host` |
| F3 | Medium | `promote()` with no bundle id picks v9 over v10 |
| F4 | Medium | String doubling uses large memory within the step budget |
| F5 | Medium | Native and AOT output differs from the interpreter, including a telemetry SHA-256 |
| F6 | Low | The default benchmark command crashes on a wrong expected value |
| F7 | Low | The bytecode VM is slower than the interpreter |
| F8 | Low | The bundle SHA-256 detects accidental edits, not deliberate tampering |

## Findings

### F1. Gate-approved code runs live without the sandbox (High)

`SandboxRunner` runs with `sandbox_mode=True`, but `EnvironmentManager.run_live` creates `Interpreter(output_fn=sink)` with no sandbox mode and no budget. An alias gets past the static check, and `try` hides the sandbox's refusal:

```
try:
    let w = write_file
    w("written_by_live.txt", "x")
catch e:
    print("blocked")
```

Observed: bundle `PENDING`, promoted, `run_live()` created the file.

```mermaid
flowchart LR
  A[Source with aliased write_file] --> B[Static check: passes]
  B --> C[Sandbox: write refused, catch swallows it]
  C --> D[Promoted]
  D --> E[run_live: no sandbox, file written]
```

**Fix:** run live code with an explicit capability list and budget; make sandbox refusals uncatchable, as `BudgetError` already is.

### F2. Local server does not check who is calling (Medium)

With `Origin: http://evil.example`, `Host: evil.example` and `Content-Type: text/plain`, `/api/simulate` and `/api/transport/submit` both succeeded. `/api/transport/promote` and `/api/live/run` were correctly refused without the admin token.

A web page open in the developer's browser could therefore add bundles to the queue, depending on the browser's local-network protections (tested with `curl` only, not in a browser). The owner's next `transport promote` with no id could then promote one.

**Fix:** reject unexpected `Host` and `Origin` values and require `Content-Type: application/json` on POST.

### F3. Default promotion picks the wrong bundle (Medium)

`_find_queued_path` sorts file names as text, so `mirapgl-v10-…` sorts before `mirapgl-v9-…`. With v1 to v10 queued, `promote()` promoted **v9**.

**Fix:** sort by the numeric version.

### F4. Memory is not bounded by the step budget (Medium)

- 28 string doublings passed the sandbox under the default 10,000 steps, producing a 268,435,456-character string at about 469 MB peak.
- 60 doublings ran the process out of memory.
- `str * int` has a size guard; `str + str` does not.
- From reading the code: the server's native path applies a 5-second timeout but no step budget.

**Fix:** apply the same size limit to concatenation, and set an OS memory limit for sandbox processes.

### F5. Engines do not produce identical output (Medium)

| Example | Interpreter | Native runtime |
|---|---|---|
| `mars_rover.mj` | `3344 N` | `3344.28 N` |
| `mars_descent_visual.mj` | `"alt": 107.0` | `"alt": 107` |
| `mars_edl_flight_computer.mj` | `Telemetry SHA-256: 744dfad1…` | `Telemetry SHA-256: 16040273…` |

JSON key order also differs. Some examples differ only in key order; AOT differs on several too. VM output matched the interpreter on all top-level examples except the error text of `unit_mismatch.mj`.

**Fix:** define one canonical format for quantities, floats and JSON, and add `examples/*.mj` to the parity tests.

### F6. Benchmark crashes by default (Low)

`benchmarks/compare_mirapgl_python_rust.py` expects `56` for `knapsack_n14`. A brute force over all 16,384 subsets gives **50**. Change the expected value and run the full command in CI.

### F7. VM slower than interpreter (Low)

| Workload (ms) | Interpreter | VM | Python | Rust `-O` |
|---|---|---|---|---|
| Loop to 2,000,000 | 7212 | 11035 | 72 | optimised away |
| `fib(27)` | 3475 | 3876 | 16 | 0.44 |

The native runtime took 625 ms and an AOT binary 26 ms on `fib(27)`, both including process start. Interpreter, VM and Python were timed in-process on a shared virtual CPU.

### F8. Integrity is not authenticity (Low)

The expected hash is stored in the same JSON file as the source, so anyone able to edit the file can update both. The author name is self-declared. Sign bundles, or document the gate as a change check only.

## What passed

| Check | Result |
|---|---|
| Unit mismatch, TMR healing, budgets, delayed queues | Worked as documented |
| `try/catch` around an exhausted budget | Not caught (interpreter, VM, native) |
| Direct and aliased `read_file` in sandbox | No read on interpreter, VM, native or AOT |
| 230 examples in `examples/library` | Static check, test, interpreter, VM, native, AOT all pass and agree |
| GitHub CI on `036e36a` | Success |
| v1.1.0 release workflow | Success |
| Release files against `SHA256SUMS.txt` | All six match |
| Linux binary and Python wheel | Installed and ran an example |
| VS Code extension | Syntax and JSON valid, packages to `.vsix` |

## Comparison with Python and Rust

| Capability | MiraPGL | Python | Rust |
|---|---|---|---|
| Physical units | Built in | Library | Crate |
| Non-catchable step budget | Built in | Not built in | Custom |
| Fault-tolerant state (TMR) | Built in | Manual | Manual |
| Compile-time memory safety | Not claimed | No | Yes |
| Library ecosystem | Small | Very large | Large |

Choose MiraPGL for bounded scripts where units and budgets matter, Python for libraries, Rust for performance and compile-time safety.

## Not checked

- Running on Windows or macOS (release files were inspected: a Windows x86-64 executable and a macOS arm64 binary)
- Eclipse and IntelliJ plugin compilation, and any editor UI
- The Windows installer, LSP in an editor, container image
- A full line-by-line code audit or fuzzing
