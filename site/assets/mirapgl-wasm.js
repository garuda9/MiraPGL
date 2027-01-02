// MiraPGL in-browser runtime loader (Stage 3 — Option 1).
//
// Thin JS wrapper around the wasm-pack output of native/mirapgl-wasm:
//   cd native/mirapgl-wasm && wasm-pack build --target web \
//       --out-dir ../../site/assets/wasm-pkg --out-name mirapgl_wasm
//
// Contract:
//   - `loadMirapglWasm()` resolves to { ok: true, eval, version } when the
//     wasm module is present, or { ok: false, reason } with a friendly
//     build instruction when it is not — the Playground UI degrades cleanly
//     instead of breaking the page.
//   - `eval` mirrors the native daemon contract and returns the parsed JSON
//     status: { passed, elapsed_ms, output[] } or { passed: false, error }.

let cached = undefined;

async function loadMirapglWasm() {
  if (cached !== undefined) return cached;
  try {
    const mod = await import("./wasm-pkg/mirapgl_wasm.js");
    await mod.default(); // instantiate the .wasm
    cached = {
      ok: true,
      version: mod.mirapgl_wasm_version(),
      eval: (source) => JSON.parse(mod.mirapgl_wasm_eval(source)),
    };
  } catch (err) {
    cached = {
      ok: false,
      reason:
        "In-browser runtime not built on this machine. Build it with: " +
        "cd native/mirapgl-wasm && wasm-pack build --target web " +
        "--out-dir ../../site/assets/wasm-pkg --out-name mirapgl_wasm",
      detail: String(err && err.message ? err.message : err),
    };
  }
  return cached;
}

if (typeof window !== "undefined") {
  window.MirapglWasm = { loadMirapglWasm };
}
if (typeof module !== "undefined" && module.exports) {
  module.exports = { loadMirapglWasm };
}
