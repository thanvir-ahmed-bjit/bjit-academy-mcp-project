from mcp.server.mcpserver import MCPServer as FastMCP
from mcp_learning import tools
import json
from pathlib import Path
from pydantic import Field

# Initialize MCP Server
mcp = FastMCP("BJIT Automation MCP Server")

# Register MCP Tools
mcp.add_tool(tools.get_test_summary)
mcp.add_tool(tools.get_failed_tests)
mcp.add_tool(tools.update_test_status)

# JSON data file
DATA_FILE = (
    Path(__file__).resolve().parent
    / "data"
    / "test_results.json"
)

def load_test_data():
    """Read automation test results from JSON file."""
    with DATA_FILE.open("r", encoding="utf-8") as file:
        return json.load(file)
    
@mcp.resource(
    "automation://test-results",
    mime_type="application/json"
)

def get_all_test_results() -> dict:
    """Get all automation test results."""
    return load_test_data()

@mcp.resource(
    "automation://test-results/{test_id}",
    mime_type="application/json"
)
def get_test_result(test_id: str) -> dict:
    """Get the result of a specific automation test case."""
    data = load_test_data()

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