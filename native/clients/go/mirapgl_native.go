// Command mirapgl_native is a thin cgo client for the MiraPGL native C-ABI
// library (Stage 1). All business logic stays in .mj; this file is pure
// transport plumbing.
//
// Build the library first (repo root):
//	cargo build --release --manifest-path native/mirapgl-rs/Cargo.toml
//
// Build/run this client (requires CGO and the shared library on the loader
// path at run time, e.g. LD_LIBRARY_PATH=native/mirapgl-rs/target/release):
//	cd native/clients/go && go run mirapgl_native.go
package main

/*
#cgo LDFLAGS: -L${SRCDIR}/../../mirapgl-rs/target/release -lmirapgl_native
#include <stdlib.h>
typedef char mirapgl_char;
extern const mirapgl_char* mirapgl_cabi_version(void);
extern const mirapgl_char* mirapgl_version(void);
extern mirapgl_char* mirapgl_eval_source(const mirapgl_char* source);
extern void mirapgl_free_string(mirapgl_char* ptr);
*/
import "C"
import (
	"encoding/json"
	"fmt"
	"unsafe"
)

// EvalResult mirrors the JSON status returned by mirapgl_eval_source.
type EvalResult struct {
	Passed    bool     `json:"passed"`
	ElapsedMS float64  `json:"elapsed_ms"`
	Output    []string `json:"output"`
	Error     string   `json:"error"`
}

func CABIVersion() string {
	return C.GoString(C.mirapgl_cabi_version())
}

func Version() string {
	return C.GoString(C.mirapgl_version())
}

// EvalSource evaluates a .mj program in-process via the native C-ABI.
func EvalSource(source string) (EvalResult, error) {
	cSource := C.CString(source)
	defer C.free(unsafe.Pointer(cSource))
	cResult := C.mirapgl_eval_source(cSource)
	if cResult == nil {
		return EvalResult{}, fmt.Errorf("eval failed: input was not valid UTF-8")
	}
	defer C.mirapgl_free_string(cResult)
	var result EvalResult
	if err := json.Unmarshal([]byte(C.GoString(cResult)), &result); err != nil {
		return EvalResult{}, err
	}
	return result, nil
}

func main() {
	fmt.Println("cabi:", CABIVersion(), "runtime:", Version())
	result, err := EvalSource("mission \"smoke\":\n    print(40 + 2)\n")
	if err != nil {
		fmt.Println("error:", err)
		return
	}
	encoded, _ := json.Marshal(result)
	fmt.Println(string(encoded))
}
