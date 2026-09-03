import warnings
warnings.simplefilter("ignore")

import asyncio
import sys
import anyio
from mcp.server.stdio import stdio_server
from mcp.client.streamable_http import streamable_http_client

# Windows selector event loop policy
if sys.platform == "win32":
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    except Exception:
        pass


async def run_bridge(endpoint_url: str = "http://127.0.0.1:8000/mcp") -> None:
    """Proxy JSON-RPC messages bidirectionally between stdio streams and Streamable HTTP endpoint."""
    async with stdio_server() as (stdin_read, stdout_write):
        async with streamable_http_client(endpoint_url) as (http_read, http_write):
            async with anyio.create_task_group() as tg:
                async def stdio_to_http():
                    try:
                        async for msg in stdin_read:
                            if isinstance(msg, Exception):
                                break
                            await http_write.send(msg)
                    except anyio.get_cancelled_exc_class():
                        pass
                    except Exception:
                        pass

                async def http_to_stdio():
                    try:
                        async for msg in http_read:
                            if isinstance(msg, Exception):
                                break
                            await stdout_write.send(msg)
                    except anyio.get_cancelled_exc_class():
                        pass
                    except Exception:
                        pass

                tg.start_soon(stdio_to_http)
                tg.start_soon(http_to_stdio)


def main() -> None:
    url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000/mcp"
    url = url.replace("localhost", "127.0.0.1")
    anyio.run(run_bridge, url)


if __name__ == "__main__":
    main()
