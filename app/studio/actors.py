"""Who changes a design: James, or one of the AIs. An AI is `ai:<program>-<4 hex>`, one for every thread that
uses the tools, so that two threads of the same program can tell their work apart."""

from __future__ import annotations

import re
import secrets

from .config import PERSON

HUMAN = "james"
"""In the files of every design, whoever runs the studio; people read PERSON instead."""

_PROGRAMS = {
    "claude": "Claude",
    "claude-code": "Claude Code",
    "codex": "Codex",
    "antigravity": "Antigravity",
    "gemini-cli": "Gemini CLI",
    "opencode": "OpenCode",
    "cli": "Command line",
}


def new_ai(program: str) -> str:
    """An actor for one run of a program, from the name it gives itself."""
    name = re.sub(r"[^a-z0-9]+", "-", program.lower()).strip("-")[:32].strip("-") or "unknown"
    return f"ai:{name}-{secrets.token_hex(2)}"


def who(actor: str) -> str:
    """The name people read: `ai:claude-code-1f3a` is Claude Code."""
    if actor == HUMAN:
        return PERSON
    name = re.sub(r"-[0-9a-f]{4}$", "", actor.removeprefix("ai:"))
    known = [program for program in _PROGRAMS if name == program or name.startswith(f"{program}-")]
    if known:
        return _PROGRAMS[max(known, key=len)]
    return name.replace("-", " ").replace("_", " ").title()
