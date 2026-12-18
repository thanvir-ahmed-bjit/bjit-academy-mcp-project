"""Tests for src/mcp_learning/claude_tool.py.

All tests mock urllib.request.urlopen and load_test_data.
No real bridge or Claude CLI calls are made.
"""

import io
import json
import urllib.error
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

from mcp_learning.claude_tool import BridgeError, _call_bridge, generate_qa_report

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

SAMPLE_DATA = {
    "project": "BJIT Automation",
    "framework": "Playwright Java",
    "execution_id": "EXEC-20261214-001",
    "total": 10,
    "passed": 8,
    "failed": 1,
    "skipped": 1,
    "tests": [
        {"id": "TC-001", "name": "Login with valid credentials", "status": "PASSED"},
        {"id": "TC-005", "name": "Verify shopping cart", "status": "FAILED"},
        {"id": "TC-009", "name": "Verify order history", "status": "SKIPPED"},
    ],
}

BRIDGE_AI_OUTPUT = {
    "failure_analysis": [
        {
            "test_id": "TC-005",
            "test_name": "Verify shopping cart",
            "hypothesis": "[HYPOTHESIS] Cart state may not be reset between test runs.",
            "confidence": "medium",
        }
    ],
    "risk_assessment": "One critical user journey (checkout) is at risk.",
    "recommended_actions": [
        "Re-run TC-005 in isolation to confirm reproducibility.",
        "Review cart session management code.",
    ],
}

BRIDGE_ENVELOPE = {
    "output": BRIDGE_AI_OUTPUT,
    "model": "claude-sonnet-4-6",
    "ms": 2000,
    "usage": {"input": 500, "output": 100},
}


@contextmanager
def _mock_urlopen(response_dict: dict):
    """Context manager that mocks urlopen to return a JSON response."""
    raw = json.dumps(response_dict).encode()
    mock_resp = MagicMock()
    mock_resp.read.return_value = raw
    mock_resp.__enter__ = lambda s: s
    mock_resp.__exit__ = MagicMock(return_value=False)
    with patch("urllib.request.urlopen", return_value=mock_resp):
        yield


# ---------------------------------------------------------------------------
# _call_bridge: success
# ---------------------------------------------------------------------------

class TestCallBridgeSuccess:

    def test_returns_ai_output_on_200(self):
        with _mock_urlopen(BRIDGE_ENVELOPE):
            result = _call_bridge("system", "prompt")
        assert result["failure_analysis"][0]["test_id"] == "TC-005"
        assert result["risk_assessment"] == "One critical user journey (checkout) is at risk."

    def test_passes_correct_content_type(self):
        with _mock_urlopen(BRIDGE_ENVELOPE) as _:
            with patch("urllib.request.urlopen") as mock_open:
                raw = json.dumps(BRIDGE_ENVELOPE).encode()
                r = MagicMock()
                r.read.return_value = raw
                r.__enter__ = lambda s: s
                r.__exit__ = MagicMock(return_value=False)
                mock_open.return_value = r
                _call_bridge("system", "prompt")
                req = mock_open.call_args[0][0]
                assert req.get_header("Content-type") == "application/json"


# ---------------------------------------------------------------------------
# _call_bridge: bridge unavailable
# ---------------------------------------------------------------------------

class TestCallBridgeUnavailable:

    def test_connection_refused_raises_bridge_error(self):
        with patch(
            "urllib.request.urlopen",
            side_effect=urllib.error.URLError(ConnectionRefusedError()),
        ):
            with pytest.raises(BridgeError, match="not running"):
                _call_bridge("system", "prompt")

    def test_timeout_raises_bridge_error(self):
        with patch(
            "urllib.request.urlopen",
            side_effect=urllib.error.URLError(TimeoutError("timed out")),
        ):
            with pytest.raises(BridgeError, match="timed out"):
                _call_bridge("system", "prompt")

    def test_http_502_raises_bridge_error(self):
        err = urllib.error.HTTPError(
            url="http://127.0.0.1:8791/generate",
            code=502,
            msg="Bad Gateway",
            hdrs={},
            fp=io.BytesIO(b'{"error":"claude not signed in"}'),
        )
        with patch("urllib.request.urlopen", side_effect=err):
            with pytest.raises(BridgeError, match="502"):
                _call_bridge("system", "prompt")

    def test_non_json_response_raises_bridge_error(self):
        mock_resp = MagicMock()
        mock_resp.read.return_value = b"not json at all"
        mock_resp.__enter__ = lambda s: s
        mock_resp.__exit__ = MagicMock(return_value=False)
        with patch("urllib.request.urlopen", return_value=mock_resp):
            with pytest.raises(BridgeError, match="non-JSON"):
                _call_bridge("system", "prompt")

    def test_missing_output_key_raises_bridge_error(self):
        with _mock_urlopen({"model": "x", "ms": 1}):
            with pytest.raises(BridgeError, match="missing 'output'"):
                _call_bridge("system", "prompt")

    def test_missing_ai_fields_raises_bridge_error(self):
        incomplete = {"output": {"failure_analysis": []}}  # missing risk/actions
        with _mock_urlopen(incomplete):
            with pytest.raises(BridgeError, match="missing fields"):
                _call_bridge("system", "prompt")


# ---------------------------------------------------------------------------
# generate_qa_report: facts are computed from data, not AI
# ---------------------------------------------------------------------------

class TestGenerateQaReportFacts:

    @patch("mcp_learning.claude_tool.load_test_data", return_value=SAMPLE_DATA)
    def test_pass_percentage_computed_from_data(self, _mock_data):
        with _mock_urlopen(BRIDGE_ENVELOPE):
            result = generate_qa_report("EXEC-20261214-001")
        assert result["facts"]["pass_percentage"] == 80.0

    @patch("mcp_learning.claude_tool.load_test_data", return_value=SAMPLE_DATA)
    def test_failed_tests_sourced_from_data(self, _mock_data):
        with _mock_urlopen(BRIDGE_ENVELOPE):
            result = generate_qa_report("EXEC-20261214-001")
        assert result["facts"]["failed_tests"] == [{"id": "TC-005", "name": "Verify shopping cart"}]

    @patch("mcp_learning.claude_tool.load_test_data", return_value=SAMPLE_DATA)
    def test_skipped_tests_sourced_from_data(self, _mock_data):
        with _mock_urlopen(BRIDGE_ENVELOPE):
            result = generate_qa_report("EXEC-20261214-001")
        assert result["facts"]["skipped_tests"] == [{"id": "TC-009", "name": "Verify order history"}]

    @patch("mcp_learning.claude_tool.load_test_data", return_value=SAMPLE_DATA)
    def test_counts_match_data(self, _mock_data):
        with _mock_urlopen(BRIDGE_ENVELOPE):
            result = generate_qa_report("EXEC-20261214-001")
        f = result["facts"]
        assert f["total"] == 10
        assert f["passed"] == 8
        assert f["failed"] == 1
        assert f["skipped"] == 1


# ---------------------------------------------------------------------------
# generate_qa_report: execution_id validation
# ---------------------------------------------------------------------------

class TestGenerateQaReportValidation:

    @patch("mcp_learning.claude_tool.load_test_data", return_value=SAMPLE_DATA)
    def test_wrong_execution_id_raises_value_error(self, _mock_data):
        with pytest.raises(ValueError, match="not found"):
            generate_qa_report("EXEC-NONEXISTENT-999")

    @patch("mcp_learning.claude_tool.load_test_data", return_value=SAMPLE_DATA)
    def test_correct_execution_id_succeeds(self, _mock_data):
        with _mock_urlopen(BRIDGE_ENVELOPE):
            result = generate_qa_report("EXEC-20261214-001")
        assert result["execution_id"] == "EXEC-20261214-001"


# ---------------------------------------------------------------------------
# generate_qa_report: report structure
# ---------------------------------------------------------------------------

class TestGenerateQaReportStructure:

    @patch("mcp_learning.claude_tool.load_test_data", return_value=SAMPLE_DATA)
    def test_result_has_required_keys(self, _mock_data):
        with _mock_urlopen(BRIDGE_ENVELOPE):
            result = generate_qa_report("EXEC-20261214-001")
        assert "execution_id" in result
        assert "facts" in result
        assert "ai_analysis" in result
        assert "report" in result

    @patch("mcp_learning.claude_tool.load_test_data", return_value=SAMPLE_DATA)
    def test_report_is_markdown_string(self, _mock_data):
        with _mock_urlopen(BRIDGE_ENVELOPE):
            result = generate_qa_report("EXEC-20261214-001")
        assert isinstance(result["report"], str)
        assert "# QA Automation Report" in result["report"]

    @patch("mcp_learning.claude_tool.load_test_data", return_value=SAMPLE_DATA)
    def test_report_contains_execution_id(self, _mock_data):
        with _mock_urlopen(BRIDGE_ENVELOPE):
            result = generate_qa_report("EXEC-20261214-001")
        assert "EXEC-20261214-001" in result["report"]

    @patch("mcp_learning.claude_tool.load_test_data", return_value=SAMPLE_DATA)
    def test_report_labels_ai_section_as_hypotheses(self, _mock_data):
        with _mock_urlopen(BRIDGE_ENVELOPE):
            result = generate_qa_report("EXEC-20261214-001")
        report = result["report"]
        assert "AI Analysis" in report
        assert "unverified" in report.lower() or "hypothesis" in report.lower() or "hypothes" in report.lower()

    @patch("mcp_learning.claude_tool.load_test_data", return_value=SAMPLE_DATA)
    def test_report_contains_failed_test_name(self, _mock_data):
        with _mock_urlopen(BRIDGE_ENVELOPE):
            result = generate_qa_report("EXEC-20261214-001")
        assert "Verify shopping cart" in result["report"]

    @patch("mcp_learning.claude_tool.load_test_data", return_value=SAMPLE_DATA)
    def test_ai_analysis_passed_through(self, _mock_data):
        with _mock_urlopen(BRIDGE_ENVELOPE):
            result = generate_qa_report("EXEC-20261214-001")
        assert result["ai_analysis"]["risk_assessment"] == BRIDGE_AI_OUTPUT["risk_assessment"]


# ---------------------------------------------------------------------------
# generate_qa_report: bridge error propagation
# ---------------------------------------------------------------------------

class TestGenerateQaReportBridgeErrors:

    @patch("mcp_learning.claude_tool.load_test_data", return_value=SAMPLE_DATA)
    def test_bridge_unavailable_raises_bridge_error(self, _mock_data):
        with patch(
            "urllib.request.urlopen",
            side_effect=urllib.error.URLError(ConnectionRefusedError()),
        ):
            with pytest.raises(BridgeError, match="not running"):
                generate_qa_report("EXEC-20261214-001")


# ---------------------------------------------------------------------------
# MCP tool registration
# ---------------------------------------------------------------------------

class TestMcpRegistration:

    def test_generate_qa_report_registered(self):
        import main
        tool_names = {t.name for t in main.mcp._tool_manager.list_tools()}
        assert "generate_qa_report" in tool_names

    def test_t1_tools_still_registered(self):
        import main
        tool_names = {t.name for t in main.mcp._tool_manager.list_tools()}
        assert {"get_test_summary", "get_failed_tests", "update_test_status"}.issubset(tool_names)

    def test_t3_prompt_still_registered(self):
        import main
        prompt_names = set(main.mcp._prompt_manager._prompts)
        assert "analyze_test_results" in prompt_names

    def test_t3_resources_still_registered(self):
        import main
        rm = main.mcp._resource_manager
        direct = set(rm._resources)
        templates = set(getattr(rm, "_templates", getattr(rm, "_resource_templates", {})))
        assert "automation://test-results" in direct
        assert "automation://test-results/{test_id}" in templates
