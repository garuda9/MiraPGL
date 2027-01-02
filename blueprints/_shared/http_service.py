"""Zero-dependency HTTP wrapper for MiraPGL blueprint policy services."""

from __future__ import annotations

import http.server
import json
import os
import time
from typing import Any, Callable, Dict, Optional, Tuple

from .observability import emit_audit_line, get_registry


MAX_BODY_BYTES = 64 * 1024
# Client-chosen paths must never become metric labels: they would grow the
# registry without bound and could inject exposition lines.
UNKNOWN_PATH_LABEL = "other"

# A rejected request's body is read and dropped up to these limits.
_DISCARD_MAX_BYTES = 1024 * 1024
_DISCARD_MAX_SECONDS = 2.0


def discard_body(handler: http.server.BaseHTTPRequestHandler) -> None:
    """Drop the body of a request that is rejected unread, and end the connection.

    Left unread, the body would be parsed as the next request on a kept-alive
    connection, and closing the socket over it can reset the connection before
    the client has seen the reply.
    """
    handler.close_connection = True
    try:
        remaining = min(int(handler.headers.get("Content-Length", "0")), _DISCARD_MAX_BYTES)
    except ValueError:
        return
    deadline = time.monotonic() + _DISCARD_MAX_SECONDS
    previous = handler.connection.gettimeout()
    try:
        while remaining > 0:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            handler.connection.settimeout(left)
            chunk = handler.rfile.read1(min(remaining, 65536))
            if not chunk:
                break
            remaining -= len(chunk)
    except OSError:
        pass
    finally:
        handler.connection.settimeout(previous)


def _send_json(
    handler: http.server.BaseHTTPRequestHandler,
    status: int,
    payload: Dict[str, Any],
    close: bool = False,
) -> None:
    body = json.dumps(payload).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    if close:
        handler.send_header("Connection", "close")
        # Ensure the underlying handler also knows to close
        if hasattr(handler, "close_connection"):
            handler.close_connection = True
    handler.end_headers()
    handler.wfile.write(body)
    if close:
        handler.wfile.flush()


def make_handler(
    *,
    runtime: Any,
    validate_payload: Callable[[Any], Tuple[Optional[Dict[str, Any]], Optional[Tuple[str, str]]]],
    evaluate_request: Callable[[Dict[str, Any]], Tuple[int, Dict[str, Any]]],
    service_name: str,
    endpoint_path: str,
    max_body_bytes: int = MAX_BODY_BYTES,
):
    """Build a request handler bound to one blueprint's schema validator and evaluator."""

    metrics = get_registry(service_name)

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            if self.path == "/metrics":
                body = metrics.render_prometheus().encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path != "/health":
                metrics.inc("http_requests_total", (service_name, UNKNOWN_PATH_LABEL, "404"))
                _send_json(
                    self,
                    404,
                    {
                        "approved": False,
                        "error_code": "NOT_FOUND",
                        "stage": "routing",
                        "message": f"Use GET /health, GET /metrics, or POST {endpoint_path}",
                    },
                )
                return
            try:
                sha = runtime.verify_integrity_now()
                metrics.inc("http_requests_total", (service_name, "/health", "200"))
                _send_json(
                    self,
                    200,
                    {
                        "status": "ok",
                        "service": service_name,
                        "policy_sha256": sha,
                        "safety": runtime.safety_text,
                        "mirapgl_lang_version": runtime.mirapgl_version,
                        "engine": "in-process bytecode VM (default) / reference interpreter",
                        "timestamp": int(time.time()),
                    },
                )
            except Exception as exc:
                metrics.inc("http_requests_total", (service_name, "/health", "503"))
                _send_json(
                    self,
                    503,
                    {
                        "status": "error",
                        "service": service_name,
                        "error_code": "POLICY_INTEGRITY_ERROR",
                        "message": str(exc),
                        "timestamp": int(time.time()),
                    },
                )

        def do_POST(self) -> None:
            t0 = time.perf_counter()
            if self.headers.get("Transfer-Encoding"):
                self.close_connection = True  # chunked bodies are not read
            if self.path != endpoint_path:
                discard_body(self)
                metrics.inc("http_requests_total", (service_name, UNKNOWN_PATH_LABEL, "404"))
                _send_json(
                    self,
                    404,
                    {
                        "approved": False,
                        "error_code": "NOT_FOUND",
                        "stage": "routing",
                        "message": "Unknown endpoint",
                    },
                    close=True,
                )
                return
            try:
                length_raw = self.headers.get("Content-Length", "0")
                length = int(length_raw)
            except ValueError:
                self._post_reject(t0, 400, "INVALID_CONTENT_LENGTH", "http", "Content-Length must be an integer", close=True)
                return
            if length < 0:
                self._post_reject(t0, 400, "INVALID_CONTENT_LENGTH", "http", "Content-Length must be non-negative", close=True)
                return
            if length > max_body_bytes:
                discard_body(self)
                self._post_reject(t0, 413, "PAYLOAD_TOO_LARGE", "http", f"Request body exceeds {max_body_bytes} bytes", close=True)
                return
            try:
                raw = self.rfile.read(length)
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError, OSError):
                self._post_reject(t0, 400, "INVALID_JSON", "http", "Malformed JSON body")
                return

            params, err = validate_payload(payload)
            if err is not None:
                code, msg = err
                metrics.inc("schema_rejections_total", (service_name, code))
                self._post_reject(t0, 422, code, "schema_contract", msg)
                return

            try:
                status, response = evaluate_request(params)  # type: ignore[arg-type]
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                approved = bool(response.get("approved"))
                metrics.inc("http_requests_total", (service_name, endpoint_path, str(status)))
                metrics.inc("policy_evaluations_total", (service_name, "approved" if approved else "rejected"))
                metrics.observe_latency("policy_evaluation_latency_seconds", elapsed_ms / 1000.0)
                emit_audit_line(
                    "policy_evaluation",
                    {
                        "service": service_name,
                        "stage": "mirapgl_policy",
                        "status": status,
                        "approved": approved,
                        "elapsed_ms": round(elapsed_ms, 3),
                    },
                )
                _send_json(self, status, response)
            except Exception:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                metrics.inc("http_requests_total", (service_name, endpoint_path, "500"))
                metrics.inc("policy_evaluations_total", (service_name, "internal_error"))
                metrics.observe_latency("policy_evaluation_latency_seconds", elapsed_ms / 1000.0)
                emit_audit_line(
                    "policy_evaluation",
                    {
                        "service": service_name,
                        "stage": "service",
                        "status": 500,
                        "error_code": "INTERNAL_ERROR",
                        "elapsed_ms": round(elapsed_ms, 3),
                    },
                )
                _send_json(
                    self,
                    500,
                    {
                        "approved": False,
                        "error_code": "INTERNAL_ERROR",
                        "stage": "service",
                        "message": "Internal policy service error",
                    },
                )

        def _post_reject(self, t0: float, status: int, error_code: str, stage: str, message: str, close: bool = False) -> None:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            metrics.inc("http_requests_total", (service_name, endpoint_path, str(status)))
            emit_audit_line(
                "policy_request_rejected",
                {
                    "service": service_name,
                    "stage": stage,
                    "status": status,
                    "error_code": error_code,
                    "elapsed_ms": round(elapsed_ms, 3),
                },
            )
            _send_json(
                self,
                status,
                {
                    "approved": False,
                    "error_code": error_code,
                    "stage": stage,
                    "message": message,
                },
                close=close,
            )

    return Handler


class ReusableThreadingHTTPServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def serve(handler_cls: type, *, service_name: str, default_port: int = 8080) -> None:
    port = int(os.environ.get("PORT", str(default_port)))
    host = os.environ.get("HOST", "127.0.0.1")
    server = ReusableThreadingHTTPServer((host, port), handler_cls)
    print(f"{service_name} listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
