// Thin FFI client for the MiraPGL native C-ABI library (Stage 1).
// All business logic stays in .mj; this class is pure transport plumbing.
//
// Two supported bindings:
//   1. Java 22+ Foreign Function & Memory API (java.lang.foreign) — used here.
//   2. JNA — drop-in alternative if the toolchain predates Java 22.
//
// Build the library first (repo root):
//   cargo build --release --manifest-path native/mirapgl-rs/Cargo.toml
// Then run (JVM flags allow native access on Java 22+):
//   java --enable-native-access=ALL-UNNAMED MirapglNative.java
// or:
//   java -Djava.library.path=native/mirapgl-rs/target/release \
//        --enable-native-access=ALL-UNNAMED MirapglNative.java

import java.lang.foreign.Arena;
import java.lang.foreign.FunctionDescriptor;
import java.lang.foreign.Linker;
import java.lang.foreign.MemorySegment;
import java.lang.foreign.SymbolLookup;
import java.lang.foreign.ValueLayout;
import java.lang.invoke.MethodHandle;
import java.nio.file.Files;
import java.nio.file.Path;

public final class MirapglNative implements AutoCloseable {

    private final Arena arena;
    private final MethodHandle cabiVersion;
    private final MethodHandle version;
    private final MethodHandle evalSource;
    private final MethodHandle freeString;

    public MirapglNative(Path libraryPath) {
        this.arena = Arena.ofConfined();
        Linker linker = Linker.nativeLinker();
        SymbolLookup library = SymbolLookup.libraryLookup(libraryPath, arena);
        SymbolLookup lookup = name -> library.find(name).or(() -> SymbolLookup.loaderLookup().find(name));

        this.cabiVersion = linker.downcallHandle(
                lookup.apply("mirapgl_cabi_version").orElseThrow(),
                FunctionDescriptor.of(ValueLayout.ADDRESS));
        this.version = linker.downcallHandle(
                lookup.apply("mirapgl_version").orElseThrow(),
                FunctionDescriptor.of(ValueLayout.ADDRESS));
        this.evalSource = linker.downcallHandle(
                lookup.apply("mirapgl_eval_source").orElseThrow(),
                FunctionDescriptor.of(ValueLayout.ADDRESS, ValueLayout.ADDRESS));
        this.freeString = linker.downcallHandle(
                lookup.apply("mirapgl_free_string").orElseThrow(),
                FunctionDescriptor.ofVoid(ValueLayout.ADDRESS));
    }

    public String cabiVersion() throws Throwable {
        return readCString((MemorySegment) cabiVersion.invoke());
    }

    public String version() throws Throwable {
        return readCString((MemorySegment) version.invoke());
    }

    /** Evaluate a .mj program in-process; returns the raw JSON status string. */
    public String evalSource(String source) throws Throwable {
        try (Arena argArena = Arena.ofConfined()) {
            MemorySegment arg = argArena.allocateFrom(source);
            MemorySegment result = (MemorySegment) evalSource.invoke(arg);
            if (result.equals(MemorySegment.NULL)) {
                throw new IllegalStateException("eval failed: input was not valid UTF-8");
            }
            String json = readCString(result);
            freeString.invoke(result);
            return json;
        }
    }

    private String readCString(MemorySegment segment) {
        return segment.reinterpret(Long.MAX_VALUE).getString(0);
    }

    @Override
    public void close() {
        arena.close();
    }

    public static void main(String[] args) throws Throwable {
        String override = System.getenv("MIRAPGL_NATIVE_LIB");
        String platform = System.getProperty("os.name", "").toLowerCase();
        String name = platform.contains("win") ? "mirapgl_native.dll"
                : platform.contains("mac") ? "libmirapgl_native.dylib"
                : "libmirapgl_native.so";
        Path library = (override != null && !override.isBlank())
                ? Path.of(override)
                : Path.of("native", "mirapgl-rs", "target", "release", name);
        if (!Files.exists(library)) {
            System.err.println("native library not found: " + library
                    + " — build it with: cargo build --release --manifest-path native/mirapgl-rs/Cargo.toml");
            System.exit(1);
        }
        try (MirapglNative native1 = new MirapglNative(library)) {
            System.out.println("cabi: " + native1.cabiVersion() + " runtime: " + native1.version());
            System.out.println(native1.evalSource("mission \"smoke\":\n    print(40 + 2)\n"));
        }
    }
}
