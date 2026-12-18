"""GitHub integration for the BJIT Automation MCP Server.

Provides four MCP tools:
  - search_github_issues        — find existing defect reports
  - search_github_pull_requests — find related fix PRs
  - investigate_failed_test     — combined investigation with classification
  - create_github_issue         — create an issue after explicit user approval

Configuration via environment variables (never hardcoded):
  GITHUB_TOKEN        — fine-grained PAT (required at call time)
  GITHUB_REPO_OWNER   — repository owner (default: thanvir-ahmed-bjit)
  GITHUB_REPO_NAME    — repository name  (default: bjit-academy-mcp-project)
  GITHUB_SEARCH_LIMIT — max results per search (default: 10)
"""

import os

from github import (
    BadCredentialsException,
    Github,
    GithubException,
    RateLimitExceededException,
    UnknownObjectException,
)

from mcp_learning.tools import load_test_data

GITHUB_OWNER = os.environ.get("GITHUB_REPO_OWNER", "thanvir-ahmed-bjit")
GITHUB_REPO_NAME = os.environ.get("GITHUB_REPO_NAME", "bjit-academy-mcp-project")
_SEARCH_LIMIT = int(os.environ.get("GITHUB_SEARCH_LIMIT", "10"))


class GitHubError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _get_client() -> Github:
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        raise GitHubError(
            "GITHUB_TOKEN environment variable is not set. "
            "Create a fine-grained PAT with 'issues: read/write' and "
            "'pull_requests: read' permissions and set it in your environment."
        )
    return Github(token)


def _handle_github_exc(e: GithubException) -> None:
    """Re-raise GithubException as GitHubError with a human-readable message."""
    if isinstance(e, BadCredentialsException):
        raise GitHubError(
            "GitHub authentication failed. Check GITHUB_TOKEN is valid."
        ) from e
    if isinstance(e, RateLimitExceededException):
        raise GitHubError(
            "GitHub API rate limit exceeded. Try again in a minute."
        ) from e
    if isinstance(e, UnknownObjectException):
        raise GitHubError(
            f"Repository '{GITHUB_OWNER}/{GITHUB_REPO_NAME}' not found "
            "or token lacks access."
        ) from e
    raise GitHubError(f"GitHub API error {e.status}: {e.data}") from e


def _item_to_issue_dict(item) -> dict:
    return {
        "number": item.number,
        "title": item.title,
        "state": item.state,
        "url": item.html_url,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "labels": [lbl.name for lbl in (item.labels or [])],
    }


def _item_to_pr_dict(item) -> dict:
    pr_part = getattr(item, "pull_request", None)
    merged = False
    merged_at = None
    if pr_part is not None:
        merged_at_val = getattr(pr_part, "merged_at", None)
        merged = merged_at_val is not None
        merged_at = merged_at_val.isoformat() if merged_at_val else None
    return {
        "number": item.number,
        "title": item.title,
        "state": item.state,
        "url": item.html_url,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "merged": merged,
        "merged_at": merged_at,
    }


def _run_issue_search(client: Github, test_id: str, test_name: str) -> tuple[int, list[dict]]:
    q = f'"{test_id}" repo:{GITHUB_OWNER}/{GITHUB_REPO_NAME} is:issue'
    try:
        results = client.search_issues(query=q)
        total = results.totalCount
        items = []
        for item in results:
            if len(items) >= _SEARCH_LIMIT:
                break
            items.append(_item_to_issue_dict(item))
        return total, items
    except GithubException as e:
        _handle_github_exc(e)
    return 0, []  # unreachable but satisfies type checker


def _run_pr_search(client: Github, test_id: str, test_name: str) -> tuple[int, list[dict]]:
    q = f'"{test_id}" repo:{GITHUB_OWNER}/{GITHUB_REPO_NAME} is:pr'
    try:
        results = client.search_issues(query=q)
        total = results.totalCount
        items = []
        for item in results:
            if len(items) >= _SEARCH_LIMIT:
                break
            items.append(_item_to_pr_dict(item))
        return total, items
    except GithubException as e:
        _handle_github_exc(e)
    return 0, []


def _build_issue_body(test: dict, data: dict, execution_id: str, ai_hypothesis: str) -> str:
    project = data.get("project", "Unknown")
    framework = data.get("framework", "Unknown")
    lines = [
        "## Automation Test Failure Report",
        "",
        f"**Test ID:** {test['id']}  ",
        f"**Test Name:** {test['name']}  ",
        f"**Status:** {test['status']}  ",
        f"**Execution ID:** {execution_id}  ",
        f"**Project:** {project}  ",
        f"**Framework:** {framework}  ",
        "",
        "---",
        "",
        "## Observed Facts (Confirmed)",
        "",
        "| Field | Value |",
        "|-------|-------|",
        f"| Test ID | `{test['id']}` |",
        f"| Test Name | {test['name']} |",
        f"| Status | {test['status']} |",
        f"| Execution ID | `{execution_id}` |",
        f"| Project | {project} |",
        f"| Framework | {framework} |",
        "",
    ]

    if ai_hypothesis:
        lines += [
            "## AI-Generated Hypothesis (Unverified)",
            "",
            (
                "> The following is AI-generated analysis based on test names and "
                "statuses only. No logs or stack traces were analysed. "
                "Treat as a starting point for investigation."
            ),
            "",
            ai_hypothesis,
            "",
        ]

    lines += [
        "---",
        "",
        "## Reproduction",
        "",
        "> No stack traces or error logs were provided with this execution report.",
        (
            f"> To reproduce, re-run `{test['id']} — {test['name']}` "
            f"in the {framework} suite against the same test environment."
        ),
        "",
        "---",
        "",
        "*Reported by BJIT Automation MCP Server.*  ",
        "*Facts sourced directly from automation execution data.*  ",
        "*AI hypothesis (if present) is unverified — treat as a starting point only.*",
    ]
    return "\n".join(lines)


def _classify(open_issues: list, closed_issues: list, merged_prs: list, open_prs: list) -> tuple[str, str, bool]:
    """Return (status, summary, ready_to_create_issue)."""
    if open_issues:
        return (
            "existing_issue_found",
            f"Found {len(open_issues)} open issue(s) matching this failure.",
            False,
        )
    if closed_issues:
        return (
            "possible_duplicate",
            (
                f"Found {len(closed_issues)} closed issue(s). "
                "The defect may have been addressed previously."
            ),
            False,
        )
    if merged_prs:
        return (
            "potential_fix_merged",
            (
                f"Found {len(merged_prs)} merged PR(s). "
                "A fix may have been applied but is not guaranteed to resolve this failure."
            ),
            False,
        )
    if open_prs:
        return (
            "related_pr_found",
            f"Found {len(open_prs)} open PR(s) — a fix may be in progress.",
            True,
        )
    return (
        "no_matching_issue",
        "No existing issues or PRs found for this failure.",
        True,
    )


def _recommendation(status: str, issues: list, prs: list, test_id: str) -> str:
    if status == "existing_issue_found" and issues:
        i = issues[0]
        return (
            f"An open issue already exists: #{i['number']} — {i['title']} ({i['url']}). "
            "Update or comment on it rather than creating a duplicate."
        )
    if status == "possible_duplicate" and issues:
        i = issues[0]
        return (
            f"Closed issue #{i['number']} — {i['title']} may be related. "
            "Review whether this is a regression before creating a new issue."
        )
    if status == "potential_fix_merged" and prs:
        p = prs[0]
        return (
            f"Merged PR #{p['number']} — {p['title']} may address this. "
            "Verify whether the fix is deployed and re-run the test."
        )
    if status == "related_pr_found" and prs:
        p = prs[0]
        return (
            f"Open PR #{p['number']} — {p['title']} may be related. "
            "Consider linking a tracking issue."
        )
    return (
        f"No existing coverage found for {test_id}. "
        "Use create_github_issue to file a new defect report."
    )


# ---------------------------------------------------------------------------
# Public MCP tool functions
# ---------------------------------------------------------------------------

def search_github_issues(test_id: str, test_name: str, extra_keywords: str = "") -> dict:
    """Search GitHub issues for existing defects related to a failed test.

    Returns issue number, title, state, URL, created date, and labels.
    Searches both open and closed issues.
    """
    client = _get_client()
    total, items = _run_issue_search(client, test_id, test_name)
    return {
        "query": f'"{test_id}" repo:{GITHUB_OWNER}/{GITHUB_REPO_NAME} is:issue',
        "total_count": total,
        "returned": len(items),
        "issues": items,
    }


def search_github_pull_requests(test_id: str, test_name: str) -> dict:
    """Search GitHub pull requests related to a failed test.

    Returns PR number, title, state, merge status, URL and dates.
    Does not assume a merged PR has fixed the failure.
    """
    client = _get_client()
    total, items = _run_pr_search(client, test_id, test_name)
    return {
        "query": f'"{test_id}" repo:{GITHUB_OWNER}/{GITHUB_REPO_NAME} is:pr',
        "total_count": total,
        "returned": len(items),
        "pull_requests": items,
    }


def investigate_failed_test(test_id: str, execution_id: str) -> dict:
    """Investigate a failed test against existing GitHub issues and PRs.

    Loads verified facts from the execution data, searches GitHub for
    matching issues and PRs, and returns a classified investigation result:

      existing_issue_found  — open issue already tracks this failure
      possible_duplicate    — closed issue may have covered this
      potential_fix_merged  — merged PR may (but is not guaranteed to) fix it
      related_pr_found      — open PR may be addressing it
      no_matching_issue     — nothing found; creating an issue is appropriate
      investigation_inconclusive — unclear signals

    ready_to_create_issue indicates whether create_github_issue is appropriate.
    """
    data = load_test_data()
    if data.get("execution_id") != execution_id:
        raise ValueError(
            f"Execution '{execution_id}' not found. "
            f"Available: {data.get('execution_id')}"
        )

    test = next((t for t in data["tests"] if t["id"] == test_id), None)
    if test is None:
        raise ValueError(
            f"Test '{test_id}' not found in execution '{execution_id}'."
        )
    if test["status"] != "FAILED":
        return {
            "test_id": test_id,
            "test_name": test["name"],
            "execution_id": execution_id,
            "status": "not_applicable",
            "summary": f"Test {test_id} has status '{test['status']}', not FAILED.",
            "ready_to_create_issue": False,
        }

    client = _get_client()
    _, issues = _run_issue_search(client, test_id, test["name"])
    _, prs = _run_pr_search(client, test_id, test["name"])

    open_issues = [i for i in issues if i["state"] == "open"]
    closed_issues = [i for i in issues if i["state"] != "open"]
    merged_prs = [p for p in prs if p.get("merged")]
    open_prs = [p for p in prs if not p.get("merged") and p["state"] == "open"]

    status, summary, ready = _classify(open_issues, closed_issues, merged_prs, open_prs)

    return {
        "test_id": test_id,
        "test_name": test["name"],
        "execution_id": execution_id,
        "status": status,
        "summary": summary,
        "existing_issues": issues,
        "related_prs": prs,
        "ready_to_create_issue": ready,
        "recommendation": _recommendation(status, issues, prs, test_id),
    }


def create_github_issue(
    test_id: str,
    execution_id: str,
    confirmed: bool = False,
    ai_hypothesis: str = "",
) -> dict:
    """Create a GitHub Issue for a failed test after explicit user approval.

    When confirmed=False (default), returns a preview of the issue that
    would be created so the user can review before committing.

    When confirmed=True, performs a duplicate check first; if an open
    issue already exists the creation is blocked and the existing issue
    is returned. Otherwise the issue is created.

    Never creates duplicate issues automatically.
    """
    data = load_test_data()
    if data.get("execution_id") != execution_id:
        raise ValueError(
            f"Execution '{execution_id}' not found. "
            f"Available: {data.get('execution_id')}"
        )
    test = next((t for t in data["tests"] if t["id"] == test_id), None)
    if test is None:
        raise ValueError(
            f"Test '{test_id}' not found in execution '{execution_id}'."
        )

    title = f"[Automation Failure] {test_id}: {test['name']}"
    body = _build_issue_body(test, data, execution_id, ai_hypothesis)

    if not confirmed:
        return {
            "created": False,
            "reason": "approval_required",
            "message": (
                "Review the issue preview below, then call "
                "create_github_issue with confirmed=True to file it."
            ),
            "preview": {"title": title, "body": body},
        }

    # Duplicate check before creating
    client = _get_client()
    _, existing = _run_issue_search(client, test_id, test["name"])
    open_matches = [i for i in existing if i["state"] == "open"]
    if open_matches:
        return {
            "created": False,
            "reason": "duplicate_prevented",
            "message": (
                f"Open issue #{open_matches[0]['number']} already exists "
                f"for {test_id}. Creation blocked to prevent duplicate."
            ),
            "existing_issue": open_matches[0],
        }

    # Create the issue
    try:
        repo = client.get_repo(f"{GITHUB_OWNER}/{GITHUB_REPO_NAME}")
        issue = repo.create_issue(title=title, body=body)
        return {
            "created": True,
            "issue_number": issue.number,
            "url": issue.html_url,
            "title": issue.title,
        }
    except GithubException as e:
        _handle_github_exc(e)
