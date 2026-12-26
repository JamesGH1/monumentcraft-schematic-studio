"""One open design and the browsers watching it.

Each design has a `Room` with one worker thread of its own: everything that touches the session happens
there, one thing after another, so the event loop never waits and a slow design never holds up another.
"""

from __future__ import annotations

import asyncio
import hashlib
import itertools
import json
import logging
import re
import secrets
import time
import unicodedata
from collections import deque
from collections.abc import Callable, Container, Mapping
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np

from .changes import Change
from .compose import Missing
from .design import EMPTY, DesignError
from .grid import Key
from .session import ImportCheck, Session
from .store import OutsideChange
from .wire import (
    NO_PROPOSAL,
    RESYNC,
    change_json,
    decision_json,
    frame,
    past_json,
    proposal_news,
    source_json,
)

IDLE_SECONDS = 2 * 60 * 60
"""What James did can be taken back for as long as the design is open."""
BESIDE = 8
"""Blocks of air between the build and a file that is brought in."""
REFRESH_PAUSE = 0.3
QUICK_SECONDS = 0.02
OUTBOX_BYTES = 32 * 1024 * 1024
"""How far a browser may fall behind before it is told to load everything again."""

_log = logging.getLogger(__name__)


class Client:
    """One browser. What it can't take in time is dropped and replaced by a request to load again."""

    def __init__(self, send: Callable[[str | bytes], Any]):
        self._send = send
        self._news: deque[str | bytes] = deque()
        self._replies: deque[str] = deque()
        self._waiting = asyncio.Event()
        self._bytes = 0
        self.stopped = False

    def tell(self, *messages: str | bytes) -> bool:
        """Queue some news. False when it was so far behind that it must start again instead."""
        keeps_up = self._bytes <= OUTBOX_BYTES
        if not keeps_up:
            self._news.clear()
            self._bytes = 0
            messages = (RESYNC,)
        self._news += messages
        self._bytes += sum(map(len, messages))
        self._waiting.set()
        return keeps_up

    def reply(self, message: dict[str, Any]) -> None:
        """An answer to something this browser asked; never dropped, and sent after the news that led to it."""
        self._replies.append(json.dumps(message))
        self._waiting.set()

    def stop(self) -> None:
        """End the connection. The page connects again and finds what is there now."""
        self.stopped = True
        self._waiting.set()

    async def pump(self) -> None:
        """Send what is waiting, for as long as the connection lives."""
        while True:
            await self._waiting.wait()
            if self.stopped:
                return
            while self._news:
                message = self._news.popleft()
                self._bytes -= len(message)
                await self._send(message)
            if self._replies:
                await self._send(self._replies.popleft())
            elif not self._news:
                self._waiting.clear()


class Room:
    """One design: its session (opened when first needed), its worker thread, and the browsers in it."""

    def __init__(self, slug: str, path: Path, generators: ThreadPoolExecutor):
        self.slug, self.path = slug, path
        self.folder = _identity(path)
        self.clients: set[Client] = set()
        self.used = time.monotonic()
        self.edition = ""
        """Together with the version it names one state of the blocks, whatever happened to the folder."""
        self._generators = generators
        self._worker = ThreadPoolExecutor(1, thread_name_prefix=f"design-{slug}")
        self._loop = asyncio.get_running_loop()
        self._session: Session | None = None
        self._gone = False
        self._states_told = 0
        self._stale_told: Any = None
        self._proposal_told: tuple[str, Mapping[Key, np.ndarray]] = ("", {})
        """What everybody in here knows, so that they only hear what is new."""
        self._decided = asyncio.Event()
        self._changed = 0.0
        self._refreshing: asyncio.Task[None] | None = None
        self._refresh_seconds = REFRESH_PAUSE

    # working with the session

    async def run[T](self, work: Callable[[Session], T]) -> T:
        """Do `work` with the session, after everything asked for earlier. It runs to its end even when
        the one who asked is gone.

        When it needs a generator's output that isn't there, that is made outside the design's thread, where
        James goes on editing meanwhile, and then the work starts again from the beginning."""
        self.used = time.monotonic()
        made: set[str] = set()
        try:
            while True:
                if self._gone:
                    raise DesignError(
                        f"the folder of {self.slug} was removed or replaced; open the design again"
                    )
                try:
                    return await self._loop.run_in_executor(self._worker, self._do, work)
                except Missing as missing:
                    if missing.needs.keys() <= made:
                        raise RuntimeError("what a generator made is gone from the cache at once") from None
                    made |= missing.needs.keys()
                    makers = missing.needs.values()
                    await asyncio.gather(*(self._loop.run_in_executor(self._generators, m) for m in makers))
        except OutsideChange:
            self.broadcast(RESYNC, NO_PROPOSAL)
            self._decided.set()
            raise
        finally:
            self.used = time.monotonic()

    async def session(self) -> Session:
        """The session for reading only: its models never change, so this doesn't wait for a running change."""
        self.used = time.monotonic()
        return self._session or await self.run(lambda session: session)

    async def decision(self, proposal: str, seconds: float) -> None:
        """Wait until this proposal is no longer pending, or the time is up."""
        try:
            async with asyncio.timeout(seconds):
                while True:
                    self._decided.clear()
                    pending = (await self.session()).proposal
                    if pending is None or pending.id != proposal:
                        return
                    await self._decided.wait()
        except TimeoutError:
            pass

    async def bring_in(
        self,
        actor: str,
        file_name: str,
        data: bytes,
        part: str | None = None,
        at: list[int] | None = None,
    ) -> tuple[str, list[dict[str, Any]], list[str]]:
        """Take in a `.litematic`. Returns the part's id, the operation that shows it, and what of the file
        could not be taken over as it was. The file joins the design when that operation lands. Unless told
        where, it goes beside what is there: to its east, on its lowest level."""
        session = await self.session()
        model = session.seen_by(actor)
        name = slug_of(file_name.removesuffix(".litematic"))
        part = part or free_name(name, model.design.parts)
        name = f"{name}-{hashlib.sha256(data).hexdigest()[:8]}"

        def look() -> tuple[ImportCheck, list[int]]:
            file, build = session.check_import(name, data), model.blocks.box()
            if not build or not file.box:
                return file, [0, 0, 0]
            corner = build[3] + 1 + BESIDE, build[1], build[2]
            return file, [a - b for a, b in zip(corner, file.box, strict=False)]

        file, beside = await asyncio.to_thread(look)
        ops = [{"op": "part_put", "id": part, "import": file.source, "at": at or beside}]
        return part, ops, file.warnings

    async def close(self) -> None:
        """Commit and let go of the session. The next use opens it again."""
        await self._loop.run_in_executor(self._worker, self._close)

    async def shut(self) -> None:
        self._stop_refreshing()
        try:
            await self.close()
        finally:
            self._worker.shutdown(wait=False)

    def abandon(self) -> None:
        """The folder is not the one we opened any more. Write nothing into what is there now."""
        self._gone = True
        self._stop_refreshing()
        self._decided.set()
        for client in self.clients:
            client.stop()
        self._worker.submit(setattr, self, "_session", None)
        self._worker.shutdown(wait=False)

    @property
    def replaced(self) -> bool:
        return _identity(self.path) != self.folder

    @property
    def idle(self) -> bool:
        session = self._session
        quiet = not self.clients and time.monotonic() - self.used > IDLE_SECONDS
        return quiet and session is not None and session.proposal is None

    def _do[T](self, work: Callable[[Session], T]) -> T:
        if self._session is None:
            session = self._session = Session.open(self.path)
            session.composer.runs_here = False  # from now on see `run`
            session.listen(partial(self._heard, session))
            self._states_told, self._stale_told = 0, session.model.stale
            self.edition = secrets.token_hex(4)
            if session.proposal:  # for those who were here before the design was opened again
                self._heard(session, "proposal", session.proposal)
        try:
            return work(self._session)
        except OutsideChange:
            self._session = None  # the files on disk win; nothing of ours is left to write
            raise

    def _close(self) -> None:
        session, self._session = self._session, None
        if session:
            session.close()

    # telling the browsers

    def broadcast(self, *messages: str | bytes) -> None:
        for client in self.clients:
            if not client.tell(*messages):
                self._loop.create_task(self._tell_proposal(client))

    async def _tell_proposal(self, client: Client) -> None:
        """What a browser that starts again can't fetch by itself."""
        await self.run(lambda session: self._soon(client.tell, *self._whole_proposal(session)))

    async def join(self, client: Client) -> None:
        """Let a browser in: from here on it hears everything, starting with the pending proposal."""

        def let_in(session: Session) -> None:
            hello = {"type": "hello", "version": session.version, "slug": self.slug}
            self._soon(client.tell, json.dumps(hello), *self._whole_proposal(session))
            self._soon(lambda: client.stopped or self.clients.add(client))  # it may be gone again by then

        await self.run(let_in)

    def leave(self, client: Client) -> None:
        client.stop()
        self.clients.discard(client)

    def _soon(self, tell: Callable[..., Any], *messages: Any) -> None:
        """From the worker thread. All news goes this one way, so that it arrives in the order it happened."""
        self._loop.call_soon_threadsafe(partial(tell, *messages))

    def _heard(self, session: Session, kind: str, payload: Any) -> None:
        """The session's listener. Runs in the worker thread, in the middle of the change."""
        if kind == "change":
            messages = self._change_news(session, payload)
            self._soon(self._refresh_soon)
        elif kind == "proposal":
            told = self._proposal_told[1] if payload.id == self._proposal_told[0] else {}
            messages = proposal_news(payload, session.version, told, self._new_states(session))
            self._proposal_told = payload.id, payload.sections
        elif kind == "closed":
            messages = [json.dumps({"type": "closed", **decision_json(payload)}), NO_PROPOSAL]
            self._soon(self._decided.set)
        else:
            messages = [json.dumps({"type": "history", **past_json(session)})] if self.clients else []
        if kind in ("change", "proposal"):  # these carried the new names to everybody
            self._states_told = len(session.states)
        self._soon(self.broadcast, *messages)

    def _change_news(self, session: Session, change: Change) -> list[str | bytes]:
        blocks = session.blocks.sections
        news = {"type": "change", **change_json(change), **self._new_states(session)}
        messages: list[str | bytes] = [
            json.dumps(news),
            frame(b"SSD1", change.version, {key: blocks.get(key, EMPTY) for key in change.blocks.sections}),
        ]
        if change.entries or session.model.stale is not self._stale_told:
            messages.append(json.dumps({"type": "parts", **source_json(session)}))
            self._stale_told = session.model.stale
        return messages

    def _whole_proposal(self, session: Session) -> list[str | bytes]:
        """For a browser that knows nothing of it, or perhaps an old state of it."""
        if session.proposal is None:
            return [NO_PROPOSAL]
        states = self._new_states(session)
        return [NO_PROPOSAL, *proposal_news(session.proposal, session.version, {}, states)]

    def _new_states(self, session: Session) -> dict[str, Any]:
        """State names the browsers may not know yet, and the id of the first of them."""
        return {"states_from": self._states_told, "states_added": session.states.names[self._states_told :]}

    # keeping the pending proposal true

    def _refresh_soon(self) -> None:
        self._changed = time.monotonic()
        if self._refreshing is None or self._refreshing.done():
            self._refreshing = self._loop.create_task(self._refresh())

    def _stop_refreshing(self) -> None:
        if self._refreshing:
            self._refreshing.cancel()

    async def _refresh(self) -> None:
        """Compute the pending proposal again on the design as it is now; the session tells when it differs.
        What is quick is done at once. What is slow waits until nobody edits, so that James's next click
        doesn't have to wait behind it."""
        try:
            while True:
                slow = self._refresh_seconds > QUICK_SECONDS
                pause = max(REFRESH_PAUSE, self._refresh_seconds) if slow else 0
                if (left := self._changed + pause - time.monotonic()) > 0:
                    await asyncio.sleep(left)
                    continue
                seen = self._changed
                await self.run(self._refresh_now)
                if self._changed == seen:
                    return
        except Exception:
            _log.exception(
                "the proposal in %s could not be computed again; the next change tries it", self.slug
            )

    def _refresh_now(self, session: Session) -> None:
        if session.proposal:
            started = time.monotonic()
            session.refresh()
            self._refresh_seconds = time.monotonic() - started


def _identity(folder: Path) -> tuple[int, int] | None:
    """Tells a folder from another one that was put in its place, also where the disk gives numbers out again:
    git writes HEAD once, when the design is made."""
    try:
        return folder.stat().st_ino, (folder / ".git" / "HEAD").stat().st_mtime_ns
    except OSError:
        return None


def slug_of(name: str) -> str:
    """`Void base (2:1)` -> `void-base-2-1`."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:48].strip("-") or "design"


def free_name(name: str, taken: Container[str]) -> str:
    """`name`, or `name-2`, `name-3`, … when it is taken."""
    return next(n for i in itertools.count(1) if (n := name if i == 1 else f"{name}-{i}") not in taken)
