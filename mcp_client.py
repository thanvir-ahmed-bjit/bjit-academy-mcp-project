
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
    
    async def read_resource(self, uri: str):
        return await self.session.read_resource(uri)

    async def list_prompts(self):
        result = await self.session.list_prompts()
        return result.prompts

    async def get_prompt(self, prompt_name: str, arguments: dict):
        return await self.session.get_prompt(
            prompt_name,
            arguments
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
                
        # Step 3: Read Direct Resource
        print("\nReading Direct Resource...")

        direct_result = await client.read_resource(
            "automation://test-results"
        )

        print("\nDirect Resource Result:")
        for content in direct_result.contents:
            if content.mime_type == "application/json":
                print(content.text)

        # Step 4: Read Templated Resource
        print("\nReading Templated Resource...")

        template_result = await client.read_resource(
            "automation://test-results/TC-005"
        )

        print("\nTemplated Resource Result:")
        for content in template_result.contents:
            if content.mime_type == "application/json":
                print(content.text)

        # Step 5: Discover available prompts
        prompts = await client.list_prompts()

        print("\nAvailable MCP Prompts:")
        for prompt in prompts:
            print(f"- {prompt.name}: {prompt.description}")

        # Step 6: Get Prompt
        print("\nGetting analyze_test_results prompt...")

        prompt_result = await client.get_prompt(
            "analyze_test_results",
            {
                "execution_id": "EXEC-20261214-001"
            }
        )

        print("\nPrompt Result:")
        for message in prompt_result.messages:
            print(message.content)

if __name__ == "__main__":
    asyncio.run(main())
