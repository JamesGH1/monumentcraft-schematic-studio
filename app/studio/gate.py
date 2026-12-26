"""What stands in front of the web server: who may come in, and how long one may stand in the door."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import HTTPConnection, Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from uvicorn.protocols.http.h11_impl import H11Protocol

from .auth import COOKIE, COOKIE_SECONDS, LOCAL_HOSTS, Auth, Hosts, hostname

MAX_CONNECTIONS = 200
REQUEST_SECONDS = 10
"""How long a connection may be open before it has asked for something."""
T3_PORT = 3773


def problem(status: int, message: str, near: Sequence[str] = ()) -> JSONResponse:
    return JSONResponse({"error": message, "suggestions": list(near)}, status)


class Gate:
    """Right host, right origin, a cookie for all data, strict headers on every answer."""

    def __init__(self, app: ASGIApp, auth: Auth, hosts: Hosts):
        self.app, self.auth, self.hosts = app, auth, hosts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(self._headers())
            await send(message)

        refused = await self._refusal(scope)
        if refused and scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008, "reason": refused[1]})
        elif refused:
            await problem(*refused)(scope, receive, send_with_headers)
        else:
            await self.app(scope, receive, send_with_headers)

    async def _refusal(self, scope: Scope) -> tuple[int, str] | None:
        headers = Headers(scope=scope)
        host = headers.get("host")
        if not await self.hosts.ok(host):
            return 421, "this is not an address of the studio"
        live = scope["type"] == "websocket"
        writes = live or scope["method"] not in ("GET", "HEAD")
        # Only our own page may write or open a socket; browsers always say which page is asking.
        if writes and headers.get("origin") not in (f"http://{host}", f"https://{host}"):
            return 403, "only the studio's own page may do this"
        private = live or scope["path"].startswith("/api/")
        if private and not self.auth.valid(HTTPConnection(scope).cookies.get(COOKIE)):
            return (
                401,
                "this browser isn't connected to the studio yet: ask for a link (`studio link`) and open it",
            )
        return None

    def _headers(self) -> dict[str, str]:
        # T3's preview pane shows the page inside T3, which may be opened at the machine's own name.
        frames = ["'self'", f"http://127.0.0.1:{T3_PORT}", f"http://localhost:{T3_PORT}"]
        frames += [f"https://{self.hosts.private}"] if self.hosts.private else []
        return {
            "Content-Security-Policy": "default-src 'self'; worker-src 'self' blob:; img-src 'self' blob: data:; "
            "style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; form-action 'self'; "
            f"frame-ancestors {' '.join(frames)}",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
        }


async def open_link(request: Request) -> Response:
    """The one-time link: trade its code for the cookie."""
    if request.method == "HEAD":  # a chat program looking at the link must not use it up
        return Response()
    cookie = request.app.state.auth.redeem(request.query_params.get("code", ""))
    if cookie is None:
        return Response(
            "This link was already used or is older than ten minutes. Ask for a new one: studio link\n",
            403,
            media_type="text/plain",
        )
    answer = RedirectResponse("/", 303, {"Cache-Control": "no-store"})
    local = hostname(request.headers["host"]) in LOCAL_HOSTS
    answer.set_cookie(
        COOKIE, cookie, max_age=COOKIE_SECONDS, httponly=True, samesite="strict", secure=not local
    )
    return answer


class Door(H11Protocol):
    """Closes connections that ask for nothing, so that another account on this machine can't use up all of ours."""

    def connection_made(self, transport: asyncio.Transport) -> None:  # type: ignore[override]
        super().connection_made(transport)
        self.timeout_keep_alive_task = self.loop.call_later(REQUEST_SECONDS, self.timeout_keep_alive_handler)
        if len(self.connections) > MAX_CONNECTIONS:
            silent: Any = next((c for c in self.connections if getattr(c, "cycle", self) is None), self)
            silent.transport.abort()

    def data_received(self, data: bytes) -> None:
        """As in the original, but only a whole request stops the clock, not its first letter."""
        self.conn.receive_data(data)
        self.handle_events()
