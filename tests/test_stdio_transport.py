"""Automated integration test for stdio transport compatibility."""

import asyncio
import os
import sys
import unittest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


class TestStdioTransportCompatibility(unittest.TestCase):
    """Verify that existing stdio transport functionality remains intact."""

    def test_stdio_handshake_and_tool_call(self) -> None:
        python_exe = sys.executable
        server_py = os.path.join(os.path.dirname(__file__), "..", "src", "server.py")

        async def _test():
            params = StdioServerParameters(
                command=python_exe,
                args=[server_py, "--transport", "stdio"],
            )
            async with stdio_client(params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    init_res = await session.initialize()
                    self.assertEqual(init_res.server_info.name, "company-mcp-server")
                    self.assertEqual(init_res.server_info.version, "0.1.0")

                    tools = await session.list_tools()
                    self.assertEqual(len(tools.tools), 8)

                    res = await session.call_tool("list_schemas", {"database": "sakthidb"})
                    self.assertIsNotNone(res.content)
                    self.assertIn('"success": true', res.content[0].text)

        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(_test())
        finally:
            loop.close()


if __name__ == "__main__":
    unittest.main()
