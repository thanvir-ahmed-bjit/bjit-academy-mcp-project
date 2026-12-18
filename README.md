# BJIT Automation MCP Server

An MCP (Model Context Protocol) server that exposes Playwright Java automation test results as tools, resources and prompts, and includes an AI-powered QA report generator backed by the Claude Code Bridge.

---

## Architecture

```
Playwright Java Test Results (data/test_results.json)
        |
        v
BJIT Automation MCP Server  (main.py — stdio transport)
        |
        +-- MCP Tools (T1):   get_test_summary, get_failed_tests, update_test_status
        |
        +-- MCP Tools (T4):   generate_qa_report
        |                     search_github_issues, search_github_pull_requests
        |                     investigate_failed_test, create_github_issue
        |
        +-- MCP Resources:    automation://test-results
        |                     automation://test-results/{test_id}
        |
        +-- MCP Prompt:       analyze_test_results
        |
        v
Claude Code Bridge  (tools/claude/bridge.py — http://127.0.0.1:8791)
        |
        v
Claude Code CLI  (claude -p, local subscription)
```

---

## Prerequisites

- Python 3.12
- [uv](https://docs.astral.sh/uv/) package manager
- Claude Code CLI installed and signed in (`claude -p "hi"` should respond)
- GitHub fine-grained PAT for GitHub tools (see below)

---

## Setup

```powershell
# Install dependencies
uv sync

# Verify Claude CLI is on PATH
python -c "import shutil; print(shutil.which('claude'))"
```

---

## Environment Variables

Copy `.env.example` to `.env` and fill in your values. **Never commit `.env` to Git.**

| Variable | Default | Description |
|----------|---------|-------------|
| `GITHUB_TOKEN` | — | GitHub fine-grained PAT (required for GitHub tools) |
| `GITHUB_REPO_OWNER` | `thanvir-ahmed-bjit` | Repository owner |
| `GITHUB_REPO_NAME` | `bjit-academy-mcp-project` | Repository name |
| `GITHUB_SEARCH_LIMIT` | `10` | Max results per GitHub search |
| `BJIT_CLAUDE_MODEL` | `claude-sonnet-4-6` | Model used by the bridge |
| `BJIT_CLAUDE_TIMEOUT` | `900` | Claude CLI subprocess timeout (seconds) |
| `BJIT_CLAUDE_BRIDGE_HOST` | `127.0.0.1` | Bridge listen address (keep on loopback) |
| `BJIT_CLAUDE_BRIDGE_PORT` | `8791` | Bridge listen port |
| `BJIT_BRIDGE_URL` | `http://127.0.0.1:8791` | URL the MCP server uses to reach the bridge |
| `BJIT_BRIDGE_TIMEOUT` | `120` | HTTP timeout for MCP → bridge calls (seconds) |

---

## Starting the Claude Code Bridge (required for `generate_qa_report`)

```powershell
# Terminal 1 — keep running
uv run python tools/claude/bridge.py

# Verify it is up
curl http://127.0.0.1:8791/health
# → {"ok": true}
```

---

## Starting the MCP Server

```powershell
uv run python main.py
```

---

## MCP Client

```powershell
uv run python mcp_client.py
```

---

## Tools

### T1 — Automation Data Tools

#### `get_test_summary`
Returns the execution summary (project, execution ID, total/passed/failed/skipped counts).

#### `get_failed_tests`
Returns all test cases with status `FAILED`.

#### `update_test_status(test_id, new_status)`
Updates a test case status (`PASSED` | `FAILED` | `SKIPPED`) and recalculates summary counts.

---

### T3 — AI Report Tool

#### `generate_qa_report(execution_id)`
**Requires the Claude Code Bridge to be running.**

Loads the matching execution data locally, then calls the bridge to generate:
- Confirmed facts: pass rate, failed/skipped test details
- AI-generated: root-cause hypotheses, risk assessment, recommended actions

Returns a dict with keys:
- `execution_id` — the queried execution
- `facts` — computed from the JSON data file (ground truth)
- `ai_analysis` — Claude's structured analysis
- `report` — full Markdown report

Hypothesis entries are always prefixed with `[HYPOTHESIS]`.
If the bridge is unavailable, an `{"error": "bridge_error", "message": "..."}` dict is returned.

---

### T4 — GitHub Integration Tools

#### Required PAT permissions

Create a **fine-grained Personal Access Token** at:
GitHub → Settings → Developer settings → Fine-grained tokens

| Permission | Level | Used for |
|------------|-------|----------|
| Issues | Read and write | Search + create issues |
| Pull Requests | Read | Search PRs |

Set it securely for the current shell session:

```powershell
# Prompts for input — the value is not stored in shell history
$env:GITHUB_TOKEN = Read-Host "Enter GitHub PAT"
```

For persistent use, add `GITHUB_TOKEN=<value>` to your `.env` file and load it before starting the server.

#### `search_github_issues(test_id, test_name, extra_keywords="")`
Searches open and closed GitHub issues for existing defects matching a failed test.
Returns issue number, title, state, URL, labels.

#### `search_github_pull_requests(test_id, test_name)`
Searches GitHub PRs that may be related to the failure.
Returns PR number, title, state, merge status, merged_at.
A merged PR does not guarantee the bug is fixed.

#### `investigate_failed_test(test_id, execution_id)`
Combined investigation — searches issues and PRs, then classifies:

| Status | Meaning | ready_to_create_issue |
|--------|---------|----------------------|
| `existing_issue_found` | Open issue already tracks this | False |
| `possible_duplicate` | Closed issue may have covered it | False |
| `potential_fix_merged` | Merged PR may address it (unverified) | False |
| `related_pr_found` | Open PR in progress | True |
| `no_matching_issue` | Nothing found — filing is appropriate | True |
| `not_applicable` | Test is not FAILED | False |

#### `create_github_issue(test_id, execution_id, confirmed=False, ai_hypothesis="")`
When `confirmed=False` (default): returns a preview for review — **no issue is created**.
When `confirmed=True`: runs a duplicate check, then creates the issue only if no open match exists.

**Never creates duplicate issues automatically.**

#### Sample workflow

```python
# 1. Investigate
result = investigate_failed_test("TC-005", "EXEC-20261214-001")
# → status: "no_matching_issue", ready_to_create_issue: True

# 2. Preview the issue
preview = create_github_issue("TC-005", "EXEC-20261214-001", confirmed=False)
# → {"created": False, "reason": "approval_required", "preview": {...}}

# 3. After review, create
issue = create_github_issue("TC-005", "EXEC-20261214-001", confirmed=True)
# → {"created": True, "issue_number": 42, "url": "..."}
```

---

## Resources

| URI | Description |
|-----|-------------|
| `automation://test-results` | Full JSON dump of all test results |
| `automation://test-results/{test_id}` | Single test result by ID |

---

## Prompts

### `analyze_test_results(execution_id)`
Returns a structured prompt for QA report generation using the available MCP resources.

---

## Running Tests

```powershell
# Full suite — no bridge, Claude CLI, or GitHub token required (all mocked)
uv run pytest tests/ -v

# Individual test files
uv run pytest tests/test_bridge.py -v        # Phase 2: Claude Bridge
uv run pytest tests/test_claude_tool.py -v   # Phase 3: QA report tool
uv run pytest tests/test_github_tools.py -v  # Phase 4: GitHub tools
```

---

## Security Notes

- **Claude Bridge** listens only on `127.0.0.1`. Never set `BJIT_CLAUDE_BRIDGE_HOST=0.0.0.0` on a shared machine.
- **API key stripping** — `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN` are removed from the bridge subprocess environment so calls always use the local Claude subscription, not a billed API key.
- **GitHub token** — stored in `.env` only, never logged or included in tool responses. Use `Read-Host` to avoid token appearing in shell history.
- **Issue creation** — gated behind `confirmed=True` and a live duplicate check. No issue is created by any automated test.
- **Never commit** `.env`, access tokens, or credentials to Git.
