"""Tests for src/mcp_learning/github_tools.py.

All tests mock github.Github — no real GitHub API calls are made.
No real issues are created.
"""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from github import (
    BadCredentialsException,
    GithubException,
    RateLimitExceededException,
    UnknownObjectException,
)

from mcp_learning.github_tools import (
    GitHubError,
    _classify,
    _recommendation,
    create_github_issue,
    investigate_failed_test,
    search_github_issues,
    search_github_pull_requests,
)

# ---------------------------------------------------------------------------
# Shared test data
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

_TS = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _mock_issue(number, title, state="open", is_pr=False, merged_at=None, labels=None):
    item = MagicMock()
    item.number = number
    item.title = title
    item.state = state
    item.html_url = f"https://github.com/thanvir-ahmed-bjit/bjit-academy-mcp-project/issues/{number}"
    item.created_at = _TS
    item.labels = []
    for lbl_name in (labels or []):
        lbl = MagicMock()
        lbl.name = lbl_name
        item.labels.append(lbl)
    if is_pr:
        pr_part = MagicMock()
        pr_part.merged_at = merged_at
        item.pull_request = pr_part
    else:
        item.pull_request = None
    return item


def _mock_search(items, total=None):
    mock_list = MagicMock()
    mock_list.totalCount = total if total is not None else len(items)
    mock_list.__iter__ = lambda s: iter(items)
    return mock_list


def _make_github(issue_items=None, pr_items=None):
    """Return a mock Github client whose search_issues respects is:issue/is:pr."""
    mock_g = MagicMock()

    def _search(query, **kwargs):
        if "is:pr" in query:
            return _mock_search(pr_items or [])
        return _mock_search(issue_items or [])

    mock_g.search_issues.side_effect = _search
    return mock_g


# ---------------------------------------------------------------------------
# search_github_issues
# ---------------------------------------------------------------------------

class TestSearchGithubIssues:

    @patch("mcp_learning.github_tools._get_client")
    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    def test_returns_matching_open_issue(self, _data, mock_client):
        issue = _mock_issue(42, "TC-005 shopping cart broken", state="open")
        mock_client.return_value = _make_github(issue_items=[issue])
        result = search_github_issues("TC-005", "Verify shopping cart")
        assert result["total_count"] == 1
        assert result["issues"][0]["number"] == 42
        assert result["issues"][0]["state"] == "open"

    @patch("mcp_learning.github_tools._get_client")
    def test_returns_empty_when_no_issues(self, mock_client):
        mock_client.return_value = _make_github(issue_items=[])
        result = search_github_issues("TC-999", "Non-existent test")
        assert result["total_count"] == 0
        assert result["issues"] == []

    @patch("mcp_learning.github_tools._get_client")
    def test_returns_closed_issue(self, mock_client):
        issue = _mock_issue(10, "TC-005 old bug", state="closed")
        mock_client.return_value = _make_github(issue_items=[issue])
        result = search_github_issues("TC-005", "Verify shopping cart")
        assert result["issues"][0]["state"] == "closed"

    @patch("mcp_learning.github_tools._get_client")
    def test_includes_labels_in_result(self, mock_client):
        issue = _mock_issue(5, "TC-005 bug", labels=["bug", "automation"])
        mock_client.return_value = _make_github(issue_items=[issue])
        result = search_github_issues("TC-005", "Verify shopping cart")
        assert "bug" in result["issues"][0]["labels"]

    @patch("mcp_learning.github_tools.os.environ.get", return_value="")
    def test_missing_token_raises_github_error(self, _env):
        with pytest.raises(GitHubError, match="GITHUB_TOKEN"):
            search_github_issues("TC-005", "Verify shopping cart")

    @patch("mcp_learning.github_tools._get_client")
    def test_bad_credentials_raises_github_error(self, mock_client):
        mock_g = MagicMock()
        mock_g.search_issues.side_effect = BadCredentialsException(401, "Bad credentials", {})
        mock_client.return_value = mock_g
        with pytest.raises(GitHubError, match="authentication failed"):
            search_github_issues("TC-005", "Verify shopping cart")

    @patch("mcp_learning.github_tools._get_client")
    def test_rate_limit_raises_github_error(self, mock_client):
        mock_g = MagicMock()
        mock_g.search_issues.side_effect = RateLimitExceededException(403, "rate limit", {})
        mock_client.return_value = mock_g
        with pytest.raises(GitHubError, match="rate limit"):
            search_github_issues("TC-005", "Verify shopping cart")


# ---------------------------------------------------------------------------
# search_github_pull_requests
# ---------------------------------------------------------------------------

class TestSearchGithubPullRequests:

    @patch("mcp_learning.github_tools._get_client")
    def test_returns_merged_pr(self, mock_client):
        pr = _mock_issue(15, "Fix TC-005 cart selector", state="closed", is_pr=True, merged_at=_TS)
        mock_client.return_value = _make_github(pr_items=[pr])
        result = search_github_pull_requests("TC-005", "Verify shopping cart")
        assert result["pull_requests"][0]["merged"] is True
        assert result["pull_requests"][0]["merged_at"] is not None

    @patch("mcp_learning.github_tools._get_client")
    def test_returns_open_pr(self, mock_client):
        pr = _mock_issue(20, "WIP: fix cart", state="open", is_pr=True, merged_at=None)
        mock_client.return_value = _make_github(pr_items=[pr])
        result = search_github_pull_requests("TC-005", "Verify shopping cart")
        assert result["pull_requests"][0]["merged"] is False
        assert result["pull_requests"][0]["state"] == "open"

    @patch("mcp_learning.github_tools._get_client")
    def test_returns_empty_when_no_prs(self, mock_client):
        mock_client.return_value = _make_github(pr_items=[])
        result = search_github_pull_requests("TC-005", "Verify shopping cart")
        assert result["total_count"] == 0
        assert result["pull_requests"] == []


# ---------------------------------------------------------------------------
# investigate_failed_test
# ---------------------------------------------------------------------------

class TestInvestigateFailedTest:

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    @patch("mcp_learning.github_tools._get_client")
    def test_existing_open_issue_found(self, mock_client, _data):
        issue = _mock_issue(42, "TC-005 cart broken", state="open")
        mock_client.return_value = _make_github(issue_items=[issue])
        result = investigate_failed_test("TC-005", "EXEC-20261214-001")
        assert result["status"] == "existing_issue_found"
        assert result["ready_to_create_issue"] is False
        assert result["existing_issues"][0]["number"] == 42

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    @patch("mcp_learning.github_tools._get_client")
    def test_possible_duplicate_closed_issue(self, mock_client, _data):
        issue = _mock_issue(5, "TC-005 old", state="closed")
        mock_client.return_value = _make_github(issue_items=[issue])
        result = investigate_failed_test("TC-005", "EXEC-20261214-001")
        assert result["status"] == "possible_duplicate"
        assert result["ready_to_create_issue"] is False

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    @patch("mcp_learning.github_tools._get_client")
    def test_potential_fix_merged_pr(self, mock_client, _data):
        pr = _mock_issue(15, "Fix cart selector", state="closed", is_pr=True, merged_at=_TS)
        mock_client.return_value = _make_github(pr_items=[pr])
        result = investigate_failed_test("TC-005", "EXEC-20261214-001")
        assert result["status"] == "potential_fix_merged"
        assert result["ready_to_create_issue"] is False
        assert result["related_prs"][0]["merged"] is True

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    @patch("mcp_learning.github_tools._get_client")
    def test_related_open_pr_found(self, mock_client, _data):
        pr = _mock_issue(20, "WIP: fix cart", state="open", is_pr=True, merged_at=None)
        mock_client.return_value = _make_github(pr_items=[pr])
        result = investigate_failed_test("TC-005", "EXEC-20261214-001")
        assert result["status"] == "related_pr_found"

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    @patch("mcp_learning.github_tools._get_client")
    def test_no_matching_issue(self, mock_client, _data):
        mock_client.return_value = _make_github()
        result = investigate_failed_test("TC-005", "EXEC-20261214-001")
        assert result["status"] == "no_matching_issue"
        assert result["ready_to_create_issue"] is True

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    def test_wrong_execution_id_raises(self, _data):
        with pytest.raises(ValueError, match="not found"):
            investigate_failed_test("TC-005", "EXEC-WRONG-999")

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    def test_unknown_test_id_raises(self, _data):
        with pytest.raises(ValueError, match="not found"):
            investigate_failed_test("TC-999", "EXEC-20261214-001")

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    @patch("mcp_learning.github_tools._get_client")
    def test_non_failed_test_returns_not_applicable(self, mock_client, _data):
        mock_client.return_value = _make_github()
        result = investigate_failed_test("TC-009", "EXEC-20261214-001")
        assert result["status"] == "not_applicable"
        assert result["ready_to_create_issue"] is False

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    @patch("mcp_learning.github_tools._get_client")
    def test_result_has_recommendation(self, mock_client, _data):
        mock_client.return_value = _make_github()
        result = investigate_failed_test("TC-005", "EXEC-20261214-001")
        assert "recommendation" in result
        assert len(result["recommendation"]) > 0

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    @patch("mcp_learning.github_tools._get_client")
    def test_open_issue_takes_priority_over_merged_pr(self, mock_client, _data):
        """Open issue should win over a merged PR in classification."""
        issue = _mock_issue(42, "TC-005 open", state="open")
        pr = _mock_issue(15, "Fix cart", state="closed", is_pr=True, merged_at=_TS)
        mock_client.return_value = _make_github(issue_items=[issue], pr_items=[pr])
        result = investigate_failed_test("TC-005", "EXEC-20261214-001")
        assert result["status"] == "existing_issue_found"


# ---------------------------------------------------------------------------
# create_github_issue — approval gate
# ---------------------------------------------------------------------------

class TestCreateGithubIssueApproval:

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    def test_unconfirmed_returns_preview(self, _data):
        result = create_github_issue("TC-005", "EXEC-20261214-001", confirmed=False)
        assert result["created"] is False
        assert result["reason"] == "approval_required"
        assert "preview" in result
        assert "TC-005" in result["preview"]["title"]

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    def test_preview_body_contains_facts(self, _data):
        result = create_github_issue("TC-005", "EXEC-20261214-001", confirmed=False)
        body = result["preview"]["body"]
        assert "TC-005" in body
        assert "EXEC-20261214-001" in body
        assert "Verify shopping cart" in body

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    def test_preview_body_labels_hypothesis(self, _data):
        result = create_github_issue(
            "TC-005", "EXEC-20261214-001",
            confirmed=False,
            ai_hypothesis="[HYPOTHESIS] Cart state may not reset.",
        )
        body = result["preview"]["body"]
        assert "AI-Generated Hypothesis" in body
        assert "[HYPOTHESIS]" in body

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    def test_preview_body_no_invented_steps(self, _data):
        result = create_github_issue("TC-005", "EXEC-20261214-001", confirmed=False)
        body = result["preview"]["body"]
        assert "No stack traces" in body

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    def test_wrong_execution_id_raises(self, _data):
        with pytest.raises(ValueError, match="not found"):
            create_github_issue("TC-005", "EXEC-WRONG-999", confirmed=False)


# ---------------------------------------------------------------------------
# create_github_issue — duplicate prevention
# ---------------------------------------------------------------------------

class TestCreateGithubIssueDuplicatePrevention:

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    @patch("mcp_learning.github_tools._get_client")
    def test_blocks_creation_when_open_issue_exists(self, mock_client, _data):
        issue = _mock_issue(42, "TC-005 existing", state="open")
        mock_client.return_value = _make_github(issue_items=[issue])
        result = create_github_issue("TC-005", "EXEC-20261214-001", confirmed=True)
        assert result["created"] is False
        assert result["reason"] == "duplicate_prevented"
        assert result["existing_issue"]["number"] == 42

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    @patch("mcp_learning.github_tools._get_client")
    def test_allows_creation_when_no_open_issue(self, mock_client, _data):
        """No open issues → issue creation proceeds."""
        mock_repo = MagicMock()
        mock_created = MagicMock()
        mock_created.number = 99
        mock_created.html_url = "https://github.com/thanvir-ahmed-bjit/bjit-academy-mcp-project/issues/99"
        mock_created.title = "[Automation Failure] TC-005: Verify shopping cart"
        mock_repo.create_issue.return_value = mock_created

        mock_g = _make_github(issue_items=[])
        mock_g.get_repo.return_value = mock_repo
        mock_client.return_value = mock_g

        result = create_github_issue("TC-005", "EXEC-20261214-001", confirmed=True)
        assert result["created"] is True
        assert result["issue_number"] == 99
        assert "url" in result

    @patch("mcp_learning.github_tools.load_test_data", return_value=SAMPLE_DATA)
    @patch("mcp_learning.github_tools._get_client")
    def test_github_api_error_on_create_raises(self, mock_client, _data):
        mock_repo = MagicMock()
        mock_repo.create_issue.side_effect = GithubException(422, {"message": "Validation Failed"}, {})
        mock_g = _make_github(issue_items=[])
        mock_g.get_repo.return_value = mock_repo
        mock_client.return_value = mock_g
        with pytest.raises(GitHubError, match="422"):
            create_github_issue("TC-005", "EXEC-20261214-001", confirmed=True)


# ---------------------------------------------------------------------------
# Classification logic (pure unit tests)
# ---------------------------------------------------------------------------

class TestClassify:

    def test_open_issue_wins(self):
        status, _, ready = _classify(
            open_issues=[{"number": 1}],
            closed_issues=[],
            merged_prs=[],
            open_prs=[],
        )
        assert status == "existing_issue_found"
        assert ready is False

    def test_closed_issue_is_possible_duplicate(self):
        status, _, ready = _classify([], [{"number": 2}], [], [])
        assert status == "possible_duplicate"
        assert ready is False

    def test_merged_pr_is_potential_fix(self):
        status, _, ready = _classify([], [], [{"number": 3}], [])
        assert status == "potential_fix_merged"
        assert ready is False

    def test_open_pr_is_related(self):
        status, _, ready = _classify([], [], [], [{"number": 4}])
        assert status == "related_pr_found"
        assert ready is True

    def test_nothing_found_means_no_matching_issue(self):
        status, _, ready = _classify([], [], [], [])
        assert status == "no_matching_issue"
        assert ready is True

    def test_open_issue_takes_priority_over_all(self):
        status, _, _ = _classify(
            [{"number": 1}], [{"number": 2}], [{"number": 3}], [{"number": 4}]
        )
        assert status == "existing_issue_found"


# ---------------------------------------------------------------------------
# MCP registration
# ---------------------------------------------------------------------------

class TestMcpRegistration:

    def test_all_phase4_tools_registered(self):
        import main
        tool_names = {t.name for t in main.mcp._tool_manager.list_tools()}
        assert "search_github_issues" in tool_names
        assert "search_github_pull_requests" in tool_names
        assert "investigate_failed_test" in tool_names
        assert "create_github_issue" in tool_names

    def test_all_prior_tools_still_registered(self):
        import main
        tool_names = {t.name for t in main.mcp._tool_manager.list_tools()}
        assert {
            "get_test_summary",
            "get_failed_tests",
            "update_test_status",
            "generate_qa_report",
        }.issubset(tool_names)

    def test_t3_resources_still_registered(self):
        import main
        rm = main.mcp._resource_manager
        direct = set(rm._resources)
        templates = set(getattr(rm, "_templates", getattr(rm, "_resource_templates", {})))
        assert "automation://test-results" in direct
        assert "automation://test-results/{test_id}" in templates
