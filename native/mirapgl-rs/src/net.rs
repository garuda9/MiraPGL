// MiraPGL Native Net (experimental, native runtime only)
// Zero external crates: std::net::TcpStream clients for
//   * HTTP GET/POST over plain http:// (http_get / http_post builtins)
//   * Redis RESP2 (redis_command builtin)
//   * PostgreSQL wire protocol v3, trust/cleartext auth, simple query (pg_query)
//
// No TLS: traffic, including a PostgreSQL password, is sent in the clear. Use
// these only on a trusted network or through a local TLS-terminating proxy.
//
// Sandbox contract: callers must check Runtime::allow_net before invoking.
// The daemon, C-ABI and wasm surfaces force allow_net = false; the CLI opts in
// only when MIRAPGL_ALLOW_NET=1.

use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::time::Duration;

use super::json_escape;

const NET_TIMEOUT: Duration = Duration::from_secs(5);
const MAX_RESPONSE_BYTES: usize = 4 * 1024 * 1024;
const MAX_RESP_DEPTH: usize = 32;

fn io_err(action: &str) -> impl Fn(std::io::Error) -> String + '_ {
    move |e| format!("NetError: {} failed: {}", action, e)
}

fn connect(host: &str, port: u16) -> Result<TcpStream, String> {
    let addrs = (host, port)
        .to_socket_addrs()
        .map_err(|e| format!("NetError: cannot resolve {}: {}", host, e))?;
    let mut last = format!("NetError: no address for {}", host);
    for addr in addrs {
        match TcpStream::connect_timeout(&addr, NET_TIMEOUT) {
            Ok(stream) => {
                stream.set_read_timeout(Some(NET_TIMEOUT)).map_err(io_err("set timeout"))?;
                stream.set_write_timeout(Some(NET_TIMEOUT)).map_err(io_err("set timeout"))?;
                return Ok(stream);
            }
            Err(e) => last = format!("NetError: cannot connect to {}:{}: {}", host, port, e),
        }
    }
    Err(last)
}

// ---------------------------------------------------------------------------
// HTTP client
// ---------------------------------------------------------------------------

fn parse_url(url: &str) -> Result<(String, u16, String), String> {
    if url.chars().any(|c| c.is_control() || c == ' ') {
        return Err("NetError: url must not contain spaces or control characters".into());
    }
    let rest = match url.split_once("://") {
        Some(("http", rest)) => rest,
        Some(("https", _)) => {
            return Err("NetError: https requires TLS which the zero-dependency build does not provide".into())
        }
        _ => return Err("NetError: url must start with http://".into()),
    };
    let (hostport, path) = match rest.find('/') {
        Some(idx) => (&rest[..idx], &rest[idx..]),
        None => (rest, "/"),
    };
    let (host, port) = match hostport.rsplit_once(':') {
        Some((h, p)) => (h, p.parse::<u16>().map_err(|_| "NetError: invalid port")?),
        None => (hostport, 80),
    };
    if host.is_empty() {
        return Err("NetError: url has no host".into());
    }
    Ok((host.to_string(), port, path.to_string()))
}

fn http_request(method: &str, url: &str, payload: Option<(&str, &str)>) -> Result<String, String> {
    let (host, port, path) = parse_url(url)?;
    // HTTP/1.0 keeps servers from answering with chunked transfer encoding.
    let mut req = format!(
        "{} {} HTTP/1.0\r\nHost: {}:{}\r\nUser-Agent: mirapgl-native\r\nAccept: */*\r\nConnection: close\r\n",
        method, path, host, port
    );
    if let Some((body, content_type)) = payload {
        if content_type.chars().any(|c| c.is_control()) {
            return Err("NetError: content_type must not contain control characters".into());
        }
        req.push_str(&format!("Content-Type: {}\r\nContent-Length: {}\r\n", content_type, body.len()));
    }
    req.push_str("\r\n");
    if let Some((body, _)) = payload {
        req.push_str(body);
    }
    let mut stream = connect(&host, port)?;
    stream.write_all(req.as_bytes()).map_err(io_err("write"))?;
    let mut response = Vec::new();
    stream
        .take(MAX_RESPONSE_BYTES as u64 + 1)
        .read_to_end(&mut response)
        .map_err(io_err("read"))?;
    if response.len() > MAX_RESPONSE_BYTES {
        return Err("NetError: response exceeds 4 MiB limit".into());
    }
    let split = response
        .windows(4)
        .position(|w| w == b"\r\n\r\n")
        .ok_or("NetError: malformed HTTP response")?;
    let head = String::from_utf8_lossy(&response[..split]).to_string();
    let body = &response[split + 4..];
    let mut lines = head.split("\r\n");
    let status = lines
        .next()
        .and_then(|line| line.split_whitespace().nth(1))
        .and_then(|code| code.parse::<u16>().ok())
        .ok_or("NetError: malformed HTTP status line")?;
    let mut headers = Vec::new();
    for (key, value) in lines.filter_map(|line| line.split_once(':')) {
        let (key, value) = (key.trim().to_ascii_lowercase(), value.trim());
        if key == "content-length" && value.parse::<usize>().map_or(true, |n| body.len() < n) {
            return Err("NetError: truncated HTTP response body".into());
        }
        headers.push(format!("{}:{}", json_escape(&key), json_escape(value)));
    }
    Ok(format!(
        "{{\"status\":{},\"body\":{},\"headers\":{{{}}}}}",
        status,
        json_escape(&String::from_utf8_lossy(body)),
        headers.join(",")
    ))
}

pub fn http_get(url: &str) -> Result<String, String> {
    http_request("GET", url, None)
}

pub fn http_post(url: &str, body: &str, content_type: &str) -> Result<String, String> {
    http_request("POST", url, Some((body, content_type)))
}

// ---------------------------------------------------------------------------
// Redis (RESP2)
// ---------------------------------------------------------------------------

fn read_resp(reader: &mut impl BufRead, remaining: &mut usize, depth: usize) -> Result<String, String> {
    if depth > MAX_RESP_DEPTH {
        return Err("NetError: RESP reply nested too deeply".into());
    }
    let mut raw = Vec::new();
    reader.by_ref().take(*remaining as u64).read_until(b'\n', &mut raw).map_err(io_err("read"))?;
    *remaining -= raw.len();
    if !raw.ends_with(b"\r\n") {
        return Err("NetError: truncated or oversized redis reply".into());
    }
    let line = String::from_utf8_lossy(&raw[..raw.len() - 2]).to_string();
    let rest = line.get(1..).unwrap_or("");
    let length = || rest.parse::<i64>().map_err(|_| "NetError: invalid RESP length".to_string());
    match line.as_bytes().first() {
        Some(b'+') => Ok(format!("{{\"type\":\"simple\",\"value\":{}}}", json_escape(rest))),
        Some(b'-') => Ok(format!("{{\"type\":\"error\",\"value\":{}}}", json_escape(rest))),
        Some(b':') => Ok(format!("{{\"type\":\"int\",\"value\":{}}}", length()?)),
        Some(b'$') => {
            let len = length()?;
            if len < 0 {
                return Ok("{\"type\":\"bulk\",\"value\":null}".into());
            }
            let len = len as usize;
            if len.saturating_add(2) > *remaining {
                return Err("NetError: redis reply exceeds 4 MiB limit".into());
            }
            *remaining -= len + 2;
            let mut payload = vec![0u8; len + 2];
            reader.read_exact(&mut payload).map_err(io_err("read"))?;
            Ok(format!(
                "{{\"type\":\"bulk\",\"value\":{}}}",
                json_escape(&String::from_utf8_lossy(&payload[..len]))
            ))
        }
        Some(b'*') => {
            let count = length()?;
            if count < 0 {
                return Ok("{\"type\":\"array\",\"items\":null}".into());
            }
            let mut items = Vec::new();
            for _ in 0..count {
                items.push(read_resp(reader, remaining, depth + 1)?);
            }
            Ok(format!("{{\"type\":\"array\",\"items\":[{}]}}", items.join(",")))
        }
        _ => Err("NetError: unknown RESP prefix".into()),
    }
}

/// Execute one Redis command over RESP2. Arguments are length-prefixed, so
/// values can never be interpreted as additional commands.
pub fn redis_command(host: &str, port: u16, args: &[String]) -> Result<String, String> {
    let mut stream = connect(host, port)?;
    let mut payload = format!("*{}\r\n", args.len());
    for arg in args {
        payload.push_str(&format!("${}\r\n{}\r\n", arg.len(), arg));
    }
    stream.write_all(payload.as_bytes()).map_err(io_err("write"))?;
    let mut remaining = MAX_RESPONSE_BYTES;
    read_resp(&mut BufReader::new(stream), &mut remaining, 0)
}

// ---------------------------------------------------------------------------
// PostgreSQL (wire protocol v3, simple query)
// ---------------------------------------------------------------------------

/// Bounds-checked cursor over one backend message.
struct PgReader<'a>(&'a [u8]);

impl<'a> PgReader<'a> {
    fn take(&mut self, n: usize) -> Result<&'a [u8], String> {
        if n > self.0.len() {
            return Err("NetError: malformed postgres message".into());
        }
        let (head, tail) = self.0.split_at(n);
        self.0 = tail;
        Ok(head)
    }
    fn i16(&mut self) -> Result<i16, String> {
        let b = self.take(2)?;
        Ok(i16::from_be_bytes([b[0], b[1]]))
    }
    fn i32(&mut self) -> Result<i32, String> {
        let b = self.take(4)?;
        Ok(i32::from_be_bytes([b[0], b[1], b[2], b[3]]))
    }
    fn cstr(&mut self) -> Result<String, String> {
        let end = self.0.iter().position(|b| *b == 0).ok_or("NetError: malformed postgres string")?;
        let text = String::from_utf8_lossy(self.take(end)?).to_string();
        self.take(1)?;
        Ok(text)
    }
}

fn pg_read_message(reader: &mut impl Read) -> Result<(u8, Vec<u8>), String> {
    let mut header = [0u8; 5];
    reader.read_exact(&mut header).map_err(io_err("read"))?;
    let len = u32::from_be_bytes([header[1], header[2], header[3], header[4]]) as usize;
    if !(4..=MAX_RESPONSE_BYTES).contains(&len) {
        return Err("NetError: invalid postgres message length".into());
    }
    let mut payload = vec![0u8; len - 4];
    reader.read_exact(&mut payload).map_err(io_err("read"))?;
    Ok((header[0], payload))
}

/// Send one frontend message. The startup packet is the only untyped one.
fn pg_send(stream: &mut TcpStream, kind: Option<u8>, payload: &[u8]) -> Result<(), String> {
    let mut msg = Vec::with_capacity(payload.len() + 5);
    msg.extend(kind);
    msg.extend_from_slice(&((payload.len() + 4) as u32).to_be_bytes());
    msg.extend_from_slice(payload);
    stream.write_all(&msg).map_err(io_err("write"))
}

fn pg_error_text(body: &[u8]) -> String {
    let mut reader = PgReader(body);
    let (mut severity, mut message) = (String::new(), String::new());
    while let Ok([kind]) = reader.take(1) {
        match (kind, reader.cstr()) {
            (b'S', Ok(text)) => severity = text,
            (b'M', Ok(text)) => message = text,
            (_, Ok(_)) => {}
            (_, Err(_)) => break,
        }
    }
    format!("{}: {}", severity, message)
}

/// Run one simple-query round trip.
/// Returns {"ok":true,"tag":"SELECT 2","rows":[{"col":"text"|null,...}]} or
/// {"ok":false,"error":"..."}; values use PostgreSQL's text format.
/// The query text is sent verbatim: callers must not splice untrusted input.
pub fn pg_query(host: &str, port: u16, database: &str, user: &str, password: &str, query: &str) -> Result<String, String> {
    if [database, user, password, query].iter().any(|s| s.contains('\0')) {
        return Err("NetError: postgres arguments must not contain NUL".into());
    }
    let mut stream = connect(host, port)?;
    let mut reader = BufReader::new(stream.try_clone().map_err(io_err("clone"))?);
    let mut startup = 196_608u32.to_be_bytes().to_vec(); // protocol 3.0
    startup.extend_from_slice(format!("user\0{}\0database\0{}\0\0", user, database).as_bytes());
    pg_send(&mut stream, None, &startup)?;

    let mut received = 0usize;
    let mut query_sent = false;
    let mut columns: Vec<String> = Vec::new();
    let mut rows: Vec<String> = Vec::new();
    let mut tag = String::new();
    let mut error: Option<String> = None;
    loop {
        let (kind, body) = pg_read_message(&mut reader)?;
        received += body.len();
        if received > MAX_RESPONSE_BYTES {
            return Err("NetError: postgres result exceeds 4 MiB limit".into());
        }
        let mut msg = PgReader(&body);
        match kind {
            b'R' => match msg.i32()? {
                0 => {}
                3 => pg_send(&mut stream, Some(b'p'), format!("{}\0", password).as_bytes())?,
                5 => return Err("NetError: postgres md5 auth is not supported by the zero-dependency build".into()),
                10 => return Err("NetError: postgres SCRAM-SHA-256 auth is not supported by the zero-dependency build".into()),
                other => return Err(format!("NetError: unsupported postgres auth type {}", other)),
            },
            b'Z' if !query_sent => {
                query_sent = true;
                pg_send(&mut stream, Some(b'Q'), format!("{}\0", query).as_bytes())?;
            }
            b'Z' => {
                let _ = pg_send(&mut stream, Some(b'X'), &[]);
                return Ok(match error {
                    Some(message) => format!("{{\"ok\":false,\"error\":{}}}", json_escape(&message)),
                    None => format!("{{\"ok\":true,\"tag\":{},\"rows\":[{}]}}", json_escape(&tag), rows.join(",")),
                });
            }
            b'T' => {
                columns.clear();
                rows.clear();
                for _ in 0..msg.i16()? {
                    columns.push(msg.cstr()?);
                    msg.take(18)?; // table oid, attnum, type oid, typlen, typmod, format
                }
            }
            b'D' => {
                let mut fields = Vec::new();
                for idx in 0..msg.i16()? as usize {
                    let len = msg.i32()?;
                    let value = if len < 0 {
                        "null".to_string()
                    } else {
                        json_escape(&String::from_utf8_lossy(msg.take(len as usize)?))
                    };
                    let name = columns.get(idx).ok_or("NetError: malformed postgres row")?;
                    fields.push(format!("{}:{}", json_escape(name), value));
                }
                rows.push(format!("{{{}}}", fields.join(",")));
            }
            b'C' => tag = msg.cstr()?,
            b'E' => {
                let message = pg_error_text(&body);
                if !query_sent {
                    return Ok(format!("{{\"ok\":false,\"error\":{}}}", json_escape(&message)));
                }
                error = Some(message);
            }
            _ => {} // ParameterStatus, BackendKeyData, NoticeResponse, EmptyQuery
        }
    }
}
