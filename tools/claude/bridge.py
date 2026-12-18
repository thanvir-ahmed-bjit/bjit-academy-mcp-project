"""Local Claude Code Bridge — BJIT Automation MCP Project.

Listens on 127.0.0.1:8791 (configurable via env vars).
Never expose to public network interfaces.

  python tools/claude/bridge.py

Endpoints:
  GET  /health   → {"ok": true}
  POST /generate → {"output", "model", "ms", "usage": {"input", "output"}}
                   payload: {"system": str, "prompt": str, "schema": dict,
                             "effort": str (optional), "model": str (optional)}
"""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from claude_call import ClaudeError, call  # noqa: E402

HOST = os.environ.get("BJIT_CLAUDE_BRIDGE_HOST", "127.0.0.1")
PORT = int(os.environ.get("BJIT_CLAUDE_BRIDGE_PORT", "8791"))

_REQUIRED = ("system", "prompt", "schema")


class _Handler(BaseHTTPRequestHandler):

    def _send(self, code: int, body: dict) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path == "/health":
            self._send(200, {"ok": True})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        if self.path != "/generate":
            self._send(404, {"error": "not found"})
            return

        length = int(self.headers.get("Content-Length", 0))
        try:
            req = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, ValueError) as e:
            self._send(400, {"error": f"invalid JSON: {e}"})
            return

        missing = [f for f in _REQUIRED if f not in req]
        if missing:
            self._send(400, {"error": f"missing required fields: {missing}"})
            return

        if not isinstance(req["schema"], dict):
            self._send(400, {"error": "'schema' must be a JSON object"})
            return

        try:
            result = call(
                req["system"],
                req["prompt"],
                req["schema"],
                effort=req.get("effort", "medium"),
                model=req.get("model"),
            )
            self._send(200, result)
        except ClaudeError as e:
            self._send(502, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            self._send(400, {"error": f"{type(e).__name__}: {e}"})

    def log_message(self, fmt: str, *args: object) -> None:
        sys.stderr.write("bridge: " + fmt % args + "\n")


if __name__ == "__main__":
    print(f"BJIT Claude Code bridge on http://{HOST}:{PORT}", flush=True)
    ThreadingHTTPServer((HOST, PORT), _Handler).serve_forever()
