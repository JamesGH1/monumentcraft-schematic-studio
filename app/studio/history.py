"""A design's private Git history: the few git commands we need, run without a shell, hooks, or anyone's
personal configuration."""

from __future__ import annotations

import io
import os
import re
import signal
import subprocess
import tarfile
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from .design import DesignError

STUDIO = "Schematic Studio"
GIT_SECONDS = 120
ORPHAN_SECONDS = 2
"""How long a git of a studio that was killed may still be finishing its work."""
LOOSE_OBJECTS = 1000
"""From about this many files on, the history is packed."""
MAX_MESSAGE = 2000
SETTINGS = (
    *("core.hooksPath=/dev/null", "core.fsmonitor=false", "commit.gpgSign=false"),
    *("core.fsync=all", "core.fsyncMethod=batch"),  # a commit is there after a power cut too
)
_NO_PUSH = """#!/bin/sh
echo "This design is private: it is never pushed anywhere." >&2
exit 1
"""


@dataclass(frozen=True)
class Commit:
    id: str
    author: str
    time: int
    """Seconds since 1970."""
    message: str
    """As it was given, up to MAX_MESSAGE characters."""


class Git:
    def __init__(self, path: Path):
        self.path = path

    def commit(self, message: str, author: str) -> str | None:
        """Commit everything in the folder. None when nothing had changed."""
        self._run("add", "--all")
        if not self._run("diff", "--cached", "--name-only", "-z"):
            return None
        email = f"{author.split()[0].lower()}@studio.invalid"
        self._run("commit", "--quiet", f"--author={author} <{email}>", "--file=-", stdin=message.encode())
        return self._run("rev-parse", "HEAD").decode().strip()

    def history(self, limit: int = 50) -> list[Commit]:
        """Newest first."""
        return self._log("--branches", f"--max-count={int(limit)}")

    def about(self, commit: str) -> Commit:
        return self._of(commit, lambda: self._log("--max-count=1", f"{commit}^{{commit}}"))[0]

    def _log(self, *which: str) -> list[Commit]:
        out = self._run("log", *which, "-z", "--format=%H%n%an%n%at%n%B").decode()
        entries = (entry.split("\n", 3) for entry in out.split("\0") if entry)
        return [
            Commit(i, author, int(at), message.strip()[:MAX_MESSAGE]) for i, author, at, message in entries
        ]

    def files_at(self, commit: str) -> dict[str, bytes]:
        """Every plain file of an old version."""
        data = self._of(commit, lambda: self._run("archive", "--format=tar", f"{commit}^{{commit}}"))
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            return {m.name: tar.extractfile(m).read() for m in _plain(tar)}  # type: ignore[union-attr]

    def _of[T](self, commit: str, read: Callable[[], T]) -> T:
        if not re.fullmatch(r"[0-9a-f]{4,40}", commit):
            raise DesignError(f"{commit!r} is not a version id; take one from the history")
        try:
            return read()
        except DesignError:
            raise DesignError(f"this design has no version {commit}") from None

    def tidy(self) -> None:
        """Pack the history when it has become many small files. Git never does so by itself: `gc.auto` is 0."""
        if sum(1 for _ in (self.path / ".git" / "objects").glob("??/*")) > LOOSE_OBJECTS:
            self._run("gc", "--quiet")

    def clear_locks(self, wait: bool = True) -> None:
        """Take away the locks of a git that was killed; with one there no commit works any more. We are the
        only one who writes here, so a lock that stays belongs to nobody."""
        until = time.monotonic() + ORPHAN_SECONDS * wait
        while (locks := list((self.path / ".git").rglob("*.lock"))) and time.monotonic() < until:
            time.sleep(0.05)
        for lock in locks:
            lock.unlink(missing_ok=True)

    def start(self) -> None:
        self._run("init", "--quiet", "--initial-branch=main", "--template=")
        self._run("config", "user.name", STUDIO)
        self._run("config", "user.email", "studio@studio.invalid")
        self._run("config", "gc.auto", "0")
        hook = self.path / ".git" / "hooks" / "pre-push"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text(_NO_PUSH)
        hook.chmod(0o700)

    def _run(self, *args: str, stdin: bytes = b"") -> bytes:
        command = ["git", *(a for s in SETTINGS for a in ("-c", s)), *args]
        environment = {
            "PATH": os.environ.get("PATH", os.defpath),
            "LC_ALL": "C.UTF-8",
            "GIT_DIR": str(self.path / ".git"),
            "GIT_WORK_TREE": str(self.path),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
        }
        try:
            git = subprocess.Popen(
                command,
                cwd=self.path,
                env=environment,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                process_group=0,
            )
        except OSError as e:
            raise DesignError(f"git could not start: {e}") from None
        with git:
            try:
                out, complaint = git.communicate(stdin, timeout=GIT_SECONDS)
            except BaseException as e:
                os.killpg(git.pid, signal.SIGKILL)  # with the helpers it started
                git.wait()
                self.clear_locks(wait=False)
                if isinstance(e, subprocess.TimeoutExpired):
                    raise DesignError(f"git {args[0]} took longer than {GIT_SECONDS} seconds") from None
                raise
        if git.returncode:
            raise DesignError(f"git {args[0]} failed: {complaint.decode(errors='replace').strip()[:500]}")
        return out


def _plain(tar: tarfile.TarFile) -> Iterator[tarfile.TarInfo]:
    return (m for m in tar if m.isreg())
