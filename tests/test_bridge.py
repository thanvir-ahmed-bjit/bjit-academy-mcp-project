"""Tests for tools/claude/bridge.py and tools/claude/claude_call.py.

All tests use mocks — no real Claude CLI is invoked, no real HTTP calls
are made, and no temp files are left behind after a failed invocation.
"""

import io
import json
import sys
import tempfile
from http.server import HTTPServer
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Make tools/ importable without installing the package.
sys.path.insert(0, str(Path(__file__).parents[1] / "tools" / "claude"))

from bridge import _Handler  # noqa: E402
from claude_call import ClaudeError, call  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_request(method: str, path: str, body: dict | None = None) -> _Handler:
    """Build a _Handler wired to in-memory streams, then call do_GET/do_POST."""
    raw = json.dumps(body).encode() if body is not None else b""

    headers = MagicMock()
    headers.get = lambda k, d=None: str(len(raw)) if k == "Content-Length" else d

    rfile = io.BytesIO(raw)
    wfile = io.BytesIO()

    handler = _Handler.__new__(_Handler)
    handler.path = path
    handler.headers = headers
    handler.rfile = rfile
    handler.wfile = wfile
    handler.requestline = f"{method} {path} HTTP/1.1"
    handler.request_version = "HTTP/1.1"

    # Suppress log output during tests.
    handler.log_message = lambda *a, **kw: None

    # send_response / send_header / end_headers write to wfile via
    # self.connection, which we don't have. Redirect them so _send works.
    handler.send_response = lambda code, msg=None: wfile.write(
        f"HTTP/1.1 {code}\r\n".encode()
    )
    handler.send_header = lambda k, v: wfile.write(f"{k}: {v}\r\n".encode())
    handler.end_headers = lambda: wfile.write(b"\r\n")

    return handler


def _response_body(handler: _Handler) -> dict:
    """Extract the JSON body written by _send from wfile."""
    wfile: io.BytesIO = handler.wfile
    raw = wfile.getvalue().decode("utf-8")
    # Last JSON object on the last line after the HTTP status + headers block.
    *_, body = raw.split("\r\n\r\n", 1)
    return json.loads(body)


def _call_handler(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    """Call the handler and return (status_code, response_body)."""
    handler = _make_request(method, path, body)
    getattr(handler, f"do_{method}")()
    raw = handler.wfile.getvalue().decode("utf-8")
    first_line = raw.split("\r\n", 1)[0]
    status = int(first_line.split()[1])
    *_, json_body = raw.split("\r\n\r\n", 1)
    return status, json.loads(json_body)


# ---------------------------------------------------------------------------
# Bridge: GET /health
# ---------------------------------------------------------------------------

class TestHealthEndpoint:

    def test_health_returns_200(self):
        status, body = _call_handler("GET", "/health")
        assert status == 200
        assert body == {"ok": True}

    def test_unknown_path_returns_404(self):
        status, body = _call_handler("GET", "/unknown")
        assert status == 404
        assert "error" in body

    def test_unknown_post_path_returns_404(self):
        status, body = _call_handler("POST", "/other", {})
        assert status == 404


# ---------------------------------------------------------------------------
# Bridge: POST /generate — request validation
# ---------------------------------------------------------------------------

class TestGenerateValidation:

    def test_missing_system_returns_400(self):
        status, body = _call_handler(
            "POST", "/generate", {"prompt": "hi", "schema": {}}
        )
        assert status == 400
        assert "system" in body["error"]

    def test_missing_prompt_returns_400(self):
        status, body = _call_handler(
            "POST", "/generate", {"system": "s", "schema": {}}
        )
        assert status == 400
        assert "prompt" in body["error"]

    def test_missing_schema_returns_400(self):
        status, body = _call_handler(
            "POST", "/generate", {"system": "s", "prompt": "p"}
        )
        assert status == 400
        assert "schema" in body["error"]

    def test_schema_not_dict_returns_400(self):
        status, body = _call_handler(
            "POST", "/generate",
            {"system": "s", "prompt": "p", "schema": "not-a-dict"}
        )
        assert status == 400
        assert "schema" in body["error"]

    def test_invalid_json_body_returns_400(self):
        handler = _make_request("POST", "/generate")
        handler.rfile = io.BytesIO(b"{bad json")
        handler.headers.get = lambda k, d=None: "9" if k == "Content-Length" else d
        handler.do_POST()
        raw = handler.wfile.getvalue().decode()
        status = int(raw.split()[1])
        assert status == 400


# ---------------------------------------------------------------------------
# Bridge: POST /generate — Claude invocation
# ---------------------------------------------------------------------------

GOOD_PAYLOAD = {
    "system": "You are QA.",
    "prompt": "Analyze TC-005.",
    "schema": {"type": "object", "properties": {"report": {"type": "string"}}},
}

CLAUDE_RESULT = {
    "output": {"report": "TC-005 failed due to cart bug."},
    "model": "claude-sonnet-4-6",
    "ms": 1234,
    "usage": {"input": 100, "output": 50},
}


class TestGenerateSuccess:

    @patch("bridge.call", return_value=CLAUDE_RESULT)
    def test_success_returns_200_with_output(self, mock_call):
        status, body = _call_handler("POST", "/generate", GOOD_PAYLOAD)
        assert status == 200
        assert body["output"]["report"] == "TC-005 failed due to cart bug."
        assert body["model"] == "claude-sonnet-4-6"

    @patch("bridge.call", return_value=CLAUDE_RESULT)
    def test_passes_effort_to_call(self, mock_call):
        payload = {**GOOD_PAYLOAD, "effort": "high"}
        _call_handler("POST", "/generate", payload)
        _, kwargs = mock_call.call_args
        assert kwargs.get("effort") == "high"

    @patch("bridge.call", return_value=CLAUDE_RESULT)
    def test_passes_model_to_call(self, mock_call):
        payload = {**GOOD_PAYLOAD, "model": "claude-haiku-5-5"}
        _call_handler("POST", "/generate", payload)
        _, kwargs = mock_call.call_args
        assert kwargs.get("model") == "claude-haiku-5-5"


class TestGenerateErrors:

    @patch("bridge.call", side_effect=ClaudeError("not signed in"))
    def test_claude_error_returns_502(self, mock_call):
        status, body = _call_handler("POST", "/generate", GOOD_PAYLOAD)
        assert status == 502
        assert "not signed in" in body["error"]

    @patch("bridge.call", side_effect=RuntimeError("unexpected"))
    def test_generic_error_returns_400(self, mock_call):
        status, body = _call_handler("POST", "/generate", GOOD_PAYLOAD)
        assert status == 400
        assert "RuntimeError" in body["error"]


# ---------------------------------------------------------------------------
# claude_call: temp file cleanup
# ---------------------------------------------------------------------------

class TestClaudeCallTempFileCleanup:

    @patch("claude_call.shutil.which", return_value="/fake/claude")
    @patch("claude_call.subprocess.run")
    def test_temp_file_deleted_on_success(self, mock_run, mock_which):
        mock_run.return_value = MagicMock(
            stdout=json.dumps({
                "structured_output": {"report": "ok"},
                "modelUsage": {"claude-sonnet-4-6": 1},
                "duration_ms": 100,
                "usage": {"input_tokens": 10, "output_tokens": 5},
            }),
            returncode=0,
        )
        created_paths: list[Path] = []
        original_nf = tempfile.NamedTemporaryFile

        def tracking_ntf(**kwargs):
            f = original_nf(**kwargs)
            created_paths.append(Path(f.name))
            return f

        with patch("claude_call.tempfile.NamedTemporaryFile", side_effect=tracking_ntf):
            call("system", "prompt", {"type": "object"})

        for p in created_paths:
            assert not p.exists(), f"Temp file not cleaned up: {p}"

    @patch("claude_call.shutil.which", return_value="/fake/claude")
    @patch("claude_call.subprocess.run", side_effect=OSError("exec failed"))
    def test_temp_file_deleted_on_subprocess_error(self, mock_run, mock_which):
        created_paths: list[Path] = []
        original_nf = tempfile.NamedTemporaryFile

        def tracking_ntf(**kwargs):
            f = original_nf(**kwargs)
            created_paths.append(Path(f.name))
            return f

        with patch("claude_call.tempfile.NamedTemporaryFile", side_effect=tracking_ntf):
            with pytest.raises(OSError):
                call("system", "prompt", {"type": "object"})

        for p in created_paths:
            assert not p.exists(), f"Temp file not cleaned up: {p}"


# ---------------------------------------------------------------------------
# claude_call: schema size validation
# ---------------------------------------------------------------------------

class TestSchemaValidation:

    def test_oversized_schema_raises_claude_error(self):
        import claude_call
        huge_schema = {"type": "object", "description": "x" * (claude_call._SCHEMA_MAX_CHARS + 1)}
        with pytest.raises(ClaudeError, match="too large"):
            call("system", "prompt", huge_schema)

    @patch("claude_call.shutil.which", return_value="/fake/claude")
    @patch("claude_call.subprocess.run")
    def test_schema_meta_key_stripped(self, mock_run, mock_which):
        mock_run.return_value = MagicMock(
            stdout=json.dumps({
                "structured_output": {"x": 1},
                "modelUsage": {"claude-sonnet-4-6": 1},
                "duration_ms": 10,
                "usage": {},
            }),
            returncode=0,
        )
        call("s", "p", {"$schema": "http://json-schema.org/draft-2020-12/schema", "type": "object"})
        cmd = mock_run.call_args[0][0]
        schema_arg = cmd[cmd.index("--json-schema") + 1]
        assert "$schema" not in schema_arg


# ---------------------------------------------------------------------------
# claude_call: CLI not found
# ---------------------------------------------------------------------------

class TestClaudeCLINotFound:

    @patch("claude_call.shutil.which", return_value=None)
    def test_raises_claude_error_when_cli_missing(self, mock_which):
        with pytest.raises(ClaudeError, match="not found"):
            call("s", "p", {})
