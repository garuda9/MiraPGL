"""
MiraPGL Zero-Dependency JSON-RPC 2.0 Language Server Protocol (LSP) Server (v1.0.0)
Pure Python stdlib over Content-Length framed stdio:
  initialize, initialized, textDocument/didOpen, didChange, didSave, didClose,
  textDocument/publishDiagnostics, textDocument/hover, textDocument/completion,
  textDocument/formatting, shutdown, exit.
"""

import json
import re
import sys
from typing import Any, BinaryIO, Dict, List, Optional, Tuple

from .fmt import format_source
from .pkg import BUILTIN_REGISTRY
from .runtime import UNIT_ALIASES, UNIT_DEFS, canonical_unit, format_dim
from .safety import StaticSafetyChecker, lint_source
from .stdlib import BUILTIN_SIGNATURES
from .tokens import KEYWORDS
from .versions import MODE_VERSIONS


_KEYWORD_DOCS: Dict[str, str] = {
    "let": "Declare a mutable local/module variable: `let x = 10 m`",
    "const": "Declare an immutable constant: `const G = 3.72 m/s2`",
    "create": "Colloquial binding form: `create variable x = 1` or `create constant K = 2`",
    "update": "Colloquial reassignment: `update x = x + 1`",
    "show": "Colloquial output statement: `show \"value:\", x`",
    "fn": "Define a function with optional unit/type annotations: `fn vel(d: m, t: s) -> m/s:`",
    "return": "Return a value from a function.",
    "if": "Conditional branch (`if cond:` or colon-free `if cond`).",
    "elif": "Else-if conditional branch.",
    "elseif": "Alias for `elif`.",
    "else": "Fallback conditional branch.",
    "while": "Condition-controlled loop.",
    "for": "Iterate over list, dict, string, or `range(...)`: `for i in range(10):`",
    "in": "Membership test or loop iterator keyword.",
    "match": "Pattern matching block (`pattern => ...`, `_ => ...`).",
    "try": "Exception-handling block paired with `catch [err]:` and/or `finally:`.",
    "catch": "Handle recoverable `MiraPGLError` (`BudgetError` always propagates).",
    "finally": "Cleanup block that runs regardless of exceptions.",
    "require": "Precondition contract assertion (raises `ContractError` if false).",
    "ensure": "Postcondition contract assertion (raises `ContractError` if false).",
    "budget": "Enforce compute step and energy limits: `budget energy=100 Wh, steps=500:`",
    "mission": "Named mission telemetry scope: `mission \"ARES-7\":`",
    "send": "Enqueue DTN bundle: `send payload -> \"channel\" priority=9, ttl=1 hr`",
    "receive": "Dequeue highest-priority deliverable DTN bundle: `receive \"channel\"`",
    "fail": "Abort mission with `MissionFault`: `fail \"reason\"`",
    "break": "Exit nearest enclosing loop.",
    "continue": "Skip to next iteration of nearest enclosing loop.",
    "struct": "Define a typed record structure: `struct State:`",
    "use": "Import built-in commercial module (`astro`, `dtn-bpv7`, `tensor`, `web`, `crypto`).",
    "import": "Import another `.mj` module (`import \"mod.mj\" as m`).",
    "test": "Built-in unit test block run by `mirapgl test`: `test \"name\":`",
    "as": "Bind an alias on `import` or `use`.",
    "and": "Logical short-circuit AND.",
    "or": "Logical short-circuit OR.",
    "not": "Logical negation.",
    "true": "Boolean true literal.",
    "false": "Boolean false literal.",
    "none": "Null/empty literal.",
}

_WORD_CHAR_RE = re.compile(r"[A-Za-z0-9_/\-]")
_COMPOUND_UNIT_MAP: Dict[str, str] = {
    "m/s": "mps",
    "m/s2": "mps2",
    "km/h": "kmh",
}


def _extract_word_at(text: str, line: int, character: int) -> str:
    lines = text.splitlines()
    if line < 0 or line >= len(lines):
        return ""
    ln = lines[line]
    if not ln:
        return ""
    idx = min(max(0, character), len(ln) - 1)
    if not _WORD_CHAR_RE.match(ln[idx]) and idx > 0 and _WORD_CHAR_RE.match(ln[idx - 1]):
        idx -= 1
    if not _WORD_CHAR_RE.match(ln[idx]):
        return ""
    start = idx
    while start > 0 and _WORD_CHAR_RE.match(ln[start - 1]):
        start -= 1
    end = idx + 1
    while end < len(ln) and _WORD_CHAR_RE.match(ln[end]):
        end += 1
    token = ln[start:end]
    if token in UNIT_DEFS or token in UNIT_ALIASES or token in BUILTIN_REGISTRY or token in _COMPOUND_UNIT_MAP:
        return token
    # Fallback to strict identifier boundaries around character
    if "/" in token or "-" in token:
        ident_re = re.compile(r"[A-Za-z0-9_]")
        s2 = idx
        while s2 > 0 and ident_re.match(ln[s2 - 1]):
            s2 -= 1
        e2 = idx + 1
        while e2 < len(ln) and ident_re.match(ln[e2]):
            e2 += 1
        return ln[s2:e2]
    return token


def _issue_to_lsp_diagnostic(issue: Any) -> Dict[str, Any]:
    line_0 = max(0, (getattr(issue, "line", 1) or 1) - 1)
    col_0 = max(0, (getattr(issue, "col", 1) or 1) - 1)
    end_col = getattr(issue, "end_col", 0) or 0
    end_char = max(col_0 + 1, end_col - 1) if end_col > 0 else col_0 + 1
    sev_str = str(getattr(issue, "severity", "ERROR")).upper()
    sev = 1 if sev_str == "ERROR" else (2 if sev_str == "WARN" else 3)
    msg = str(getattr(issue, "message", ""))
    hint = getattr(issue, "hint", "")
    if hint:
        msg = f"{msg}\nhint: {hint}"
    return {
        "range": {
            "start": {"line": line_0, "character": col_0},
            "end": {"line": line_0, "character": end_char},
        },
        "severity": sev,
        "code": getattr(issue, "code", "PYR-ERR-0000"),
        "source": "mirapgl",
        "message": msg,
    }


def _apply_content_changes(text: str, changes: List[Dict[str, Any]]) -> str:
    for change in changes:
        rng = change.get("range")
        new_text = change.get("text", "")
        if rng is None:
            text = new_text
            continue
        lines = text.splitlines(keepends=True)
        start = rng["start"]
        end = rng["end"]

        def _offset(pos: Dict[str, int]) -> int:
            ln = min(max(0, pos["line"]), len(lines))
            before = sum(len(lines[i]) for i in range(ln))
            return before + max(0, pos["character"])

        s_off = _offset(start)
        e_off = _offset(end)
        text = text[:s_off] + new_text + text[e_off:]
    return text


class _InvalidRequestError(Exception):
    pass


class LSPServer:
    """Pure-stdlib JSON-RPC 2.0 Language Server for MiraPGL."""

    def __init__(self, in_stream: Optional[BinaryIO] = None, out_stream: Optional[BinaryIO] = None):
        self.in_stream: BinaryIO = in_stream or sys.stdin.buffer
        self.out_stream: BinaryIO = out_stream or sys.stdout.buffer
        self.documents: Dict[str, str] = {}
        self.shutdown_requested = False
        self._running = True
        self._exit_code = 0

    def _read_message(self) -> Optional[Dict[str, Any]]:
        headers: Dict[str, str] = {}
        while True:
            raw_line = self.in_stream.readline()
            if not raw_line:
                return None
            line = raw_line.decode("ascii", errors="replace").strip()
            if line == "":
                break
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        if "content-length" not in headers:
            return None
        try:
            length = int(headers["content-length"])
        except ValueError:
            return None
        if length <= 0:
            return None

        chunks: List[bytes] = []
        remaining = length
        while remaining > 0:
            chunk = self.in_stream.read(remaining)
            if not chunk:
                return None
            chunks.append(chunk)
            remaining -= len(chunk)
        body = b"".join(chunks).decode("utf-8", errors="replace")
        parsed = json.loads(body)
        if parsed is None:
            raise _InvalidRequestError("Invalid Request: JSON null is not a JSON-RPC object")
        return parsed

    def _write_message(self, payload: Dict[str, Any]) -> None:
        encoded = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        header = f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii")
        self.out_stream.write(header)
        self.out_stream.write(encoded)
        self.out_stream.flush()

    def _send_response(self, req_id: Any, result: Any) -> None:
        self._write_message({"jsonrpc": "2.0", "id": req_id, "result": result})

    def _send_error(self, req_id: Any, code: int, message: str) -> None:
        self._write_message({
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": code, "message": message},
        })

    def _send_notification(self, method: str, params: Any) -> None:
        self._write_message({"jsonrpc": "2.0", "method": method, "params": params})

    def compute_diagnostics(self, uri: str, text: str) -> List[Dict[str, Any]]:
        diags: List[Dict[str, Any]] = []
        seen = set()
        safety_rep = StaticSafetyChecker(check_ram=False, file_path=uri).check_source(text)
        for issue in safety_rep.issues:
            d = _issue_to_lsp_diagnostic(issue)
            key = (d["range"]["start"]["line"], d["code"], d["message"])
            if key not in seen:
                seen.add(key)
                diags.append(d)
        if safety_rep.passed:
            lint_rep = lint_source(text, file_path=uri)
            for issue in lint_rep.issues:
                d = _issue_to_lsp_diagnostic(issue)
                key = (d["range"]["start"]["line"], d["code"], d["message"])
                if key not in seen:
                    seen.add(key)
                    diags.append(d)
        return diags

    def _publish_diagnostics(self, uri: str, text: str) -> None:
        diags = self.compute_diagnostics(uri, text)
        self._send_notification("textDocument/publishDiagnostics", {"uri": uri, "diagnostics": diags})

    def hover_for(self, uri: str, line: int, character: int) -> Optional[Dict[str, Any]]:
        text = self.documents.get(uri, "")
        word = _extract_word_at(text, line, character)
        if not word:
            return None

        if word in BUILTIN_SIGNATURES:
            sig = BUILTIN_SIGNATURES[word]
            params = ", ".join(sig.get("params", []))
            cat = sig.get("category", "stdlib")
            doc = sig.get("doc", "")
            header = f"`{word}` (const, {cat})" if sig.get("kind") == "const" else f"`{word}({params})` ({cat})"
            return {"contents": {"kind": "markdown", "value": f"**{header}**\n\n{doc}"}}

        cu = _COMPOUND_UNIT_MAP.get(word, canonical_unit(word))
        if cu in UNIT_DEFS:
            scale, dim, offset = UNIT_DEFS[cu]
            dim_str = format_dim(dim) or "dimensionless"
            md = f"**Unit `{word}`** (canonical: `{cu}`, dim: `{dim_str}`)\n\n5D exponents `(L,T,M,K,I)`: `{dim}`, scale=`{scale}`"
            if offset:
                md += f", offset=`{offset}`"
            return {"contents": {"kind": "markdown", "value": md}}

        if word in _KEYWORD_DOCS:
            return {"contents": {"kind": "markdown", "value": f"**Keyword `{word}`**\n\n{_KEYWORD_DOCS[word]}"}}

        if word in BUILTIN_REGISTRY:
            info = BUILTIN_REGISTRY[word]
            return {"contents": {"kind": "markdown", "value": f"**Package `{word}`** `v{info['version']}`\n\n{info['desc']}"}}

        return None

    def completions(self) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        seen = set()

        for kw in sorted(set(KEYWORDS.keys()) | {"struct", "use", "test", "catch", "finally"}):
            seen.add(("kw", kw))
            items.append({
                "label": kw,
                "kind": 14,  # Keyword
                "detail": "MiraPGL keyword",
                "documentation": _KEYWORD_DOCS.get(kw, ""),
            })

        for name, sig in sorted(BUILTIN_SIGNATURES.items()):
            params = ", ".join(sig.get("params", []))
            is_const = sig.get("kind") == "const"
            items.append({
                "label": name,
                "kind": 21 if is_const else 3,  # Constant / Function
                "detail": f"{name}({params})" if not is_const else f"const {name}",
                "documentation": sig.get("doc", ""),
            })

        for unit in sorted(UNIT_DEFS.keys()):
            scale, dim, _ = UNIT_DEFS[unit]
            items.append({
                "label": unit,
                "kind": 11,  # Unit
                "detail": f"unit ({format_dim(dim) or 'scalar'}, scale={scale})",
            })

        for pkg, info in sorted(BUILTIN_REGISTRY.items()):
            items.append({
                "label": pkg,
                "kind": 9,  # Module
                "detail": f"package v{info['version']}",
                "documentation": info["desc"],
            })

        return items

    def format_document(self, uri: str) -> List[Dict[str, Any]]:
        text = self.documents.get(uri)
        if text is None:
            return []
        formatted = format_source(text)
        if formatted == text:
            return []
        lines = text.splitlines(keepends=True)
        if not lines:
            end_line, end_char = 0, 0
        else:
            end_line = len(lines)
            end_char = 0
            if not text.endswith("\n"):
                end_line = len(lines) - 1
                end_char = len(lines[-1])
        return [{
            "range": {
                "start": {"line": 0, "character": 0},
                "end": {"line": end_line, "character": end_char},
            },
            "newText": formatted,
        }]

    def handle_message(self, msg: Any) -> None:
        if not isinstance(msg, dict):
            self._send_error(None, -32600, "Invalid Request")
            return
        method = msg.get("method")
        req_id = msg.get("id")
        raw_params = msg.get("params")
        params = raw_params if isinstance(raw_params, dict) else {}

        if method == "initialize":
            self._send_response(
                req_id,
                {
                    "capabilities": {
                        "textDocumentSync": 1,
                        "hoverProvider": True,
                        "completionProvider": {"triggerCharacters": [".", " "]},
                        "documentFormattingProvider": True,
                    },
                    "serverInfo": {
                        "name": "mirapgl-lsp",
                        "version": MODE_VERSIONS.get("mirapgl-lang", "1.0.0"),
                    },
                },
            )
            return

        if method == "initialized":
            return

        if method == "shutdown":
            self.shutdown_requested = True
            self._send_response(req_id, None)
            return

        if method == "exit":
            self._exit_code = 0 if self.shutdown_requested else 1
            self._running = False
            return

        if method == "textDocument/didOpen":
            td = params.get("textDocument")
            td = td if isinstance(td, dict) else {}
            uri = td.get("uri", "")
            text = td.get("text", "")
            self.documents[uri] = text
            self._publish_diagnostics(uri, text)
            return

        if method == "textDocument/didChange":
            td = params.get("textDocument")
            td = td if isinstance(td, dict) else {}
            uri = td.get("uri", "")
            changes = params.get("contentChanges")
            changes = changes if isinstance(changes, list) else []
            cur = self.documents.get(uri, "")
            updated = _apply_content_changes(cur, changes)
            self.documents[uri] = updated
            self._publish_diagnostics(uri, updated)
            return

        if method == "textDocument/didSave":
            td = params.get("textDocument")
            td = td if isinstance(td, dict) else {}
            uri = td.get("uri", "")
            if "text" in params and params["text"] is not None:
                self.documents[uri] = params["text"]
            text = self.documents.get(uri, "")
            self._publish_diagnostics(uri, text)
            return

        if method == "textDocument/didClose":
            td = params.get("textDocument")
            td = td if isinstance(td, dict) else {}
            uri = td.get("uri", "")
            self.documents.pop(uri, None)
            self._send_notification("textDocument/publishDiagnostics", {"uri": uri, "diagnostics": []})
            return

        if method == "textDocument/hover":
            td = params.get("textDocument")
            td = td if isinstance(td, dict) else {}
            pos = params.get("position")
            pos = pos if isinstance(pos, dict) else {}
            result = self.hover_for(td.get("uri", ""), int(pos.get("line", 0)), int(pos.get("character", 0)))
            self._send_response(req_id, result)
            return

        if method == "textDocument/completion":
            self._send_response(req_id, {"isIncomplete": False, "items": self.completions()})
            return

        if method == "textDocument/formatting":
            td = params.get("textDocument")
            td = td if isinstance(td, dict) else {}
            edits = self.format_document(td.get("uri", ""))
            self._send_response(req_id, edits)
            return

        if method and method.startswith("$/"):
            return

        if req_id is not None:
            self._send_error(req_id, -32601, f"Method not found: {method}")

    def serve(self) -> int:
        while self._running:
            try:
                msg = self._read_message()
            except json.JSONDecodeError as exc:
                self._send_error(None, -32700, f"Parse error: {exc}")
                continue
            except _InvalidRequestError:
                self._send_error(None, -32600, "Invalid Request")
                continue
            if msg is None:
                break
            if not isinstance(msg, dict):
                self._send_error(None, -32600, "Invalid Request")
                continue
            self.handle_message(msg)
        return self._exit_code


def serve_stdio() -> int:
    return LSPServer().serve()
