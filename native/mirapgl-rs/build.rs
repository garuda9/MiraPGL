// Zero-dependency Cargo build script (Single Source of Truth: ../../spec/)
// Generates $OUT_DIR/generated_spec.rs from spec/units.json (5D: L, T, M, K, I)
// and spec/versions.json so Rust and Python never drift out of sync.

use std::env;
use std::fs;
use std::path::Path;

fn extract_json_str(text: &str, key: &str) -> String {
    let needle = format!("\"{}\":", key);
    if let Some(pos) = text.find(&needle) {
        let rest = &text[pos + needle.len()..];
        let trimmed = rest.trim_start();
        if trimmed.starts_with('"') {
            let inner = &trimmed[1..];
            if let Some(end) = inner.find('"') {
                return inner[..end].to_string();
            }
        }
    }
    "0.0.0".to_string()
}

fn extract_section<'a>(text: &'a str, key: &str) -> &'a str {
    let needle = format!("\"{}\":", key);
    let start = text.find(&needle).unwrap() + needle.len();
    let rest = &text[start..];
    let brace_open = rest.find('{').unwrap();
    let bytes = rest.as_bytes();
    let mut depth = 0i32;
    let mut in_str = false;
    let mut escaped = false;
    for i in brace_open..bytes.len() {
        let b = bytes[i];
        if in_str {
            if escaped {
                escaped = false;
            } else if b == b'\\' {
                escaped = true;
            } else if b == b'"' {
                in_str = false;
            }
            continue;
        }
        if b == b'"' {
            in_str = true;
        } else if b == b'{' {
            depth += 1;
        } else if b == b'}' {
            depth -= 1;
            if depth == 0 {
                return &rest[brace_open + 1..i];
            }
        }
    }
    ""
}

fn format_float_lit(raw: &str) -> String {
    let s = raw.trim();
    if s.contains('.') || s.contains('e') || s.contains('E') {
        s.to_string()
    } else {
        format!("{}.0", s)
    }
}

fn main() {
    let manifest_dir = env::var("CARGO_MANIFEST_DIR").unwrap();
    let spec_dir = Path::new(&manifest_dir).join("..").join("..").join("spec");
    let versions_path = spec_dir.join("versions.json");
    let units_path = spec_dir.join("units.json");

    println!("cargo:rerun-if-changed={}", versions_path.display());
    println!("cargo:rerun-if-changed={}", units_path.display());

    let versions_txt = fs::read_to_string(&versions_path)
        .expect("Failed to read ../../spec/versions.json");
    let units_txt = fs::read_to_string(&units_path)
        .expect("Failed to read ../../spec/units.json");

    let mirapgl_ver = extract_json_str(&versions_txt, "mirapgl-lang");
    let native_ver = extract_json_str(&versions_txt, "native-bin");

    let mut out = String::new();
    out.push_str("// AUTO-GENERATED FROM spec/versions.json & spec/units.json BY build.rs\n");
    out.push_str("// DO NOT EDIT MANUALLY.\n\n");
    out.push_str(&format!("pub const GENERATED_MIRAPGL_VERSION: &str = \"{}\";\n", mirapgl_ver));
    out.push_str(&format!("pub const GENERATED_NATIVE_VERSION: &str = \"{}\";\n", native_ver));
    out.push_str(&format!("pub const GENERATED_NATIVE_VERSION_CSTR: &str = \"mirapgl-native-{}\\0\";\n\n", native_ver));

    // Generate canonical_unit()
    out.push_str("fn canonical_unit(name: &str) -> &str {\n    match name {\n");
    let aliases_sec = extract_section(&units_txt, "aliases");
    for part in aliases_sec.split(',') {
        let p = part.trim();
        if p.is_empty() { continue; }
        let mut kv = p.splitn(2, ':');
        let k = kv.next().unwrap().trim().trim_matches('"');
        let v = kv.next().unwrap().trim().trim_matches('"');
        out.push_str(&format!("        \"{}\" => \"{}\",\n", k, v));
    }
    out.push_str("        other => other,\n    }\n}\n\n");

    // Generate unit_def() for 5D Dim = [i32; 5]
    out.push_str("fn unit_def(name: &str) -> Option<(f64, Dim, f64)> {\n    match canonical_unit(name) {\n");
    let units_sec = extract_section(&units_txt, "units");
    for line in units_sec.lines() {
        let l = line.trim().trim_end_matches(',');
        if !l.starts_with('"') { continue; }
        let colon = l.find(':').unwrap();
        let u = l[..colon].trim().trim_matches('"');
        let arr = l[colon + 1..].trim();
        let arr = arr.trim_start_matches('[').trim_end_matches(']');
        let inner_open = arr.find('[').unwrap();
        let inner_close = arr.find(']').unwrap();
        let scale = arr[..inner_open].trim().trim_end_matches(',').trim();
        let raw_dims = &arr[inner_open + 1..inner_close];
        let mut dim_parts: Vec<String> = raw_dims.split(',').map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).collect();
        while dim_parts.len() < 5 {
            dim_parts.push("0".to_string());
        }
        let dims = dim_parts[..5].join(", ");
        let offset = arr[inner_close + 1..].trim().trim_start_matches(',').trim();
        let scale_f = format_float_lit(scale);
        let offset_f = format_float_lit(offset);
        out.push_str(&format!("        \"{}\" => Some(({}, [{}], {})),\n", u, scale_f, dims, offset_f));
    }
    out.push_str("        _ => None,\n    }\n}\n");

    let out_dir = env::var("OUT_DIR").unwrap();
    let dest = Path::new(&out_dir).join("generated_spec.rs");
    fs::write(&dest, out).expect("Failed to write generated_spec.rs");
}
