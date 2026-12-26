"""How the MCP server and the command line reach the running studio: one JSON line each way over a Unix socket.

The socket is readable by James's own account only, so it needs no password. Whoever calls through it is
an AI as far as the studio is concerned; nothing behind it can accept a big change.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import config

UNIT = "schematic-studio.service"
START_SECONDS = 20
REPLY_SECONDS = 120
CAPS = ("MemoryMax=2G", "MemorySwapMax=0", "TasksMax=256")


class BridgeError(RuntimeError):
    """The studio isn't running and wouldn't start, or it stopped in the middle of a call."""


def call(tool: str, args: dict, *, actor: str, design: str | None = None) -> dict:
    """Run one tool in the studio, starting it first if needed: `{"text", "images"}` or `{"error"}`."""
    request = json.dumps({"tool": tool, "args": args, "actor": actor, "design": design}).encode() + b"\n"
    with _connect() as link:
        link.settimeout(REPLY_SECONDS)
        try:
            link.sendall(request)
            with link.makefile("rb") as replies:
                line = replies.readline()
        except TimeoutError:
            raise BridgeError(
                f"no answer to {tool} after {REPLY_SECONDS} s. It may still be running, and what it does may "
                "still land: look with changes_since or design_info before you try again"
            ) from None
        except OSError as error:
            raise BridgeError(_stopped(tool)) from error
    if not line.endswith(b"\n"):
        raise BridgeError(_stopped(tool))
    return json.loads(line)


def _stopped(tool: str) -> str:
    return (
        f"the studio stopped during {tool}, which may or may not have landed; look with design_info before you "
        f"try again. A proposal that was waiting for {config.PERSON} is gone and must be sent again"
    )


def running() -> bool:
    try:
        _open().close()
    except OSError:
        return False
    return True


def unit_installed() -> bool:
    return _quiet("systemctl", "--user", "cat", UNIT) == 0


def _open() -> socket.socket:
    link = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        link.connect(str(config.SOCKET))
    except OSError:
        link.close()
        raise
    return link


def _connect() -> socket.socket:
    try:
        return _open()
    except OSError:
        _start()
    deadline = time.monotonic() + START_SECONDS
    while time.monotonic() < deadline:
        try:
            return _open()
        except OSError:
            time.sleep(0.05)
    raise BridgeError(f"the studio didn't start within {START_SECONDS} s; run `studio check` to see why")


def _start() -> None:
    """Two callers may start it at once: the unit name lets only one of them win, and both then connect."""
    overrides = {name: value for name, value in os.environ.items() if name.startswith("STUDIO_")}
    if not overrides and unit_installed():
        _quiet("systemctl", "--user", "start", UNIT)
        return
    command = ["systemd-run", "--user", "--quiet", "--collect", f"--unit=schematic-studio-{config.PORT}"]
    command += [part for cap in CAPS for part in ("-p", cap)]
    command += [f"--setenv={name}={value}" for name, value in overrides.items()]
    _quiet(*command, sys.executable, "-I", "-m", "studio.cli", "serve")


def _quiet(*command: str) -> int:
    try:
        return subprocess.run(command, capture_output=True, timeout=START_SECONDS, cwd=Path.home()).returncode
    except OSError, subprocess.SubprocessError:
        return -1
