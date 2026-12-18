"""Run one structured prompt through the Claude Code CLI (`claude -p`).

Adapted from the FIR Claude Bridge for Windows compatibility:
- Writes system prompt to a temp UTF-8 file and passes --system-prompt-file
  to avoid Windows command-line length limits on large prompts.
- Uses tempfile.gettempdir() as cwd (cross-platform, always exists).
- Locates the CLI via shutil.which so it works regardless of PATH layout.
- Strips API key env vars so the call always uses the local Claude login.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MODEL = os.environ.get("BJIT_CLAUDE_MODEL", "claude-sonnet-4-6")
TIMEOUT = int(os.environ.get("BJIT_CLAUDE_TIMEOUT", "900"))

# Windows CreateProcess limit is 32767 chars; leave room for other args.
# Other platforms have per-argument limits well above 64 KiB.
_SCHEMA_MAX_CHARS = 16_000 if sys.platform == "win32" else 65_535

_STRIP = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
)


class ClaudeError(RuntimeError):
    pass


def _claude_exe() -> str:
    exe = shutil.which("claude")
    if not exe:
        raise ClaudeError(
            "Claude Code CLI not found. Install it and ensure it is on PATH."
        )
    return exe


def call(
    system: str,
    prompt: str,
    schema: dict,
    effort: str = "medium",
    timeout: int | None = None,
    model: str | None = None,
) -> dict:
    """Return {"output": <object matching schema>, "usage": {...}, "model": str, "ms": int}."""
    schema = {k: v for k, v in schema.items() if k != "$schema"}
    schema_json = json.dumps(schema)
    if len(schema_json) > _SCHEMA_MAX_CHARS:
        raise ClaudeError(
            f"JSON schema too large ({len(schema_json)} chars > {_SCHEMA_MAX_CHARS}). "
            "Reduce schema complexity."
        )

    env = {k: v for k, v in os.environ.items() if k not in _STRIP}
    cwd = tempfile.gettempdir()
    exe = _claude_exe()

    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".txt",
            encoding="utf-8",
            delete=False,
            dir=cwd,
        ) as tmp:
            tmp.write(system)
            tmp_path = Path(tmp.name)

        cmd = [
            exe, "-p",
            "--model", model or MODEL,
            "--effort", effort,
            "--output-format", "json",
            "--no-session-persistence",
            "--tools", "",
            "--system-prompt-file", str(tmp_path),
            "--json-schema", schema_json,
        ]

        try:
            p = subprocess.run(
                cmd,
                input=prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                timeout=timeout or TIMEOUT,
                cwd=cwd,
            )
        except subprocess.TimeoutExpired as e:
            raise ClaudeError(f"timed out after {timeout or TIMEOUT}s") from e

    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    try:
        r = json.loads(p.stdout)
    except json.JSONDecodeError as e:
        raise ClaudeError(
            f"exit {p.returncode}: {(p.stderr or p.stdout)[:400]}"
        ) from e

    if r.get("is_error") or r.get("structured_output") is None:
        raise ClaudeError(f"{r.get('subtype')}: {str(r.get('result'))[:400]}")

    u = r.get("usage", {})
    return {
        "output": r["structured_output"],
        "model": next(iter(r.get("modelUsage", {}) or {MODEL: 0})),
        "ms": r.get("duration_ms", 0),
        "usage": {
            "input": (
                u.get("input_tokens", 0)
                + u.get("cache_read_input_tokens", 0)
                + u.get("cache_creation_input_tokens", 0)
            ),
            "output": u.get("output_tokens", 0),
        },
    }
