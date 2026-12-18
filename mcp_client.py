
import asyncio
from contextlib import AsyncExitStack

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class MCPClient:

    def __init__(self, command: str, args: list[str]):
        self.command = command
        self.args = args
        self.exit_stack = AsyncExitStack()
        self.session = None

    async def __aenter__(self):
        server_params = StdioServerParameters(
            command=self.command,
            args=self.args
        )

        stdio_transport = await self.exit_stack.enter_async_context(
            stdio_client(server_params)
        )

        read_stream, write_stream = stdio_transport

        self.session = await self.exit_stack.enter_async_context(
            ClientSession(read_stream, write_stream)
        )

        await self.session.initialize()

        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        await self.exit_stack.aclose()

    async def list_tools(self):
        result = await self.session.list_tools()
        return result.tools

    async def call_tool(self, tool_name: str, tool_input: dict):
        return await self.session.call_tool(
            tool_name,
            tool_input
        )


async def main():
    async with MCPClient(
        command="uv",
        args=["run", "main.py"]
    ) as client:

        # Step 1: Discover available tools
        tools = await client.list_tools()

        print("\nAvailable MCP Tools:")
        for tool in tools:
            print(f"- {tool.name}")

        # Step 2: Execute a tool
        print("\nExecuting get_test_summary...")

        tool_result = await client.call_tool(
            "get_test_summary",
            {}
        )

        print("\nTool Result:")
        for content in tool_result.content:
            if content.type == "text":
                print(content.text)


if __name__ == "__main__":
    asyncio.run(main())
