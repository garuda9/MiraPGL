// Thin FFI client for the MiraPGL native C-ABI library (Stage 1).
// All business logic stays in .mj; this module is pure transport plumbing.
//
// Dependency: `koffi` (npm install koffi) — a maintained FFI module with
// prebuilt binaries. koffi loads C ABI symbols without native compilation.
//
// Build the library first (repo root):
//   cargo build --release --manifest-path native/mirapgl-rs/Cargo.toml
// Artifact: native/mirapgl-rs/target/release/{mirapgl_native.dll,.so,.dylib}

"use strict";

const path = require("path");
const fs = require("fs");

let koffi;
try {
  koffi = require("koffi");
} catch (err) {
  koffi = null;
}

const REPO_ROOT = path.resolve(__dirname, "..", "..", "..");
const RELEASE_DIR = path.join(REPO_ROOT, "native", "mirapgl-rs", "target", "release");

function defaultLibraryPath() {
  const override = process.env.MIRAPGL_NATIVE_LIB;
  if (override) return override;
  const candidates = {
    win32: "mirapgl_native.dll",
    darwin: "libmirapgl_native.dylib",
  };
  const name = candidates[process.platform] || "libmirapgl_native.so";
  const local = path.join(RELEASE_DIR, name);
  if (fs.existsSync(local)) return local;
  return name; // fall back to the system loader search path
}

class MirapglNative {
  constructor(libraryPath) {
    if (!koffi) {
      throw new Error("koffi is required for in-process FFI: npm install koffi");
    }
    const lib = koffi.load(libraryPath || defaultLibraryPath());
    this._lib = lib;
    this._cabiVersion = lib.func("const char *mirapgl_cabi_version()");
    this._version = lib.func("const char *mirapgl_version()");
    // Returned as a raw pointer so it can be released after decoding.
    this._eval = lib.func("void *mirapgl_eval_source(const char *source)");
    this._free = lib.func("void mirapgl_free_string(void *ptr)");
  }

  get cabiVersion() {
    return this._cabiVersion();
  }

  get version() {
    return this._version();
  }

  // Evaluate a .mj program in-process; returns the parsed JSON status object.
  evalSource(source) {
    if (source.includes("\0")) throw new Error("source must not contain NUL characters");
    const ptr = this._eval(source);
    if (!ptr) throw new Error("eval failed: input was not valid UTF-8");
    try {
      return JSON.parse(koffi.decode(ptr, "char", -1));
    } finally {
      this._free(ptr);
    }
  }
}

module.exports = { MirapglNative, defaultLibraryPath };

if (require.main === module) {
  const native = new MirapglNative();
  console.log(JSON.stringify({ cabi_version: native.cabiVersion, version: native.version }));
  console.log(JSON.stringify(native.evalSource("print(40 + 2)")));
}
