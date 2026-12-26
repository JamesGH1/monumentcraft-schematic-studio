"""What the server tests share: a real server on a temporary folder, and small clients for it."""

from __future__ import annotations

import json
import socket
import struct
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import uvicorn
from websockets.sync.client import ClientConnection, connect

from studio import auth
from studio.hub import Hub
from studio.server import listen, make_app, server_settings

TAILNET = "server.example.ts.net"
AI = "ai:test-0001"


class Running:
    """A server in a thread of this process, with one browser already let in."""

    def __init__(self, folder: Path, port: int):
        self.port, self.socket = port, folder / "studio.sock"
        self.address = f"http://127.0.0.1:{port}"
        self.hub = Hub(folder / "designs")
        self.hub.root.mkdir()
        self.auth = auth.Auth(folder / "config")
        self.hosts = auth.Hosts(lambda: TAILNET)
        app = make_app(self.hub, self.auth, self.hosts, self.socket)
        self.server = uvicorn.Server(server_settings(app))
        self._thread = threading.Thread(target=self.server.run, args=([listen(port)],))
        self._thread.start()
        while not self.server.started:
            threading.Event().wait(0.01)
        self.http = httpx.Client(base_url=self.address, headers={"Origin": self.address}, timeout=60)
        assert self.http.get("/link", params={"code": self.auth.new_code()}).status_code == 303

    @property
    def cookie(self) -> str:
        return f"{auth.COOKIE}={self.http.cookies[auth.COOKIE]}"

    def stop(self) -> None:
        self.http.close()
        self.server.should_exit = True
        self._thread.join(20)

    def new(self, name: str = "Void base") -> str:
        return self.http.post("/api/designs", json={"name": name}).json()["slug"]

    def ai(self, tool: str, design: str | None = None, actor: str = AI, **args: Any) -> dict[str, Any]:
        """One call through the Unix socket, as the MCP server makes it."""
        request = {"tool": tool, "args": args, "actor": actor, "design": design}
        return self.raw(json.dumps(request).encode() + b"\n")

    def raw(self, line: bytes) -> dict[str, Any]:
        with socket.socket(socket.AF_UNIX) as link:
            link.settimeout(60)
            link.connect(str(self.socket))
            link.sendall(line)
            with link.makefile("rb") as replies:
                return json.loads(replies.readline())

    def join(self, slug: str) -> Browser:
        return Browser(connect(
            f"ws://127.0.0.1:{self.port}/ws/{slug}", origin=self.address,
            additional_headers={"Cookie": self.cookie}, max_size=None, compression=None, legacy=True,
        ))  # fmt: skip


class Browser:
    """One page's live connection."""

    def __init__(self, connection: ClientConnection):
        self.connection = connection
        self._asked = 0
        self.hello = self.next("hello")

    def next(self, kind: str) -> dict[str, Any]:
        """The next message of this type; whatever comes before it is skipped."""
        while True:
            message = self.connection.recv(timeout=30)
            if isinstance(message, str) and (found := json.loads(message)).get("type") == kind:
                return found

    def proposal(self) -> dict[str, Any]:
        while (found := self.next("proposal")["proposal"]) is None:
            pass
        return found

    def frame(self) -> tuple[bytes, int, dict[tuple[int, int, int], np.ndarray]]:
        while True:
            message = self.connection.recv(timeout=30)
            if isinstance(message, bytes):
                return read_frame(message)

    def ask(self, kind: str, **fields: Any) -> dict[str, Any]:
        """Send a request and return its reply."""
        self._asked += 1
        self.connection.send(json.dumps({"id": self._asked, "type": kind, **fields}))
        while True:
            message = self.connection.recv(timeout=60)
            if isinstance(message, str) and (found := json.loads(message)).get("re") == self._asked:
                return found

    def set(self, *cells: list) -> dict[str, Any]:
        return self.ask("apply", label="by hand", ops=[{"op": "set", "cells": list(cells)}])

    def close(self) -> None:
        self.connection.close()


def read_frame(data: bytes) -> tuple[bytes, int, dict[tuple[int, int, int], np.ndarray]]:
    magic, version, count = struct.unpack_from("<4sII", data)
    assert len(data) == 12 + count * 8204
    sections = {}
    for i in range(count):
        at = 12 + i * 8204
        sections[struct.unpack_from("<3i", data, at)] = np.frombuffer(data, "<u2", 4096, at + 12)
    return magic, version, sections


@contextmanager
def running(folder: Path, port: int) -> Iterator[Running]:
    server = Running(folder, port)
    try:
        yield server
    finally:
        server.stop()
