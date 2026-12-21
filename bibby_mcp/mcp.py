"""Minimal MCP server: JSON-RPC 2.0 over stdio, or the same messages over HTTP.

Written against the MCP 2025-06-18 tool surface and kept dependency-free so a
stock python3 can run it. Stdio is what Claude Desktop, Claude Code and Codex
use locally; the HTTP mode is what a directory listing points at once the server
is hosted on a public HTTPS domain.
"""

from __future__ import annotations

import json
import sys
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .core import ToolError
from .tools import BY_NAME, TOOLS

SERVER_NAME = "bibby-mcp"
SERVER_VERSION = "1.0.0"
SUPPORTED_VERSIONS = ["2025-06-18", "2025-03-26", "2024-11-05"]
INSTRUCTIONS = (
    "Bibby is a LaTeX and research-writing assistant. Search the literature with search_papers, "
    "resolve every citation with get_bibtex before using it, check the bibliography with "
    "check_bibliography, and use the corpus tools (citation_contexts, related_work_examples, "
    "section_patterns, venue_requirements, reference_style_report, latex_anatomy) to ground claims "
    "about how papers are written. Never invent a reference: if get_bibtex cannot resolve an "
    "identifier, say so."
)


def _log(message: str) -> None:
    sys.stderr.write(f"[{SERVER_NAME}] {message}\n")
    sys.stderr.flush()


def _tool_list() -> list[dict]:
    out = []
    for tool in TOOLS:
        out.append(
            {
                "name": tool["name"],
                "title": tool["title"],
                "description": tool["description"],
                "inputSchema": tool["inputSchema"],
                "annotations": tool.get("annotations", {}),
            }
        )
    return out


def _error(msg_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _result(msg_id, payload: dict) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "result": payload}


def call_tool(name: str, arguments: dict) -> dict:
    tool = BY_NAME.get(name)
    if not tool:
        raise ToolError(f"Unknown tool '{name}'. Available: {', '.join(BY_NAME)}.")
    try:
        payload = tool["handler"](arguments or {})
    except ToolError as exc:
        return {"content": [{"type": "text", "text": str(exc)}], "isError": True}
    except Exception as exc:  # noqa: BLE001 - surfaced to the caller, logged for us
        _log(f"tool {name} failed: {exc}")
        _log(traceback.format_exc())
        return {
            "content": [{"type": "text", "text": f"{name} failed: {type(exc).__name__}: {exc}"}],
            "isError": True,
        }
    images = []
    if isinstance(payload, dict) and payload.get("png_base64"):
        images.append({"type": "image", "data": payload.pop("png_base64"), "mimeType": "image/png"})
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    content = [{"type": "text", "text": text}] + images
    return {"content": content, "structuredContent": {"result": payload}, "isError": False}


def handle(message: dict, session: dict) -> dict | None:
    if not isinstance(message, dict):
        return _error(None, -32600, "Invalid request")
    method = message.get("method")
    msg_id = message.get("id")
    params = message.get("params") or {}

    if method is None:
        return None  # a response, not a request
    if msg_id is None and method.startswith("notifications/"):
        return None

    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if requested in SUPPORTED_VERSIONS else SUPPORTED_VERSIONS[0]
        session["initialized"] = True
        return _result(
            msg_id,
            {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}, "resources": {}, "prompts": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": INSTRUCTIONS,
            },
        )
    if method == "ping":
        return _result(msg_id, {})
    if method == "tools/list":
        return _result(msg_id, {"tools": _tool_list()})
    if method == "tools/call":
        name = params.get("name")
        if not name:
            return _error(msg_id, -32602, "tools/call needs a name")
        try:
            payload = call_tool(name, params.get("arguments") or {})
        except ToolError as exc:
            payload = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
        return _result(msg_id, payload)
    if method == "resources/list":
        return _result(msg_id, {"resources": []})
    if method == "resources/templates/list":
        return _result(msg_id, {"resourceTemplates": []})
    if method == "prompts/list":
        return _result(msg_id, {"prompts": []})
    if method == "logging/setLevel":
        return _result(msg_id, {})
    if method == "completion/complete":
        return _result(msg_id, {"completion": {"values": [], "total": 0, "hasMore": False}})
    return _error(msg_id, -32601, f"Method not found: {method}")


def handle_payload(payload, session: dict):
    if isinstance(payload, list):
        responses = [handle(item, session) for item in payload]
        responses = [r for r in responses if r is not None]
        return responses or None
    return handle(payload, session)


# --------------------------------------------------------------------------- #
# stdio
# --------------------------------------------------------------------------- #

def serve_stdio() -> int:
    session: dict = {}
    _log("ready on stdio")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except ValueError:
            sys.stdout.write(json.dumps(_error(None, -32700, "Parse error")) + "\n")
            sys.stdout.flush()
            continue
        response = handle_payload(payload, session)
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


# --------------------------------------------------------------------------- #
# HTTP (streamable-HTTP shaped, stateless)
# --------------------------------------------------------------------------- #

def make_handler(session_store: dict):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _send(self, code: int, body: bytes, content_type: str = "application/json", extra: dict | None = None):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Accept, Mcp-Session-Id, Authorization")
            self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
            for key, value in (extra or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):  # noqa: N802
            self._send(204, b"")

        def do_GET(self):  # noqa: N802
            path = self.path.split("?")[0]
            if path in ("/health", "/healthz"):
                self._send(200, json.dumps({"status": "ok", "server": SERVER_NAME, "tools": len(TOOLS)}).encode())
                return
            if path in ("/", "/mcp"):
                info = {
                    "server": SERVER_NAME,
                    "version": SERVER_VERSION,
                    "transport": "POST JSON-RPC to /mcp",
                    "tools": [t["name"] for t in TOOLS],
                }
                self._send(200, json.dumps(info, indent=2).encode())
                return
            self._send(404, json.dumps({"error": "not found"}).encode())

        def do_POST(self):  # noqa: N802
            path = self.path.split("?")[0]
            if path not in ("/mcp", "/"):
                self._send(404, json.dumps({"error": "not found"}).encode())
                return
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            try:
                payload = json.loads(raw.decode("utf-8"))
            except ValueError:
                self._send(400, json.dumps(_error(None, -32700, "Parse error")).encode())
                return
            session_id = self.headers.get("Mcp-Session-Id")
            session = session_store.setdefault(session_id or "anonymous", {})
            response = handle_payload(payload, session)
            if response is None:
                self._send(202, b"")
                return
            extra = {}
            if isinstance(payload, dict) and payload.get("method") == "initialize":
                new_id = uuid.uuid4().hex
                session_store[new_id] = session
                extra["Mcp-Session-Id"] = new_id
            self._send(200, json.dumps(response, ensure_ascii=False).encode(), extra=extra)

        def log_message(self, fmt, *args):  # quieter than the default
            _log("http " + (fmt % args))

    return Handler


def serve_http(host: str = "127.0.0.1", port: int = 8765) -> int:
    server = ThreadingHTTPServer((host, port), make_handler({}))
    _log(f"listening on http://{host}:{port}/mcp")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
