// MiraPGL Native JSON Daemon
// Zero external crates: HTTP/1.1 over std::net::TcpListener, one thread per
// connection (bounded by MAX_CONNECTIONS). Endpoints:
//   GET  /health        -> {"status":"ok","version":...}
//   POST /v1/evaluate   -> {"source": "...", "req": <any JSON>?} evaluates the
//                          program with captured output. `req` is bound as the
//                          variable `__req`; it is never spliced into source.
//   GET  /metrics       -> Prometheus text exposition (requests, latency histogram)
// Evaluations are sandboxed: no file I/O, no network, bounded steps.
// Audit log: one structured JSON line per evaluation on stdout (request data
// is never echoed, honoring I23 privacy_hygiene).

use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::Duration;

use super::{evaluate_sandboxed, json_decode, json_escape, utc_now_iso, Val, GENERATED_NATIVE_VERSION};

const MAX_HEADER_BYTES: usize = 16 * 1024;
const MAX_BODY_BYTES: usize = 64 * 1024;
const MAX_CONNECTIONS: usize = 64;
const SOCKET_TIMEOUT: Duration = Duration::from_secs(10);

// Fixed Prometheus histogram buckets in milliseconds.
const LATENCY_BUCKETS_MS: [f64; 8] = [0.5, 1.0, 2.5, 5.0, 10.0, 25.0, 50.0, 100.0];

#[derive(Default)]
struct Metrics {
    requests_total: AtomicU64,
    evaluate_total: AtomicU64,
    evaluate_failed: AtomicU64,
    hist_counts: [AtomicU64; 8],
    hist_overflow: AtomicU64,
    hist_sum_us: AtomicU64,
    active: AtomicUsize,
}

impl Metrics {
    fn observe_latency(&self, ms: f64) {
        let slot = LATENCY_BUCKETS_MS.iter().position(|bound| ms <= *bound);
        slot.map_or(&self.hist_overflow, |idx| &self.hist_counts[idx]).fetch_add(1, Ordering::Relaxed);
        self.hist_sum_us.fetch_add((ms * 1000.0) as u64, Ordering::Relaxed);
    }

    fn render_prometheus(&self) -> String {
        let mut out = String::new();
        for (name, help, counter) in [
            ("mirapgl_requests_total", "Total HTTP requests served.", &self.requests_total),
            ("mirapgl_evaluations_total", "Total /v1/evaluate calls.", &self.evaluate_total),
            ("mirapgl_evaluation_failures_total", "Evaluate calls that were rejected or returned program errors.", &self.evaluate_failed),
        ] {
            out.push_str(&format!(
                "# HELP {n} {h}\n# TYPE {n} counter\n{n} {v}\n",
                n = name, h = help, v = counter.load(Ordering::Relaxed)
            ));
        }
        out.push_str("# HELP mirapgl_evaluate_latency_ms Evaluate latency distribution (cumulative buckets).\n");
        out.push_str("# TYPE mirapgl_evaluate_latency_ms histogram\n");
        let mut cumulative = 0u64;
        for (idx, bound) in LATENCY_BUCKETS_MS.iter().enumerate() {
            cumulative += self.hist_counts[idx].load(Ordering::Relaxed);
            out.push_str(&format!("mirapgl_evaluate_latency_ms_bucket{{le=\"{}\"}} {}\n", bound, cumulative));
        }
        cumulative += self.hist_overflow.load(Ordering::Relaxed);
        out.push_str(&format!("mirapgl_evaluate_latency_ms_bucket{{le=\"+Inf\"}} {}\n", cumulative));
        out.push_str(&format!(
            "mirapgl_evaluate_latency_ms_sum {}\n",
            self.hist_sum_us.load(Ordering::Relaxed) as f64 / 1000.0
        ));
        out.push_str(&format!("mirapgl_evaluate_latency_ms_count {}\n", cumulative));
        out
    }
}

struct Response {
    status: u16,
    content_type: &'static str,
    body: String,
}

impl Response {
    fn json(status: u16, body: impl Into<String>) -> Self {
        Response { status, content_type: "application/json", body: body.into() }
    }
    fn error(status: u16, code: &str, message: &str) -> Self {
        Self::json(status, format!("{{\"error_code\":{},\"message\":{}}}", json_escape(code), json_escape(message)))
    }
    fn send(&self, stream: &mut TcpStream) {
        let reason = match self.status {
            200 => "OK",
            400 => "Bad Request",
            404 => "Not Found",
            405 => "Method Not Allowed",
            413 => "Payload Too Large",
            422 => "Unprocessable Entity",
            503 => "Service Unavailable",
            _ => "Internal Server Error",
        };
        let head = format!(
            "HTTP/1.1 {} {}\r\nContent-Type: {}\r\nContent-Length: {}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n",
            self.status, reason, self.content_type, self.body.len()
        );
        let _ = stream.write_all(head.as_bytes());
        let _ = stream.write_all(self.body.as_bytes());
        let _ = stream.flush();
    }
}

fn read_request(stream: &mut TcpStream) -> Result<(String, String, Vec<u8>), Response> {
    let bad = |message: &str| Response::error(400, "BAD_REQUEST", message);
    let mut buf: Vec<u8> = Vec::new();
    let mut chunk = [0u8; 4096];
    let header_end = loop {
        if let Some(pos) = buf.windows(4).position(|w| w == b"\r\n\r\n") {
            break pos + 4;
        }
        if buf.len() > MAX_HEADER_BYTES {
            return Err(bad("Request headers too large"));
        }
        match stream.read(&mut chunk) {
            Ok(n) if n > 0 => buf.extend_from_slice(&chunk[..n]),
            _ => return Err(bad("Incomplete request")),
        }
    };
    let header_text = String::from_utf8_lossy(&buf[..header_end]).to_string();
    let mut lines = header_text.split("\r\n");
    let mut parts = lines.next().unwrap_or("").split_whitespace();
    let (method, path) = match (parts.next(), parts.next()) {
        (Some(m), Some(p)) => (m.to_string(), p.to_string()),
        _ => return Err(bad("Malformed request line")),
    };
    let mut content_length = 0usize;
    for (key, value) in lines.filter_map(|line| line.split_once(':')) {
        if key.eq_ignore_ascii_case("content-length") {
            content_length = value.trim().parse().map_err(|_| bad("Invalid Content-Length"))?;
        } else if key.eq_ignore_ascii_case("transfer-encoding") {
            return Err(bad("Transfer-Encoding is not supported; send Content-Length"));
        }
    }
    if content_length > MAX_BODY_BYTES {
        // Drain a bounded amount so the client can read the 413 before close.
        let mut left = content_length.min(1024 * 1024).saturating_sub(buf.len() - header_end);
        while left > 0 {
            match stream.read(&mut chunk) {
                Ok(n) if n > 0 => left = left.saturating_sub(n),
                _ => break,
            }
        }
        return Err(Response::error(413, "PAYLOAD_TOO_LARGE", "Request body exceeds 64 KiB"));
    }
    let mut body = buf.split_off(header_end);
    while body.len() < content_length {
        match stream.read(&mut chunk) {
            Ok(n) if n > 0 => body.extend_from_slice(&chunk[..n]),
            _ => return Err(bad("Incomplete request body")),
        }
    }
    body.truncate(content_length);
    Ok((method, path, body))
}

fn parse_evaluate_body(body: &[u8]) -> Result<(String, Option<Val>), Response> {
    let text = std::str::from_utf8(body).map_err(|_| Response::error(400, "BAD_REQUEST", "Body must be UTF-8"))?;
    let mut map = match json_decode(text) {
        Ok(Val::Dict(map)) => map,
        Ok(_) => return Err(Response::error(422, "INVALID_BODY", "Body must be a JSON object")),
        Err(_) => return Err(Response::error(400, "INVALID_JSON", "Body is not valid JSON")),
    };
    match map.remove("source") {
        Some(Val::Str(source)) => Ok((source, map.remove("req"))),
        Some(_) => Err(Response::error(422, "INVALID_FIELD", "Field source must be a string")),
        None => Err(Response::error(422, "MISSING_FIELD", "Field source is required")),
    }
}

fn handle_evaluate(metrics: &Metrics, body: &[u8]) -> Response {
    metrics.evaluate_total.fetch_add(1, Ordering::Relaxed);
    let (source, req) = match parse_evaluate_body(body) {
        Ok(parsed) => parsed,
        Err(response) => {
            metrics.evaluate_failed.fetch_add(1, Ordering::Relaxed);
            return response;
        }
    };
    let evaluation = evaluate_sandboxed(&source, req);
    metrics.observe_latency(evaluation.elapsed_ms);
    let passed = evaluation.result.is_ok();
    if !passed {
        metrics.evaluate_failed.fetch_add(1, Ordering::Relaxed);
    }
    println!(
        "{{\"ts\":\"{}\",\"event\":\"evaluate\",\"elapsed_ms\":{:.3},\"passed\":{},\"program_bytes\":{}}}",
        utc_now_iso(), evaluation.elapsed_ms, passed, source.len()
    );
    Response::json(200, evaluation.to_json())
}

fn route(metrics: &Metrics, method: &str, path: &str, body: &[u8]) -> Response {
    match (method, path) {
        ("GET", "/health") => Response::json(
            200,
            format!(
                "{{\"status\":\"ok\",\"service\":\"mirapgl-native-daemon\",\"version\":\"{}\"}}",
                GENERATED_NATIVE_VERSION
            ),
        ),
        ("GET", "/metrics") => Response {
            status: 200,
            content_type: "text/plain; version=0.0.4; charset=utf-8",
            body: metrics.render_prometheus(),
        },
        ("POST", "/v1/evaluate") => handle_evaluate(metrics, body),
        (_, "/health" | "/metrics" | "/v1/evaluate") => {
            Response::error(405, "METHOD_NOT_ALLOWED", "Method not allowed for this path")
        }
        _ => Response::error(404, "NOT_FOUND", "Unknown path"),
    }
}

fn handle_connection(metrics: &Metrics, mut stream: TcpStream) {
    metrics.requests_total.fetch_add(1, Ordering::Relaxed);
    let _ = stream.set_read_timeout(Some(SOCKET_TIMEOUT));
    let _ = stream.set_write_timeout(Some(SOCKET_TIMEOUT));
    let response = match read_request(&mut stream) {
        Ok((method, path, body)) => route(metrics, &method, &path, &body),
        Err(response) => response,
    };
    response.send(&mut stream);
}

pub fn serve(host: &str, port: u16) -> Result<(), String> {
    let listener = TcpListener::bind((host, port)).map_err(|e| format!("cannot bind {}:{}: {}", host, port, e))?;
    let addr = listener.local_addr().map_err(|e| e.to_string())?;
    println!(
        "{{\"event\":\"daemon_start\",\"addr\":\"{}\",\"version\":\"{}\"}}",
        addr, GENERATED_NATIVE_VERSION
    );
    let metrics = Arc::new(Metrics::default());
    for mut stream in listener.incoming().flatten() {
        if metrics.active.fetch_add(1, Ordering::AcqRel) >= MAX_CONNECTIONS {
            metrics.active.fetch_sub(1, Ordering::AcqRel);
            let _ = stream.set_write_timeout(Some(Duration::from_millis(100)));
            Response::error(503, "OVERLOADED", "Too many concurrent connections").send(&mut stream);
            continue;
        }
        let shared = Arc::clone(&metrics);
        let spawned = std::thread::Builder::new().spawn(move || {
            handle_connection(&shared, stream);
            shared.active.fetch_sub(1, Ordering::AcqRel);
        });
        if spawned.is_err() {
            metrics.active.fetch_sub(1, Ordering::AcqRel);
        }
    }
    Ok(())
}
