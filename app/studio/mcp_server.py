"""The MCP server T3 starts for every thread: lists the tools and passes each call on to the running studio.

    python -I -m studio.mcp_server [--design <slug>]

It holds no design, so many can run at once and any of them can stop at any time. All it remembers is which AI it
speaks for: every thread has one of these processes, and so its own name in the studio.
"""

from __future__ import annotations

import argparse
import asyncio

import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from . import bridge
from .actors import new_ai
from .tool_specs import INSTRUCTIONS, SPECS

VERSION = "0.1.0"

TOOLS = [
    types.Tool(
        name=spec.name,
        description=spec.description,
        input_schema=spec.schema(),
        annotations=types.ToolAnnotations(
            read_only_hint=spec.reads,
            destructive_hint=spec.destroys,
            open_world_hint=False,
        ),
    )
    for spec in SPECS
]


def _result(reply: dict) -> types.CallToolResult:
    text = types.TextContent(type="text", text=reply.get("error") or reply["text"])
    pictures = [
        types.ImageContent(type="image", data=data, mime_type="image/png") for data in reply.get("images", ())
    ]
    return types.CallToolResult(content=[text, *pictures], is_error="error" in reply)


def make_server(design: str | None) -> Server:
    actor = ""

    async def list_tools(_context, _params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=TOOLS)

    async def call_tool(context, params: types.CallToolRequestParams) -> types.CallToolResult:
        nonlocal actor
        if not actor:
            client = context.session.client_params
            actor = new_ai(client.client_info.name if client and client.client_info else "")
        try:
            reply = await asyncio.to_thread(
                bridge.call, params.name, params.arguments or {}, actor=actor, design=design
            )
        except bridge.BridgeError as error:
            reply = {"error": str(error)}
        return _result(reply)

    return Server(
        "schematic-studio",
        version=VERSION,
        instructions=INSTRUCTIONS,
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )


async def _serve(design: str | None) -> None:
    server = make_server(design)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


def main() -> None:
    parser = argparse.ArgumentParser(prog="studio-mcp", description="MCP tools for the Schematic Studio")
    parser.add_argument("--design", help="the design these tools work on when a call doesn't name one")
    asyncio.run(_serve(parser.parse_args().design))


if __name__ == "__main__":
    main()
