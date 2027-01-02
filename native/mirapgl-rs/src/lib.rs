// Library entry point: the engine lives in main.rs so the standalone binary
// stays a single file. The CLI half of that file is unused here.
#[allow(dead_code)]
#[path = "main.rs"]
mod engine;

pub use engine::*;
