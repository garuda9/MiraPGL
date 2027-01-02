// MiraPGL Native C-ABI
// Stable C ABI exports so Python (ctypes), Node (koffi), Go (cgo), Java (FFM),
// Rust, and any FFI-capable host can embed the runtime in-process. All strings
// are UTF-8; the caller owns buffers returned by `mirapgl_eval_source` and must
// release them with `mirapgl_free_string`.
//
// Thread safety: every eval creates a fresh Runtime; calls are independent
// and safe from multiple threads. File I/O and network builtins are disabled,
// and every evaluation is step-bounded (see SANDBOX_MAX_STEPS in main.rs).

use std::ffi::{c_char, CStr, CString};

use super::evaluate_sandboxed;

/// Return the C-ABI contract version (independent of the runtime version).
/// The returned pointer is static and must not be freed.
#[no_mangle]
pub extern "C" fn mirapgl_cabi_version() -> *const c_char {
    "mirapgl-cabi-1\0".as_ptr() as *const c_char
}

/// Return the runtime version string (`native-bin` in spec/versions.json).
/// The returned pointer is static and must not be freed.
#[no_mangle]
pub extern "C" fn mirapgl_version() -> *const c_char {
    super::GENERATED_NATIVE_VERSION_CSTR.as_ptr() as *const c_char
}

/// Evaluate a MiraPGL source program.
///
/// Returns a heap-allocated JSON string the caller must free with
/// `mirapgl_free_string`:
///   success: {"passed":true,"elapsed_ms":<f64>,"output":["...", ...]}
///   failure: {"passed":false,"elapsed_ms":<f64>,"error":"..."}
/// A NULL return signals the input was NULL or not valid UTF-8.
///
/// # Safety
/// `source` must be a valid NUL-terminated C string or NULL.
#[no_mangle]
pub unsafe extern "C" fn mirapgl_eval_source(source: *const c_char) -> *mut c_char {
    if source.is_null() {
        return std::ptr::null_mut();
    }
    let source_str = match CStr::from_ptr(source).to_str() {
        Ok(s) => s,
        Err(_) => return std::ptr::null_mut(),
    };
    // json_escape encodes control characters, so the JSON never contains NUL.
    match CString::new(evaluate_sandboxed(source_str, None).to_json()) {
        Ok(c) => c.into_raw(),
        Err(_) => std::ptr::null_mut(),
    }
}

/// Free a string previously returned by `mirapgl_eval_source`.
///
/// # Safety
/// `ptr` must be a pointer returned by `mirapgl_eval_source` (or NULL), and
/// must not be used or freed again afterwards.
#[no_mangle]
pub unsafe extern "C" fn mirapgl_free_string(ptr: *mut c_char) {
    if !ptr.is_null() {
        drop(CString::from_raw(ptr));
    }
}
