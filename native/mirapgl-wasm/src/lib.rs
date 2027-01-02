// MiraPGL Browser Runtime: mirapgl-rs compiled to wasm32-unknown-unknown.
//
// Links the same engine as the native CLI and daemon, so in-browser results
// match the native backend. Exposes a minimal wasm-bindgen surface:
//
//   mirapgl_wasm_version() -> String
//   mirapgl_wasm_eval(source: String) -> String   // JSON status, captured output
//
// File I/O and network builtins are unavailable and programs are step-bounded;
// either limit yields an error in the JSON status.
//
// Build (requires the Rust toolchain + wasm-pack, not bundled):
//   cd native/mirapgl-wasm
//   wasm-pack build --target web --out-dir ../../site/assets/wasm-pkg --out-name mirapgl_wasm
// site/assets/mirapgl-wasm.js loads that output, with a "not built" fallback.

use wasm_bindgen::prelude::*;

#[wasm_bindgen]
pub fn mirapgl_wasm_version() -> String {
    format!("mirapgl-wasm-{}", mirapgl_native::GENERATED_NATIVE_VERSION)
}

/// Evaluate a .mj program in the browser. Returns a JSON status object:
///   {"passed":true,"elapsed_ms":...,"output":["...",...]}
///   {"passed":false,"elapsed_ms":...,"error":"..."}
#[wasm_bindgen]
pub fn mirapgl_wasm_eval(source: String) -> String {
    let started = date_now();
    let mut evaluation = mirapgl_native::evaluate(&source);
    evaluation.elapsed_ms = date_now() - started;
    evaluation.to_json()
}

#[wasm_bindgen]
extern "C" {
    #[wasm_bindgen(js_namespace = Date, js_name = now)]
    fn date_now() -> f64;
}
