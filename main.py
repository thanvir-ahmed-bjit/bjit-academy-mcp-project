from mcp.server.mcpserver import MCPServer as FastMCP
from mcp_learning import tools

# Initialize MCP Server
mcp = FastMCP("BJIT Automation MCP Server")

# Register MCP Tools
mcp.add_tool(tools.get_test_summary)
mcp.add_tool(tools.get_failed_tests)
mcp.add_tool(tools.update_test_status)


if __name__ == "__main__":
    mcp.run(transport="stdio")