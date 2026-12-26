"""All designs: which there are, which of them are open, and the heavy work that they share."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from . import config, litematic
from .auth import tailnet_url
from .design import DesignError, check_name
from .room import Room, free_name, slug_of
from .store import create

REAP_SECONDS = 30
GENERATORS_AT_ONCE = 2
"""In all designs together. Each may take 1.5 GB."""

_log = logging.getLogger(__name__)


class Hub:
    """All rooms. Lives as long as the server."""

    def __init__(self, root: Path = config.DESIGNS):
        self.root = root
        self._rooms: dict[str, Room] = {}
        self._heavy = ThreadPoolExecutor(1, thread_name_prefix="heavy")
        self.generators = ThreadPoolExecutor(GENERATORS_AT_ONCE, thread_name_prefix="generator")
        self._address: str | None = None

    async def heavy[T](self, work: Callable[[], T]) -> T:
        """Long work that only reads: exports and pictures. One at a time, to keep memory in hand."""
        return await asyncio.get_running_loop().run_in_executor(self._heavy, work)

    async def export(self, room: Room) -> litematic.Written:
        """Write the design as a `.litematic` into its exports folder, over the one before."""
        session = await room.session()

        def write() -> litematic.Written:
            folder = room.path / ".studio" / "exports"
            folder.mkdir(parents=True, exist_ok=True)
            model, name = session.model, session.design.settings.name
            return litematic.write(
                folder / f"{room.slug}.litematic",
                model.blocks,
                session.states,
                name=name,
                author=config.PERSON,
            )

        return await self.heavy(write)

    async def address(self) -> str:
        """Where the studio opens: on the private network once Tailscale forwards it, else on this machine."""
        if self._address is None:
            self._address = await asyncio.to_thread(tailnet_url, config.PORT)
        return self._address or f"http://127.0.0.1:{config.PORT}"

    def room(self, slug: str) -> Room:
        """The room of a design that exists, or an UnknownDesign."""
        path = self.root / check_name(slug, "design")
        there = not path.is_symlink() and (path / "design.json").is_file()
        if slug in self._rooms and (not there or self._rooms[slug].replaced):
            self._rooms.pop(slug).abandon()
        if not there:
            raise UnknownDesign(
                f"there is no design {slug!r}; the designs are: {', '.join(self.slugs()) or 'none'}"
            )
        if slug not in self._rooms:
            self._rooms[slug] = Room(slug, path, self.generators)
        return self._rooms[slug]

    def slugs(self) -> list[str]:
        """Every design. A link to a folder elsewhere is none: what we write must stay in here."""
        folders = (file.parent for file in self.root.glob("*/design.json"))
        return sorted(folder.name for folder in folders if not folder.is_symlink())

    def listing(self) -> list[dict[str, Any]]:
        """Every design without opening it: slug, name, when it last changed. Latest first."""
        found = []
        for slug in self.slugs():
            folder = self.root / slug
            try:
                name = json.loads((folder / "design.json").read_bytes())["name"]
            except OSError, ValueError, KeyError, TypeError:
                name = slug
            places = (
                folder,
                *(folder / sub for sub in ("design.json", "hand", "parts", "palettes", "generators")),
            )
            changed = max(place.stat().st_mtime for place in places if place.exists())
            found.append({"slug": slug, "name": name, "changed": changed})
        return sorted(found, key=lambda design: -design["changed"])

    def create(self, name: str) -> str:
        """Make an empty design and return its slug, taken from the name."""
        slug = free_name(slug_of(name), {path.name for path in self.root.glob("*")})
        create(slug, name, self.root)
        return slug

    async def reap(self) -> None:
        """Close designs nobody has used for a while, to give their memory back."""
        while True:
            await asyncio.sleep(REAP_SECONDS)
            for room in list(self._rooms.values()):
                if room.idle:
                    try:
                        await room.close()
                    except Exception:
                        _log.exception("could not close %s cleanly", room.slug)

    async def close(self) -> None:
        for result in await asyncio.gather(*(r.shut() for r in self._rooms.values()), return_exceptions=True):
            if isinstance(result, BaseException):
                _log.error("a design was not saved cleanly", exc_info=result)


class UnknownDesign(DesignError):
    """No design has this name."""


def suggestions(error: BaseException | None) -> list[str]:
    """The near matches of a wrong block name, however deep in the chain of errors it sits."""
    while error is not None:
        if found := getattr(error, "suggestions", None):
            return found
        error = error.__cause__
    return []
