"""The web server: the page, its data, and the live connection. It listens on 127.0.0.1 only.

One process, and the only one that writes designs. The AI's tools come in through a Unix socket beside it.
"""

from __future__ import annotations

import asyncio
import contextlib
import gzip
import hashlib
import json
import logging
import mimetypes
import os
import socket
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.requests import HTTPConnection, Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route, WebSocketRoute
from starlette.types import ASGIApp
from starlette.websockets import WebSocket, WebSocketDisconnect

from . import ai_tools, config
from .actors import HUMAN
from .assets import Assets, AssetsError
from .auth import Auth, Hosts, tailnet_name
from .gate import Door, Gate, open_link, problem
from .hub import Hub, UnknownDesign, suggestions
from .room import Client, Room
from .states import Registry
from .wire import design_json, done_json, frame

WEB = Path(__file__).resolve().parents[1] / "web" / "dist"
MAX_JSON = 4 * 1024 * 1024
MAX_IMPORT = 64 * 1024 * 1024
MAX_ASKED_MODELS = 20_000
FOREVER = "public, max-age=31536000, immutable"
ASK_AGAIN = "no-cache"

_log = logging.getLogger(__name__)


# answers that are packed once and then only checked


@dataclass(frozen=True)
class Packed:
    """Bytes compressed ahead of time, with a tag that lets a browser keep its copy."""

    body: bytes
    tag: str
    media: str

    @classmethod
    def make(cls, data: bytes, media: str, tag: str | None = None, level: int = 6) -> Packed:
        body = gzip.compress(data, level, mtime=0)
        return cls(body, f'"{tag or hashlib.sha256(body).hexdigest()[:24]}"', media)

    def answer(self, request: Request, cache: str = ASK_AGAIN) -> Response:
        headers = {"ETag": self.tag, "Cache-Control": cache}
        if self.tag in request.headers.get("if-none-match", ""):
            return Response(status_code=304, headers=headers)
        return Response(self.body, headers=headers | {"Content-Encoding": "gzip"}, media_type=self.media)


class Shelf:
    """Packed answers by name, each made once per `stamp`."""

    def __init__(self) -> None:
        self._kept: dict[str, tuple[Any, asyncio.Task[Packed]]] = {}

    async def get(self, name: str, stamp: Any, make: Any, *args: Any) -> Packed:
        kept = self._kept.get(name)
        if (
            kept is None
            or kept[0] != stamp
            or (kept[1].done() and (kept[1].cancelled() or kept[1].exception()))
        ):
            kept = self._kept[name] = stamp, asyncio.create_task(asyncio.to_thread(make, *args))
        return await asyncio.shield(kept[1])


# the page


async def page(request: Request) -> Response:
    """The built web page. Its files under assets/ carry a hash in their name, so they never change."""
    wanted = request.path_params.get("file") or "index.html"
    path = (WEB / wanted).resolve()
    if not path.is_relative_to(WEB) or not path.is_file():
        if wanted == "index.html":
            return Response("The web page isn't built yet: run `npm run build` in app/web\n", 503)
        raise HTTPException(404)
    changed = path.stat().st_mtime_ns
    packed = await request.app.state.shelf.get(f"file {path}", changed, _pack_file, path)
    return packed.answer(request, FOREVER if path.parent.name == "assets" else ASK_AGAIN)


def _pack_file(path: Path) -> Packed:
    return Packed.make(
        path.read_bytes(), mimetypes.guess_type(path.name)[0] or "application/octet-stream", level=9
    )


async def textures(request: Request) -> Response:
    """Every texture layer: RGBA, 16x16, one after the other."""
    return (await request.app.state.shelf.get("textures", None, _pack_textures)).answer(request)


def _pack_textures() -> Packed:
    return Packed.make(Assets.load().textures()[1], "application/octet-stream")


async def palette_blocks(request: Request) -> Response:
    """The blocks one can place, in the game's order."""
    return (await request.app.state.shelf.get("palette", None, _pack_palette)).answer(request)


def _pack_palette() -> Packed:
    registry = Registry.load()
    blocks = [
        block | {"derived": sorted(registry.derived(block["id"]))} for block in Assets.load().placeable()
    ]
    return Packed.make(json.dumps(blocks).encode(), "application/json")


async def models(request: Request) -> Response:
    """How the given states look: a list of names in, a list of baked models out, in the same order."""
    states = await _json(request)
    if (
        not isinstance(states, list)
        or len(states) > MAX_ASKED_MODELS
        or not all(isinstance(state, str) for state in states)
    ):
        raise HTTPException(400, f"send a JSON list of at most {MAX_ASKED_MODELS:,} block states")

    def make() -> bytes:
        assets = Assets.load()
        return gzip.compress(json.dumps([assets.model(s) for s in states], separators=(",", ":")).encode(), 1)

    return Response(
        await asyncio.to_thread(make), headers={"Content-Encoding": "gzip"}, media_type="application/json"
    )


# designs


def _room(request: HTTPConnection) -> Room:
    return request.app.state.hub.room(request.path_params["slug"])


async def _body(request: Request, limit: int) -> bytes:
    parts, size = [], 0
    async for part in request.stream():
        size += len(part)
        if size > limit:
            raise HTTPException(413, f"that is too big; the limit is {limit // 1024 // 1024} MB")
        parts.append(part)
    return b"".join(parts)


async def _json(request: Request) -> Any:
    try:
        return json.loads(await _body(request, MAX_JSON))
    except (ValueError, RecursionError) as error:
        raise HTTPException(400, f"this is not JSON: {error}") from None


async def _object(request: Request, **fields: type) -> dict[str, Any]:
    """A JSON object with exactly these fields."""
    body = await _json(request)
    if (
        not isinstance(body, dict)
        or body.keys() != fields.keys()
        or not all(isinstance(body[name], kind) for name, kind in fields.items())
    ):
        raise HTTPException(400, f"send a JSON object with: {', '.join(fields)}")
    return body


async def designs(request: Request) -> Response:
    return JSONResponse(await asyncio.to_thread(request.app.state.hub.listing))


async def create_design(request: Request) -> Response:
    name = (await _object(request, name=str))["name"]
    return JSONResponse({"slug": await asyncio.to_thread(request.app.state.hub.create, name)}, 201)


async def design(request: Request) -> Response:
    room = _room(request)
    return JSONResponse(
        {"slug": room.slug, **await room.run(design_json)}, headers={"Cache-Control": "no-store"}
    )


async def blocks(request: Request) -> Response:
    """Every section of the design as it is now."""
    room = _room(request)
    edition, version, sections = await room.run(
        lambda session: (room.edition, session.version, session.blocks.sections)
    )
    tag = f"{edition}-{version}"
    packed = await request.app.state.shelf.get(
        f"blocks {room.slug}", tag, _pack_blocks, tag, version, sections
    )
    return packed.answer(request)


def _pack_blocks(tag: str, version: int, sections: dict) -> Packed:
    return Packed.make(frame(b"SSB1", version, sections), "application/octet-stream", tag, level=1)


async def restore(request: Request) -> Response:
    commit = (await _object(request, commit=str))["commit"]
    change = await _room(request).run(lambda session: session.restore(commit))
    return JSONResponse({"version": change.version})


async def export(request: Request) -> Response:
    room = _room(request)
    written = await request.app.state.hub.export(room)
    return FileResponse(
        written.path, media_type="application/octet-stream", filename=written.path.name,
        headers={"Cache-Control": "no-store"},
    )  # fmt: skip


async def bring_in(request: Request) -> Response:
    """The body is a `.litematic`; `?name=` is what the file was called."""
    room = _room(request)
    data = await _body(request, MAX_IMPORT)
    part, ops, warnings = await room.bring_in(HUMAN, request.query_params.get("name", "import"), data)
    change = await room.run(lambda session: session.submit(HUMAN, f"Import {part}", ops))
    return JSONResponse({"part": part, "version": change.version, "warnings": warnings}, 201)


# the live connection


async def live(websocket: WebSocket) -> None:
    """One browser on one design: its edits come in, everybody's changes go out."""
    try:
        room = _room(websocket)
    except ValueError as error:
        return await websocket.close(1008, str(error)[:120])
    await websocket.accept()

    async def send(message: str | bytes) -> None:
        await (websocket.send_text if isinstance(message, str) else websocket.send_bytes)(message)

    client = Client(send)
    tasks = [asyncio.create_task(client.pump()), asyncio.create_task(_listen(websocket, room, client))]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        room.leave(client)
        for task in tasks:
            task.cancel()
        for result in await asyncio.gather(*tasks, return_exceptions=True):
            if isinstance(result, ValueError):  # the design can't be opened, and this says why
                await websocket.close(1008, str(result)[:120])
            elif isinstance(result, Exception) and not isinstance(result, WebSocketDisconnect):
                _log.error("the live connection of %s broke", room.slug, exc_info=result)


async def _listen(websocket: WebSocket, room: Room, client: Client) -> None:
    await room.join(client)
    while True:
        message = await websocket.receive()
        if message["type"] == "websocket.disconnect":
            return
        client.reply(await _answer(room, message.get("text")))


async def _answer(room: Room, text: str | None) -> dict[str, Any]:
    try:
        request = json.loads(text or "")
    except ValueError, RecursionError:
        request = None
    if not isinstance(request, dict):
        return {"re": None, "ok": False, "error": "send one JSON object per message"}
    reply = {"re": request.get("id"), "ok": True}
    try:
        return reply | await _do(room, request)
    except ValueError as error:
        return reply | {"ok": False, "error": str(error), "suggestions": suggestions(error)}
    except Exception as error:
        _log.exception("a request of the page to %s failed", room.slug)
        return reply | {"ok": False, "error": f"something broke inside the studio: {error!r}"[:500]}


async def _do(room: Room, request: dict[str, Any]) -> dict[str, Any]:
    """What James can do from the page. Whoever has the cookie is James."""

    def text(name: str, default: str | None = None) -> str:
        value = request.get(name, default)
        if not isinstance(value, str):
            raise ValueError(f"{name!r} must be text")
        return value

    kind = request.get("type")
    if kind == "apply":
        label, ops = text("label", "Edit"), request.get("ops")
        change = await room.run(lambda session: session.submit(HUMAN, label, ops))
    elif kind == "undo":
        version = request.get("version")
        if version is not None and type(version) is not int:
            raise ValueError("'version' must be the number of the change to take back")
        change = await room.run(lambda session: session.undo(HUMAN, version))
    elif kind == "redo":
        change = await room.run(lambda session: session.redo(HUMAN))
    elif kind == "accept":
        proposal, revision = text("proposal"), request.get("revision")
        if type(revision) is not int:
            raise ValueError("'revision' must be the number of the proposal's revision on the screen")
        change = await room.run(lambda session: session.accept(proposal, revision, HUMAN))
    elif kind == "reject":
        proposal, note = text("proposal"), text("note", "")
        await room.run(lambda session: session.reject(proposal, HUMAN, note))
        return {}
    elif kind == "save":
        message = text("message", "")
        return {"commit": await room.run(lambda session: session.save_point(message))}
    else:
        raise ValueError(f"unknown request {str(kind)[:40]!r}; use apply, undo, redo, accept, reject or save")
    return done_json(change)


# putting it together


def make_app(hub: Hub, guard: Auth, hosts: Hosts, socket_path: Path) -> ASGIApp:
    @contextlib.asynccontextmanager
    async def life(_app: Starlette) -> AsyncIterator[None]:
        with _private_files():
            bridge = await asyncio.start_unix_server(
                lambda reader, writer: ai_tools.serve(hub, reader, writer), socket_path, limit=MAX_JSON
            )
        chores = [asyncio.create_task(hub.reap()), asyncio.create_task(_warm_up())]
        try:
            yield
        finally:
            for chore in chores:
                chore.cancel()
            bridge.close()
            await hub.close()

    app = Starlette(
        lifespan=life,
        routes=[
            Route("/link", open_link, methods=["GET"]),
            Route("/api/designs", designs, methods=["GET"]),
            Route("/api/designs", create_design, methods=["POST"]),
            Route("/api/designs/{slug}", design, methods=["GET"]),
            Route("/api/designs/{slug}/blocks", blocks, methods=["GET"]),
            Route("/api/designs/{slug}/restore", restore, methods=["POST"]),
            Route("/api/designs/{slug}/import", bring_in, methods=["POST"]),
            Route("/api/designs/{slug}/export.litematic", export, methods=["GET"]),
            Route("/api/textures", textures, methods=["GET"]),
            Route("/api/palette-blocks", palette_blocks, methods=["GET"]),
            Route("/api/models", models, methods=["POST"]),
            WebSocketRoute("/ws/{slug}", live),
            Route("/d/{slug}", page, methods=["GET"]),
            Route("/{file:path}", page, methods=["GET"]),
        ],
        exception_handlers={
            UnknownDesign: lambda _r, e: problem(404, str(e)),
            ValueError: lambda _r, e: problem(400, str(e), suggestions(e)),
            AssetsError: lambda _r, e: problem(503, str(e)),
            HTTPException: lambda _r, e: problem(e.status_code, e.detail),
        },  # type: ignore[dict-item]
    )
    app.state.hub, app.state.auth, app.state.shelf = hub, guard, Shelf()
    return Gate(app, guard, hosts)


async def _warm_up() -> None:
    """Have the block models ready before the first page asks. If that fails, the page is told why."""
    with contextlib.suppress(AssetsError):
        await asyncio.to_thread(Assets.load)


@contextlib.contextmanager
def _private_files():
    old = os.umask(0o177)
    try:
        yield
    finally:
        os.umask(old)


class AlreadyRunning(RuntimeError):
    """Another studio holds the port or the socket."""


def serve() -> None:
    """Run until told to stop (SIGTERM or Ctrl+C); every design is committed on the way out."""
    from .bridge import running

    if running():
        raise AlreadyRunning("the studio is already running")
    listener = listen(config.PORT)
    config.DESIGNS.mkdir(parents=True, exist_ok=True)
    app = make_app(Hub(), Auth(config.CONFIG), Hosts(tailnet_name), config.SOCKET)
    uvicorn.Server(server_settings(app)).run(sockets=[listener])


def listen(port: int) -> socket.socket:
    # Saying TCP aloud matters: asyncio turns off Nagle's 40 ms delay only on sockets that name it.
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listener.bind(("127.0.0.1", port))
    except OSError as error:
        listener.close()
        raise AlreadyRunning(f"port {port} is taken by another program ({error.strerror})") from None
    listener.listen(100)  # from here on a browser waits instead of being refused, while we are still starting
    return listener


def server_settings(app: ASGIApp) -> uvicorn.Config:
    return uvicorn.Config(
        app,
        http=Door,
        log_level="warning",
        access_log=False,
        server_header=False,
        proxy_headers=False,
        ws_max_size=MAX_JSON,
        ws_per_message_deflate=False,
        timeout_graceful_shutdown=2,
    )
