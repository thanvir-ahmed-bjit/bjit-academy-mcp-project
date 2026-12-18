from mcp.server.mcpserver import MCPServer as FastMCP
from mcp_learning import tools
from mcp_learning.claude_tool import BridgeError, generate_qa_report as _generate_qa_report
from mcp_learning.github_tools import (
    GitHubError,
    search_github_issues as _search_github_issues,
    search_github_pull_requests as _search_github_pull_requests,
    investigate_failed_test as _investigate_failed_test,
    create_github_issue as _create_github_issue,
)
from pydantic import Field

# Initialize MCP Server
mcp = FastMCP("BJIT Automation MCP Server")

# Register MCP Tools — T1 (unchanged)
mcp.add_tool(tools.get_test_summary)
mcp.add_tool(tools.get_failed_tests)
mcp.add_tool(tools.update_test_status)


@mcp.tool()
def generate_qa_report(execution_id: str) -> dict:
    """Generate an AI-powered QA report for an automation execution.

    Loads verified execution data locally, then calls the Claude Code
    Bridge for hypothesis generation and risk analysis.
    Returns a dict with keys: execution_id, facts, ai_analysis, report (Markdown).
    Returns an error dict if the bridge is unavailable or the execution is not found.
    """
    try:
        return _generate_qa_report(execution_id)
    except BridgeError as e:
        return {"error": "bridge_error", "message": str(e)}
    except ValueError as e:
        return {"error": "invalid_input", "message": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"error": "unexpected_error", "message": f"{type(e).__name__}: {e}"}


@mcp.tool()
def search_github_issues(test_id: str, test_name: str, extra_keywords: str = "") -> dict:
    """Search GitHub issues for existing defects related to a failed test.

    Returns issue number, title, state, URL, created date, and labels.
    Requires GITHUB_TOKEN environment variable.
    """
    try:
        return _search_github_issues(test_id, test_name, extra_keywords)
    except GitHubError as e:
        return {"error": "github_error", "message": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"error": "unexpected_error", "message": f"{type(e).__name__}: {e}"}


@mcp.tool()
def search_github_pull_requests(test_id: str, test_name: str) -> dict:
    """Search GitHub pull requests related to a failed test.

    Returns PR number, title, state, merge status, URL and dates.
    Requires GITHUB_TOKEN environment variable.
    """
    try:
        return _search_github_pull_requests(test_id, test_name)
    except GitHubError as e:
        return {"error": "github_error", "message": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"error": "unexpected_error", "message": f"{type(e).__name__}: {e}"}


@mcp.tool()
def investigate_failed_test(test_id: str, execution_id: str) -> dict:
    """Investigate a failed test against existing GitHub issues and PRs.

    Loads verified facts, searches GitHub, and returns a classified result:
    existing_issue_found | possible_duplicate | potential_fix_merged |
    related_pr_found | no_matching_issue | investigation_inconclusive.
    Requires GITHUB_TOKEN environment variable.
    """
    try:
        return _investigate_failed_test(test_id, execution_id)
    except GitHubError as e:
        return {"error": "github_error", "message": str(e)}
    except ValueError as e:
        return {"error": "invalid_input", "message": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"error": "unexpected_error", "message": f"{type(e).__name__}: {e}"}


@mcp.tool()
def create_github_issue(
    test_id: str,
    execution_id: str,
    confirmed: bool = False,
    ai_hypothesis: str = "",
) -> dict:
    """Create a GitHub Issue for a failed test after explicit user approval.

    When confirmed=False (default) returns a preview for review.
    When confirmed=True, checks for duplicates then creates the issue.
    Never creates duplicate issues automatically.
    Requires GITHUB_TOKEN environment variable.
    """
    try:
        return _create_github_issue(test_id, execution_id, confirmed, ai_hypothesis)
    except GitHubError as e:
        return {"error": "github_error", "message": str(e)}
    except ValueError as e:
        return {"error": "invalid_input", "message": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"error": "unexpected_error", "message": f"{type(e).__name__}: {e}"}


@mcp.resource(
    "automation://test-results",
    mime_type="application/json"
)
def get_all_test_results() -> dict:
    """Get all automation test results."""
    return tools.load_test_data()


@mcp.resource(
    "automation://test-results/{test_id}",
    mime_type="application/json"
)
def get_test_result(test_id: str) -> dict:
    """Get the result of a specific automation test case."""
    data = tools.load_test_data()

    for test in data["tests"]:
        if test["id"] == test_id:
            return test

    raise ValueError(f"Test case not found: {test_id}")

@mcp.prompt(
    name="analyze_test_results",
    title="Analyze Automation Test Results",
    description="Analyze an automation execution and generate a professional QA report."
)
def analyze_test_results(
    execution_id: str = Field(
        description="The automation execution ID to analyze"
    )
) -> list[dict]:

    prompt = f"""
You are an experienced QA Automation Engineer.

Analyze the automation execution identified below.

Execution ID: {execution_id}

Your tasks:

1. Review the automation execution summary.
2. Identify failed and skipped test cases.
3. Calculate the pass percentage.
4. Highlight potential quality risks.
5. Recommend practical next actions.

Use the available automation resources to retrieve
the relevant execution data.

Present the result as a professional QA report
using Markdown headings, tables and bullet points.

Do not invent test results or execution details.
"""

    return [
        {
            "role": "user",
            "content": prompt
        }
    ]

if __name__ == "__main__":
    mcp.run(transport="stdio")