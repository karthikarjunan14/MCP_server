"""E2E Verification script testing running Docker MCP container over Streamable HTTP."""

import asyncio
import json
from mcp.client.streamable_http import streamable_http_client
from mcp import ClientSession


async def test_docker_mcp() -> None:
    url = "http://localhost:8000/mcp"
    print(f"Connecting to Docker MCP Server at {url}...")
    async with streamable_http_client(url) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            # 1. Initialize
            init_res = await session.initialize()
            print(f"1. Initialize Handshake: PASS -> Server: {init_res.server_info.name} v{init_res.server_info.version}")

            # 2. List tools
            tools = await session.list_tools()
            tool_names = [t.name for t in tools.tools]
            print(f"2. Tools List: PASS -> {len(tools.tools)} tools found: {tool_names}")

            # 3. List resources
            resources = await session.list_resources()
            res_names = [r.name for r in resources.resources]
            print(f"3. Resources List: PASS -> {len(resources.resources)} resources found: {res_names}")

            # 4. List prompts
            prompts = await session.list_prompts()
            prompt_names = [p.name for p in prompts.prompts]
            print(f"4. Prompts List: PASS -> {len(prompts.prompts)} prompts found: {prompt_names}")

            # 5. Database tests across all 5 aliases
            print("5. Testing all 5 databases:")
            for db in ["fms", "vms2", "sakthidb", "root_tracking", "pagila"]:
                res = await session.call_tool("list_schemas", {"database": db})
                text = res.content[0].text if res.content else ""
                status = "PASS" if '"success": true' in text else "FAIL"
                parsed = json.loads(text) if text else {}
                schemas = parsed.get("data", {}).get("schemas", [])
                print(f"   - DB [{db}]: {status} (Schemas: {schemas})")

            # 6. Readonly query execution
            query_res = await session.call_tool("execute_readonly_query", {"database": "sakthidb", "query": "SELECT 1 AS verification, current_database() AS db;"})
            text_q = query_res.content[0].text if query_res.content else ""
            status_q = "PASS" if '"success": true' in text_q else "FAIL"
            print(f"6. Readonly Query: {status_q} -> {text_q}")

            # 7. Negative Security Test (Destructive SQL)
            print("7. Negative Security Tests (Destructive SQL rejection):")
            destructive_tests = [
                "DROP TABLE test;",
                "INSERT INTO test VALUES(1);",
                "DELETE FROM test;",
                "UPDATE test SET x=1;",
                "ALTER TABLE test ADD col int;",
                "TRUNCATE TABLE test;",
                "GRANT ALL ON test TO public;",
                "REVOKE ALL ON test FROM public;",
            ]
            for bad_sql in destructive_tests:
                sec_res = await session.call_tool("execute_readonly_query", {"database": "sakthidb", "query": bad_sql})
                text_sec = sec_res.content[0].text if sec_res.content else ""
                blocked = '"success": false' in text_sec and ("SecurityValidationError" in text_sec or "ValidationError" in text_sec)
                print(f"   - Query [{bad_sql}]: {'REJECTED (PASS)' if blocked else 'FAILED TO REJECT'}")


if __name__ == "__main__":
    asyncio.run(test_docker_mcp())
