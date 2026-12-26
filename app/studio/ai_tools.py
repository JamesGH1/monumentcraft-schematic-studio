"""The way in for the AIs: one call over the Unix socket, from its line of JSON to the answer.

The caller is always an AI. What the tools say of themselves is in tool_specs.py, what they do in ai_look.py and
ai_change.py.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any

from . import ai_change, ai_look
from .ai_call import Answer, Call, Refused
from .hub import Hub, suggestions
from .sandbox import GeneratorError
from .tool_specs import BY_NAME, SPECS, check_arguments

MAX_TEXT = 24_000
MAX_ERROR = 4_000

_ACTOR = re.compile(r"ai:[a-z0-9][a-z0-9-]{0,39}")
_log = logging.getLogger(__name__)

Tool = Callable[..., Awaitable[str | Answer]]
TOOLS: dict[str, Tool] = {
    spec.name: getattr(ai_look if spec.reads else ai_change, spec.name) for spec in SPECS
}


async def serve(hub: Hub, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """One connection of the bridge: a request on one line, the reply on one line."""
    try:
        try:
            line = await reader.readline()
        except ValueError:
            reply = {"error": "that call is too big; send less at once"}
        else:
            reply = await _reply(hub, line)
        writer.write(json.dumps(reply).encode() + b"\n")
        await writer.drain()
    except ConnectionError:
        pass  # the caller gave up
    finally:
        writer.close()


async def _reply(hub: Hub, line: bytes) -> dict[str, Any]:
    try:
        answer = await call_tool(hub, json.loads(line))
        pictures = [base64.b64encode(p).decode() for p in answer.pictures]
        return {"text": _capped(answer.text, MAX_TEXT), "images": pictures}
    except (ValueError, GeneratorError) as error:
        hint = suggestions(error)
        text = f"{error}" + (f". Did you mean: {', '.join(hint)}?" if hint else "")
        return {"error": _capped(text, MAX_ERROR)}
    except Exception as error:
        _log.exception("a tool failed")
        return {"error": _capped(f"something broke inside the studio (not your fault): {error!r}", MAX_ERROR)}


async def call_tool(hub: Hub, request: Any) -> Answer:
    if not isinstance(request, dict) or not isinstance(request.get("args"), dict):
        raise Refused("a call needs a tool, args and an actor")
    name, actor = request.get("tool"), request.get("actor")
    if name not in BY_NAME:
        raise Refused(f"there is no tool {str(name)[:60]!r}; the tools are: {', '.join(BY_NAME)}")
    if not isinstance(actor, str) or not _ACTOR.fullmatch(actor):
        raise Refused("only an AI (ai:<program>-<4 hex>) can call tools")
    spec = BY_NAME[name]
    args = check_arguments(spec, request["args"])
    room = None
    if spec.one_design:
        slug = args.pop("design", None) or request.get("design")
        if not slug:
            raise Refused("say which design; designs_list shows them, design_create makes a new one")
        room = hub.room(slug)
    answer = await TOOLS[name](Call(hub, actor, room), **args)
    return answer if isinstance(answer, Answer) else Answer(answer)


def _capped(text: str, limit: int) -> str:
    size = len(text.encode())
    if size <= limit:
        return text
    return (
        text.encode()[:limit].decode(errors="ignore")
        + f"\n… cut off: {size:,} bytes is too much, ask for less"
    )
