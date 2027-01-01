"""Zero-dependency HTTP wrapper for MiraPGL blueprint policy services."""

from __future__ import annotations

import http.server
import json
import os
import time
from typing import Any, Callable, Dict, Optional, Tuple


MAX_BODY_BYTES = 64 * 1024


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

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            if self.path != "/health":
                _send_json(
                    self,
                    404,
                    {
                        "approved": False,
                        "error_code": "NOT_FOUND",
                        "stage": "routing",
                        "message": f"Use GET /health or POST {endpoint_path}",
                    },
                )
                return
            try:
                sha = runtime.verify_integrity_now()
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
            if self.path != endpoint_path:
                _send_json(
                    self,
                    404,
                    {
                        "approved": False,
                        "error_code": "NOT_FOUND",
                        "stage": "routing",
                        "message": "Unknown endpoint",
                    },
                )
                return
            try:
                length_raw = self.headers.get("Content-Length", "0")
                length = int(length_raw)
            except ValueError:
                _send_json(
                    self,
                    400,
                    {
                        "approved": False,
                        "error_code": "INVALID_CONTENT_LENGTH",
                        "stage": "http",
                        "message": "Content-Length must be an integer",
                    },
                )
                return
            if length < 0:
                _send_json(
                    self,
                    400,
                    {
                        "approved": False,
                        "error_code": "INVALID_CONTENT_LENGTH",
                        "stage": "http",
                        "message": "Content-Length must be non-negative",
                    },
                )
                return
            if length > max_body_bytes:
                _send_json(
                    self,
                    413,
                    {
                        "approved": False,
                        "error_code": "PAYLOAD_TOO_LARGE",
                        "stage": "http",
                        "message": f"Request body exceeds {max_body_bytes} bytes",
                    },
                    close=True,
                )
                return
            try:
                raw = self.rfile.read(length)
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError, OSError):
                _send_json(
                    self,
                    400,
                    {
                        "approved": False,
                        "error_code": "INVALID_JSON",
                        "stage": "http",
                        "message": "Malformed JSON body",
                    },
                )
                return

            params, err = validate_payload(payload)
            if err is not None:
                code, msg = err
                _send_json(
                    self,
                    422,
                    {
                        "approved": False,
                        "error_code": code,
                        "stage": "schema_contract",
                        "message": msg,
                    },
                )
                return

            try:
                status, response = evaluate_request(params)  # type: ignore[arg-type]
                _send_json(self, status, response)
            except Exception:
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
