"""generate_qa_report — AI-powered QA report via Claude Code Bridge.

Facts (test IDs, names, statuses, counts) come exclusively from the
local JSON data file.  Claude supplies only hypotheses, risk assessment
and recommendations, all clearly labelled as AI-generated analysis.
"""

import json
import os
import urllib.error
import urllib.request
from mcp_learning.tools import load_test_data

BRIDGE_URL = os.environ.get("BJIT_BRIDGE_URL", "http://127.0.0.1:8791")
BRIDGE_TIMEOUT = int(os.environ.get("BJIT_BRIDGE_TIMEOUT", "120"))

# Structured output schema sent to Claude via --json-schema.
# Claude fills in hypotheses/assessment/recommendations only.
_ANALYSIS_SCHEMA = {
    "type": "object",
    "properties": {
        "failure_analysis": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "test_id": {"type": "string"},
                    "test_name": {"type": "string"},
                    "hypothesis": {"type": "string"},
                    "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
                },
                "required": ["test_id", "test_name", "hypothesis", "confidence"],
            },
        },
        "risk_assessment": {"type": "string"},
        "recommended_actions": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
    "required": ["failure_analysis", "risk_assessment", "recommended_actions"],
}

_SYSTEM_PROMPT = """\
You are an experienced QA Automation Engineer.

You will receive verified automation test execution data as JSON.
Your role is to:
1. Propose plausible root-cause HYPOTHESES for each failed test.
2. Assess the overall quality risk.
3. Recommend practical next actions.

STRICT RULES:
- Never invent test names, IDs, error messages, or results not in the input.
- Every hypothesis MUST start with "[HYPOTHESIS]".
- Base risk and recommendations only on the provided facts.
- Acknowledge that no stack traces or logs were provided.
"""


class BridgeError(RuntimeError):
    pass


def _call_bridge(system: str, prompt: str) -> dict:
    payload = {
        "system": system,
        "prompt": prompt,
        "schema": _ANALYSIS_SCHEMA,
        "effort": "medium",
    }
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{BRIDGE_URL}/generate",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=BRIDGE_TIMEOUT) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:300]
        raise BridgeError(f"Bridge returned HTTP {e.code}: {detail}") from e
    except urllib.error.URLError as e:
        reason = e.reason
        if isinstance(reason, ConnectionRefusedError):
            raise BridgeError(
                f"Claude Bridge is not running at {BRIDGE_URL}. "
                "Start it with: python tools/claude/bridge.py"
            ) from e
        if isinstance(reason, (TimeoutError, OSError)) and "timed out" in str(reason).lower():
            raise BridgeError(
                f"Claude Bridge timed out after {BRIDGE_TIMEOUT}s"
            ) from e
        raise BridgeError(f"Bridge unreachable: {reason}") from e

    try:
        envelope = json.loads(raw)
    except json.JSONDecodeError as e:
        raise BridgeError(f"Bridge returned non-JSON: {raw[:200]}") from e

    if "output" not in envelope:
        raise BridgeError(f"Bridge response missing 'output': {raw[:200]}")

    output = envelope["output"]
    required = {"failure_analysis", "risk_assessment", "recommended_actions"}
    missing = required - output.keys()
    if missing:
        raise BridgeError(f"AI output missing fields: {sorted(missing)}")

    return output


def _build_markdown(data: dict, facts: dict, ai: dict) -> str:
    project = data.get("project", "Unknown")
    framework = data.get("framework", "Unknown")
    exec_id = facts["execution_id"]
    total = facts["total"]
    passed = facts["passed"]
    failed = facts["failed"]
    skipped = facts["skipped"]
    pct = facts["pass_percentage"]

    lines = [
        f"# QA Automation Report",
        f"",
        f"**Project:** {project}  ",
        f"**Framework:** {framework}  ",
        f"**Execution ID:** {exec_id}  ",
        f"",
        f"---",
        f"",
        f"## Executive Summary (Confirmed Facts)",
        f"",
        f"| Metric | Value |",
        f"|--------|-------|",
        f"| Total Tests | {total} |",
        f"| Passed | {passed} |",
        f"| Failed | {failed} |",
        f"| Skipped | {skipped} |",
        f"| Pass Rate | {pct:.1f}% |",
        f"",
    ]

    if facts["failed_tests"]:
        lines += [
            f"## Failed Tests (Confirmed Facts)",
            f"",
            f"| Test ID | Test Name |",
            f"|---------|-----------|",
        ]
        for t in facts["failed_tests"]:
            lines.append(f"| {t['id']} | {t['name']} |")
        lines.append("")

    if facts["skipped_tests"]:
        lines += [
            f"## Skipped Tests (Confirmed Facts)",
            f"",
            f"| Test ID | Test Name |",
            f"|---------|-----------|",
        ]
        for t in facts["skipped_tests"]:
            lines.append(f"| {t['id']} | {t['name']} |")
        lines.append("")

    lines += [
        f"---",
        f"",
        f"## AI Analysis",
        f"",
        f"> WARNING: The following section is AI-generated. Hypotheses are plausible but **unverified**.",
        f"> No stack traces or logs were provided. Treat as a starting point for investigation.",
        f"",
        f"### Failure Analysis",
        f"",
    ]

    for item in ai["failure_analysis"]:
        lines += [
            f"**{item['test_id']} — {item['test_name']}**",
            f"",
            f"- {item['hypothesis']}",
            f"- Confidence: `{item['confidence']}`",
            f"",
        ]

    if not ai["failure_analysis"]:
        lines.append("No failed tests to analyse.\n")

    lines += [
        f"### Risk Assessment",
        f"",
        ai["risk_assessment"],
        f"",
        f"### Recommended Actions",
        f"",
    ]
    for i, action in enumerate(ai["recommended_actions"], 1):
        lines.append(f"{i}. {action}")

    lines += [
        f"",
        f"---",
        f"",
        f"*Generated by BJIT Automation MCP Server · Claude AI analysis.*  ",
        f"*AI section = hypotheses from test names/statuses only — no logs were analysed.*",
    ]
    return "\n".join(lines)


def generate_qa_report(execution_id: str) -> dict:
    """Generate an AI-powered QA report for an automation execution.

    Loads verified test results from local data, calls the Claude Code
    Bridge for hypothesis generation, and returns a structured report
    that clearly separates confirmed facts from AI analysis.
    """
    data = load_test_data()

    if data.get("execution_id") != execution_id:
        raise ValueError(
            f"Execution '{execution_id}' not found. "
            f"Available: {data.get('execution_id')}"
        )

    failed_tests = [t for t in data["tests"] if t["status"] == "FAILED"]
    skipped_tests = [t for t in data["tests"] if t["status"] == "SKIPPED"]
    total = data["total"]
    passed = data["passed"]
    pass_pct = round(passed / total * 100, 1) if total else 0.0

    facts = {
        "execution_id": execution_id,
        "project": data.get("project"),
        "total": total,
        "passed": passed,
        "failed": data["failed"],
        "skipped": data["skipped"],
        "pass_percentage": pass_pct,
        "failed_tests": [{"id": t["id"], "name": t["name"]} for t in failed_tests],
        "skipped_tests": [{"id": t["id"], "name": t["name"]} for t in skipped_tests],
    }

    prompt_data = {
        "execution_id": execution_id,
        "project": data.get("project"),
        "framework": data.get("framework"),
        "total": total,
        "passed": passed,
        "failed": data["failed"],
        "skipped": data["skipped"],
        "pass_percentage": pass_pct,
        "failed_tests": [{"id": t["id"], "name": t["name"]} for t in failed_tests],
        "skipped_tests": [{"id": t["id"], "name": t["name"]} for t in skipped_tests],
    }

    user_prompt = (
        "Analyse the following verified automation execution data and return "
        "structured analysis as specified.\n\n"
        f"```json\n{json.dumps(prompt_data, indent=2)}\n```"
    )

    ai = _call_bridge(_SYSTEM_PROMPT, user_prompt)
    report_md = _build_markdown(data, facts, ai)

    return {
        "execution_id": execution_id,
        "facts": facts,
        "ai_analysis": ai,
        "report": report_md,
    }
