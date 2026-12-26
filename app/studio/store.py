"""A design's folder: its files, written so that nothing gets lost.

A change is safe as soon as it stands in the journal, one line of JSON at the end of one file. From there a
thread of the store's own puts it into the design's files, a moment later: waiting for the disk to really hold
a file takes 10 ms, too long for somebody who is placing blocks. A file is only replaced once the disk holds
the journal's line about it, and the journal is only emptied once the disk holds all the files it speaks of. So
whatever stops the computer, opening the design again gives the state after some change, never half of one.
After a failure nothing more is written, until that opening has put things right.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import threading
from collections.abc import Collection, Iterable
from concurrent.futures import Future, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Literal

from . import config
from .design import MAIN, DesignError, Settings, check_name
from .history import STUDIO, Git
from .textfiles import ENDINGS, Files, check_title, in_file, settings_to_json, to_json

JOURNAL = ".studio/journal"
INCOMING = ".studio/incoming"
"""Imported files wait here until the part that shows them lands."""
WAITING = ".studio/waiting.json"
AT_ONCE = 16
"""Files written side by side: the disk takes 16 about as fast as one."""

_OURS = re.compile(r"design\.json|(generators|hand|imports|palettes|parts)/[a-z0-9_-]+\.[a-z]+")


Signature = tuple[int, int, int]
"""What tells one version of a file from another: when it was written, its size, its number on the disk."""


class OutsideChange(DesignError):
    """The files on disk are not the ones we last wrote."""


class Store:
    """One design folder. Only one Store may write to it; edits made behind its back are noticed and refused."""

    def __init__(self, path: Path):
        self.path = path.resolve()
        self._seen: dict[str, Signature] = {}
        """The design's files as we left them, but for the hand files."""
        self._hand_seen: dict[str, Signature] = {}
        self._hand_folder_seen = 0
        if not (self.path / "design.json").is_file():
            raise DesignError(f"{path} is not a design folder: it has no design.json")
        for name in ("design.json", ".studio"):
            if (self.path / name).is_symlink():
                raise DesignError(f"{path}/{name} is a link; a design folder may not contain links")
        self.cache.mkdir(parents=True, exist_ok=True)
        (self.path / INCOMING).mkdir(exist_ok=True)
        self.git = Git(self.path)
        self.git.clear_locks()
        self._disk = ThreadPoolExecutor(1, thread_name_prefix="disk")
        self._lock = threading.Lock()
        """Around the journal and what of it is not in the design's files yet."""
        self._behind: Files = {}
        self._last: Future[None] = Future()
        """Done when every file is in its place; and when one can't be, that is its exception, for good."""
        self._last.set_result(None)

    @property
    def cache(self) -> Path:
        return self.path / ".studio" / "cache"

    def next_run(self) -> int:
        """1 for the first time this design is opened, then 2, 3, …"""
        counter = self.path / ".studio" / "run"
        before = counter.read_text() if counter.is_file() else ""
        run = int(before) + 1 if before.isdecimal() else 1
        self._put(".studio/run", str(run).encode())
        return run

    # reading

    def load(self) -> dict[str, bytes]:
        """Every text file of the design. Changes that a crash kept from their files are completed first."""
        self.flush()
        for path, signature in self._scan().items():
            self._see(path, signature)
        self._hand_folder_seen = self._hand_folder()
        for left in (self.path / ".studio").glob("writing-*"):
            left.unlink()
        if files := self._journaled():
            try:
                self._put_all(files)
            except OSError as e:
                raise DesignError(
                    f"the last changes are safe, but can't be put in the design's files: {e}. Once that is "
                    "repaired, open the design again"
                ) from e
        with open(self.path / JOURNAL, "wb", opener=_no_links) as journal:
            _sync(journal.fileno())
        _sync_folders([self.path / ".studio"])
        return {p: self._read(p) for p in self._seen | self._hand_seen if not p.startswith("imports/")}

    def _journaled(self) -> Files:
        """What the journal's whole lines ask for, the last word on each file. A line that is cut short or
        damaged, and all after it, never got as far as the design's files."""
        files: Files = {}
        if (self.path / JOURNAL).exists():
            for line in self._read(JOURNAL).splitlines(keepends=True):
                try:
                    record = json.loads(line) if line.endswith(b"\n") else None
                except ValueError:
                    record = None
                if not isinstance(record, dict):
                    break
                files |= {p: t.encode() if isinstance(t, str) else t for p, t in record.items()}
        return files

    def import_path(self, name: str) -> Path:
        for folder in ("imports", INCOMING):
            path = self.path / folder / f"{name}.litematic"
            if path.is_file() and not path.is_symlink():
                return path
        raise DesignError(f"imports/{name}.litematic is missing from the design folder")

    def _read(self, path: str) -> bytes:
        with open(self.path / path, "rb", opener=_no_links) as f:
            return f.read()

    # writing

    def write(self, files: Files) -> None:
        """Keep all of these or, after a crash, none of them. They reach their places a moment later; what
        goes wrong then, the next call says."""
        if self._last.done():  # else our own files are changing just now, and the next call looks
            self._raise_trouble()
            self.refuse_outside_changes(files)
        texts = {path: data.decode() if isinstance(data, bytes) else data for path, data in files.items()}
        line = json.dumps(texts).encode() + b"\n"
        with self._lock:
            self._note(line)
            self._behind |= files
        self._last = self._disk.submit(self._catch_up, self._last)

    def _note(self, line: bytes) -> None:
        """Add a line to the journal, or nothing: half a line would hide those that follow it."""
        journal = self.path / JOURNAL
        size = journal.stat().st_size
        try:
            with open(journal, "ab", opener=_no_links) as file:
                file.write(line)
        except OSError as e:
            os.truncate(journal, size)
            raise DesignError(f"the change could not be saved, so it was not made: {e.strerror}") from e

    def flush(self) -> None:
        """Wait until everything written so far is in the design's files."""
        wait([self._last])
        self._raise_trouble()

    def commit(self, message: str, author: str) -> str | None:
        """Put the folder as it is into the history. None when nothing had changed."""
        self.flush()
        self.refuse_outside_changes()
        return self.git.commit(message, author)

    def add_import(self, name: str, data: bytes) -> None:
        """Take in a `.litematic`. It joins the design together with the part that shows it, and is forgotten
        when none does. A file, once there, never changes. May be called from any thread."""
        check_name(name, "import")
        for folder in ("imports", INCOMING):
            if (self.path / folder / f"{name}.litematic").exists():
                if self._read(f"{folder}/{name}.litematic") != data:
                    raise DesignError(f"the design already has another import {name}; choose a new name")
                return
        self._put(f"{INCOMING}/{name}.litematic", data)
        _sync_folders([self.path / INCOMING])

    def arriving(self, sources: Iterable[str]) -> Files:
        """The imports among these that must join the design's files now."""
        paths = (f"imports/{name}.litematic" for name in sources)
        return {path: True for path in paths if path not in self._seen}

    def forget_incoming(self, but: Collection[str]) -> None:
        """Remove the imports that no part shows and nobody waits for; `but` are named as in a part's file."""
        for file in (self.path / INCOMING).iterdir():
            if f"imports/{file.name}" not in but:
                file.unlink()

    def keep_waiting(self, data: bytes) -> None:
        """Keep what waits for James, or for an AI to hear of it. No part of the design, and of its history."""
        self._put(WAITING, data)
        _sync_folders([self.path / ".studio"])

    def kept_waiting(self) -> bytes | None:
        return self._read(WAITING) if (self.path / WAITING).exists() else None

    def refuse_outside_changes(self, writing: Files | None = None) -> None:
        """Raise when somebody else changed the design's files. There can be thousands of hand files, so before
        an edit only the ones it is `writing` are looked at, and whether any came, went or was replaced; the
        next commit looks at them all."""
        if writing is not None and self._hand_folder() == self._hand_folder_seen:
            seen = self._seen | {p: self._hand_seen[p] for p in writing if p in self._hand_seen}
            now = self._scan(hand=False) | self._look(p for p in writing if p.startswith("hand/"))
        else:
            seen, now = self._seen | self._hand_seen, self._scan()
        if now != seen:
            path = min(p for p in now.keys() | seen.keys() if now.get(p) != seen.get(p))
            raise OutsideChange(
                f"{path} was changed outside the studio while the design was open. Nothing was written; "
                "open the design again to continue from the files on disk"
            )

    def _raise_trouble(self) -> None:
        if trouble := self._last.exception():
            raise OutsideChange(
                f"the last change is safe, but could not be put in its files: {trouble}. "
                "Open the design again to complete it"
            )

    def _see(self, path: str, signature: Signature | None) -> None:
        files = self._hand_seen if path.startswith("hand/") else self._seen
        files.pop(path, None)
        if signature:
            files[path] = signature

    def _hand_folder(self) -> int:
        """Changes whenever a file in it is made, removed or replaced."""
        folder = self.path / "hand"
        return folder.stat().st_mtime_ns if folder.is_dir() else 0

    def _look(self, paths: Iterable[str]) -> dict[str, Signature]:
        found = {}
        for path in paths:
            with contextlib.suppress(FileNotFoundError):
                found[path] = _signature((self.path / path).lstat())
        return found

    def _scan(self, hand: bool = True) -> dict[str, Signature]:
        """Every file that belongs to the design, with what tells one version of it from another."""
        found = {}
        for folder, ending in ENDINGS.items():
            if folder == "hand" and not hand:
                continue
            top = self.path / folder
            if top.is_symlink():
                raise DesignError(f"{folder} is a link; a design folder may not contain links")
            if not top.is_dir():
                continue
            with os.scandir(top) as entries:
                for entry in entries:
                    if not entry.name.endswith(ending):
                        continue
                    path = f"{folder}/{entry.name}"
                    if not entry.is_file(follow_symlinks=False):
                        raise DesignError(f"{path} is not a plain file")
                    if folder != "hand":
                        in_file(path, lambda e=entry, n=ending: check_name(e.name.removesuffix(n), "file"))
                    found[path] = _signature(entry.stat(follow_symlinks=False))
        found["design.json"] = _signature((self.path / "design.json").lstat())
        return found

    # in the disk thread

    def _catch_up(self, before: Future[None]) -> None:
        """Put everything the journal has into the files, then empty it. Changes that came while the one before
        was busy go together, and find nothing to do when their own turn comes."""
        before.result()  # raises what went wrong there: then the journal must stay as it is
        with self._lock:
            files = dict(self._behind)
        if not files:
            return
        with open(self.path / JOURNAL, "rb", opener=_no_links) as journal:
            _sync(journal.fileno())
        self._put_all(files)
        with self._lock:
            self._behind = {
                path: data for path, data in self._behind.items() if data is not files.get(path, self)
            }
            if not self._behind:
                os.truncate(self.path / JOURNAL, 0)

    def _put_all(self, files: Files) -> None:
        """Returns when the disk holds them."""
        for path in files:
            if not _OURS.fullmatch(path):
                raise DesignError(f"{path!r} is not a file of a design")
        with ThreadPoolExecutor(min(AT_ONCE, len(files))) as pool:
            signatures = list(pool.map(self._put, files, files.values()))
        _sync_folders({(self.path / path).parent for path in files})
        for path, signature in zip(files, signatures, strict=True):
            self._see(path, signature)
        self._hand_folder_seen = self._hand_folder()

    def _put(self, path: str, data: bytes | Literal[True] | None) -> Signature | None:
        target = self.path / path
        if data is None:
            target.unlink(missing_ok=True)
            return None
        if data is True:
            waiting = self.path / INCOMING / target.name
            if not waiting.exists():  # it went into its place before the crash that we are repairing
                return _signature(target.lstat())
            data = waiting.read_bytes()
        target.parent.mkdir(exist_ok=True)
        new = self.path / ".studio" / f"writing-{threading.get_ident()}"
        with open(new, "wb", opener=_no_links) as f:
            f.write(data)
            f.flush()
            _sync(f.fileno())
            signature = _signature(os.fstat(f.fileno()))
        os.replace(new, target)
        return signature


_sync = os.fsync


def _sync_folders(folders: Iterable[Path]) -> None:
    """Make the disk hold which files are in these folders."""
    for folder in folders:
        if folder.exists():
            handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
            try:
                _sync(handle)
            finally:
                os.close(handle)


def _no_links(path: str, flags: int) -> int:
    return os.open(path, flags | os.O_NOFOLLOW, 0o600)


def _signature(stat: os.stat_result) -> Signature:
    return stat.st_mtime_ns, stat.st_size, stat.st_ino


def create(slug: str, name: str, root: Path | None = None) -> Path:
    """Make an empty design with its own private Git repository."""
    path = (root or config.DESIGNS) / check_name(slug, "design")
    if path.exists():
        raise DesignError(f"there is already a design called {slug!r}")
    settings = Settings(name=check_title(name), minecraft=config.MINECRAFT)
    (path / "palettes").mkdir(parents=True)
    git = Git(path)
    git.start()
    for file_name, data in (
        (".gitignore", b"/.studio/\n"),
        (f"palettes/{MAIN}.json", to_json({})),
        ("design.json", to_json(settings_to_json(settings))),
    ):
        with open(path / file_name, "xb") as file:
            file.write(data)
            file.flush()
            _sync(file.fileno())
    _sync_folders([path / "palettes", path, path.parent])
    git.commit(f"Start the design {name}", STUDIO)
    return path
