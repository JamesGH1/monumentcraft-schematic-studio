"""Runs a generator, which is code nobody has checked, where it can do no harm.

bubblewrap gives it an empty world: no network, no home, no programs, only Python, numpy and the generator
library, all read-only. A systemd scope caps its memory, processes, processor time and life. The generator
is told nothing about the outside, and everything it sends back is checked before use.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import selectors
import shutil
import struct
import subprocess
import sys
import sysconfig
import time
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np

from .gen.build import LIMIT as REACH
from .gen.build import MOST_VALUES
from .states import Registry, StateError
from .transform import turn
from .worker import MAGIC

HERE = Path(__file__).resolve().parent
LIBRARY = HERE / "gen"
WORKER = HERE / "worker.py"

MAX_CODE = 256 * 1024
MAX_HEADER = 4 * 1024 * 1024
MAX_VALUE = 300
MAX_MARKS = 4096
MAX_PARAMETERS = 200
MAX_PRINTED = 8 * 1024 * 1024
LOG_TAIL = 4000
"""How much of what it printed is kept: the end, which is where the news is."""
STARTUP_MEMORY = 200 * 1024 * 1024
"""What the sandbox, Python and numpy use before the generator does anything."""


@dataclass(frozen=True)
class Limits:
    seconds: float = 40
    memory: int = 1500 * 1024 * 1024
    cells: int = 8_000_000
    tasks: int = 32
    """Processes and threads together."""


@dataclass(frozen=True)
class GenResult:
    pos: np.ndarray
    """int32[N,3], within REACH of the origin."""
    idx: np.ndarray
    """uint16[N], numbers into `values`."""
    values: list[str]
    """Value texts as the generator wrote them, turned where it placed them turned. Not looked up."""
    marks: dict[str, list[int]]
    """name -> x0 y0 z0 x1 y1 z1."""
    log: str
    seconds: float


class GeneratorError(Exception):
    """A generator that failed. `kind` is syntax, error, params, memory, timeout, output, crash or sandbox."""

    def __init__(self, kind: str, message: str, line: int | None = None, log: str = ""):
        self.kind, self.message, self.line, self.log = kind, message, line, log
        where = f" (line {line})" if line else ""
        printed = f"\nIt printed:\n{log}" if log else ""
        super().__init__(f"{message}{where}{printed}")


def run(code: str, params: dict[str, Any], limits: Limits = Limits()) -> GenResult:
    """Run `build(p, b)` of a generator and return its blocks. Raises GeneratorError."""
    started = time.monotonic()
    header, body, log = _ask(code, params, limits)
    try:
        pos, idx = _cells(header, body, limits)
        values, idx = _values(header.get("values"), header.get("lines"), idx, log)
        marks = _marks(header.get("marks"))
    except _Nonsense as e:
        raise GeneratorError("output", f"the generator's result is damaged: {e}", log=log) from None
    return GenResult(pos, idx, values, marks, log, time.monotonic() - started)


def describe(code: str) -> dict[str, dict[str, Any]]:
    """The parameters a generator declares: name -> kind, default, help, and low and high or options."""
    header, _, log = _ask(code, None, Limits(seconds=10))
    try:
        return _parameters(header.get("params"))
    except _Nonsense as e:
        raise GeneratorError("output", f"the generator's result is damaged: {e}", log=log) from None


def library_hash() -> str:
    """Changes whenever the library or the worker does, and with it what generators produce."""
    digest = hashlib.sha256()
    for path in [*sorted(LIBRARY.glob("*.py")), WORKER]:
        digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


# one run


def _ask(code: str, params: dict[str, Any] | None, limits: Limits) -> tuple[dict[str, Any], memoryview, str]:
    """Send a job into a new sandbox; returns the header, the bytes after it, and what was printed."""
    if len(code) > MAX_CODE:
        raise GeneratorError("syntax", f"the code is longer than {MAX_CODE // 1024} kB")
    try:
        job = json.dumps(
            {
                **{"code": code, "params": params, "memory": limits.memory, "most_cells": limits.cells},
                **{"seconds": limits.seconds, "ends": time.monotonic() + limits.seconds},
            },
            allow_nan=False,
        ).encode()
    except (TypeError, ValueError) as e:
        raise GeneratorError("params", f"the parameters are not plain JSON: {e}") from None

    unit = f"studio-gen-{os.getpid()}-{secrets.token_hex(6)}.scope"
    result_end, child_end = os.pipe()
    try:
        process = subprocess.Popen(
            [*_scope(unit, limits), *_bubble(), str(child_end)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            pass_fds=[child_end],
        )
    except OSError as e:
        os.close(result_end)
        raise GeneratorError("sandbox", f"the sandbox could not start: {e}") from None
    finally:
        os.close(child_end)

    talk = _Talk(process, result_end, job, limits)
    patience = 0.0
    try:
        talk.run()
        patience = 0.0 if talk.stopped else 1.0
    finally:
        _end(process, unit, patience)
        os.close(result_end)
    return _header(talk, process.returncode, limits)


def _scope(unit: str, limits: Limits) -> list[str]:
    properties = {
        "MemoryMax": limits.memory + STARTUP_MEMORY,
        "MemorySwapMax": 0,
        "TasksMax": limits.tasks,
        "CPUQuota": "150%",
        "RuntimeMaxSec": limits.seconds + 5,  # only matters if this process dies: _Talk is stricter
    }
    settings = [part for name, value in properties.items() for part in ("-p", f"{name}={value}")]
    return ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--unit={unit}", *settings, "--"]


@cache
def _bubble() -> list[str]:
    """The bwrap command up to the worker's own argument. Worked out once: the files don't move."""
    stdlib, packages = Path(sysconfig.get_path("stdlib")), Path(np.__file__).parent.parent
    python = os.path.realpath(sys.executable)
    binds = {"/studio/studio_gen": str(LIBRARY), "/studio/worker.py": str(WORKER), str(stdlib): str(stdlib)}
    for name in ("numpy", "numpy.libs"):
        if (packages / name).exists():
            binds[f"/studio/{name}"] = str(packages / name)
    binaries = [python, *stdlib.glob("lib-dynload/*.so"), *(packages / "numpy").rglob("*.so")]
    binds[python] = python
    for library in _shared_libraries(binaries, besides=packages):
        binds.setdefault(library, library)
    masks = [
        arg
        for name in ("site-packages", "dist-packages")
        if (stdlib / name).exists()
        for arg in ("--tmpfs", str(stdlib / name))
    ]
    return [
        *(
            shutil.which("bwrap") or "bwrap",
            "--unshare-all",
            "--unshare-user",
            "--disable-userns",
            "--clearenv",
        ),
        *("--die-with-parent", "--new-session", "--hostname", "sandbox", "--cap-drop", "ALL"),
        *(arg for target, source in binds.items() for arg in ("--ro-bind", source, target)),
        *masks,
        *("--size", str(16 * 1024 * 1024), "--tmpfs", "/tmp", "--chdir", "/tmp", "--remount-ro", "/"),
        *("--setenv", "PYTHONPATH", "/studio", "--setenv", "PYTHONHASHSEED", "0"),
        *("--setenv", "OPENBLAS_NUM_THREADS", "1", "--setenv", "PYTHONUTF8", "1"),
        *("--", python, "-s", "-S", "-B", "-P", "/studio/worker.py"),
    ]


def _shared_libraries(binaries: list[Any], besides: Path) -> list[str]:
    """Every system library these files load, by the names the loader looks for."""
    listing = subprocess.run(["ldd", *map(str, binaries)], capture_output=True, text=True, timeout=30).stdout
    names = [word for line in listing.splitlines() for word in line.split() if word.startswith("/")]
    return sorted({n for n in names if not n.endswith(":") and not n.startswith(str(besides))})


class _Talk:
    """Feeds the job in and takes the answer and the printing out, all at once, up to the caps and the deadline."""

    def __init__(self, process: subprocess.Popen, result_end: int, job: bytes, limits: Limits):
        self.process, self.result_end = process, result_end
        self.unsent = memoryview(job)
        self.result, self.printed, self.printed_bytes = bytearray(), bytearray(), 0
        self.deadline = time.monotonic() + limits.seconds
        self.most = len(MAGIC) + 4 + MAX_HEADER + limits.cells * 14
        self.stopped: str | None = None
        """Why it was cut off: timeout, output or log."""

    def run(self) -> None:
        job_end = self.process.stdin.fileno()
        open_ends = {self.process.stdout.fileno(), self.result_end}
        with selectors.DefaultSelector() as ready:
            for fd in (job_end, *open_ends):
                os.set_blocking(fd, False)
                ready.register(fd, selectors.EVENT_WRITE if fd == job_end else selectors.EVENT_READ)
            while open_ends and not self.stopped:
                left = self.deadline - time.monotonic()
                if left <= 0:
                    self.stopped = "timeout"
                    return
                for key, _ in ready.select(left):
                    if key.fd == job_end:
                        if self._send(key.fd):
                            continue
                        ready.unregister(key.fd)
                    elif not self._receive(key.fd):
                        ready.unregister(key.fd)
                        open_ends.discard(key.fd)

    def _send(self, fd: int) -> bool:
        """False once everything is sent, or nobody listens any more."""
        try:
            self.unsent = self.unsent[os.write(fd, self.unsent[:65536]) :]
        except BlockingIOError:
            return True
        except BrokenPipeError:
            self.unsent = self.unsent[:0]
        if not self.unsent:
            self.process.stdin.close()
        return bool(self.unsent)

    def _receive(self, fd: int) -> bool:
        """False at the end of the stream."""
        data = os.read(fd, 1 << 20)
        if fd == self.result_end:
            self.result += data
            if len(self.result) > self.most:
                self.stopped = "output"
        else:
            self.printed_bytes += len(data)
            self.printed = (self.printed + data)[-LOG_TAIL * 4 :]
            if self.printed_bytes > MAX_PRINTED:
                self.stopped = "log"
        return bool(data)

    @property
    def log(self) -> str:
        text = self.printed.decode(errors="replace")
        kept = "".join(c if c.isprintable() or c in "\n\t" else "�" for c in text)
        return kept[-LOG_TAIL:].strip()


def _end(process: subprocess.Popen, unit: str, patience: float) -> None:
    """Leave nothing behind. Killing bwrap ends its whole process space; killing the scope catches the rest."""
    for pipe in (process.stdin, process.stdout):
        pipe.close()
    try:
        process.wait(patience)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        kill = ["systemctl", "--user", "kill", "--signal=KILL", unit]
        subprocess.run(kill, capture_output=True, timeout=10, check=False)


# reading the answer: everything in it may be a lie


class _Nonsense(ValueError):
    pass


def _header(talk: _Talk, status: int, limits: Limits) -> tuple[dict[str, Any], memoryview, str]:
    log, data = talk.log, memoryview(talk.result)
    if talk.stopped == "timeout":
        raise GeneratorError("timeout", f"it was still running after {limits.seconds:g} seconds", log=log)
    if talk.stopped == "output":
        raise GeneratorError("output", "it sent back far more than a result can be", log=log)
    if talk.stopped == "log":
        raise GeneratorError("output", f"it printed more than {MAX_PRINTED // 2**20} MB", log=log)
    if data[:4] != MAGIC:
        raise GeneratorError("sandbox", "the sandbox could not start", log=log)
    if len(data) < 8:
        if status in (137, -9, 143, -15):  # the kernel killed the process, or systemd the scope
            most = limits.memory // 2**20
            raise GeneratorError(
                "memory", f"it was stopped, most likely for using more than {most} MB of memory", log=log
            )
        raise GeneratorError("crash", f"it ended without a result (status {status})", log=log)
    size = struct.unpack("<I", data[4:8])[0]
    try:
        if size > MAX_HEADER or len(data) < 8 + size:
            raise _Nonsense("its header is cut off")
        try:
            header = json.loads(bytes(data[8 : 8 + size]))
        except ValueError, RecursionError:
            raise _Nonsense("its header is not JSON") from None
        if not isinstance(header, dict):
            raise _Nonsense("its header is not an object")
        if "error" in header:
            _raise(header["error"], log)
    except _Nonsense as e:
        raise GeneratorError("output", f"the generator's result is damaged: {e}", log=log) from None
    return header, data[8 + size :], log


def _raise(error: Any, log: str) -> None:
    if not isinstance(error, dict) or not isinstance(error.get("message"), str):
        raise _Nonsense("its error report makes no sense")
    kind, line = error.get("kind"), error.get("line")
    raise GeneratorError(
        kind if kind in ("syntax", "error", "memory", "params", "timeout") else "error",
        error["message"][:2000],
        _line(line),
        log,
    )


def _line(number: Any) -> int | None:
    return number if type(number) is int and 0 < number <= MAX_CODE else None


def _cells(header: dict[str, Any], body: memoryview, limits: Limits) -> tuple[np.ndarray, np.ndarray]:
    n = header.get("cells")
    if type(n) is not int or not 0 <= n <= limits.cells:
        raise _Nonsense(f"it claims {str(n)[:40]} cells")
    if len(body) != n * 14:
        raise _Nonsense(f"it claims {n} cells but sent {len(body)} bytes")
    pos = np.frombuffer(body, "<i4", n * 3).reshape(n, 3)
    if n and (int(pos.min()) < -REACH or int(pos.max()) > REACH):
        raise _Nonsense(f"it has blocks further than {REACH} from the origin")
    return pos, np.frombuffer(body, "<u2", n, n * 12)


def _values(listed: Any, lines: Any, idx: np.ndarray, log: str) -> tuple[list[str], np.ndarray]:
    """The value texts with the turns the generator asked for applied, each text once, and `idx` to match.
    `lines` says where in the code each value was used first, for the error when Minecraft has no such block."""
    if not isinstance(listed, list) or len(listed) > MOST_VALUES:
        raise _Nonsense("its list of values makes no sense")
    if len(idx) and int(idx.max()) >= len(listed):
        raise _Nonsense("a cell has a value that is not in its list")
    if not isinstance(lines, list) or len(lines) != len(listed):
        lines = [None] * len(listed)
    numbers: dict[str, int] = {}
    new = np.zeros(max(len(listed), 1), np.uint16)
    for i, entry in enumerate(listed):
        if not isinstance(entry, list) or len(entry) != 3:
            raise _Nonsense("its list of values makes no sense")
        text, rotate, mirror = entry
        if not isinstance(text, str) or len(text) > MAX_VALUE or not text.isascii() or not text.isprintable():
            raise _Nonsense("one of its values is not a block")
        if type(rotate) is not int or rotate not in (0, 90, 180, 270) or mirror not in (None, "x"):
            raise _Nonsense("one of its values has an unknown turn")
        try:
            Registry.load().normal_value(text)
            new[i] = numbers.setdefault(turn(text, rotate, mirror), len(numbers))
        except StateError as e:
            raise GeneratorError("error", str(e), _line(lines[i]), log) from None
    return list(numbers), new[idx]


def _marks(marks: Any) -> dict[str, list[int]]:
    if not isinstance(marks, dict) or len(marks) > MAX_MARKS:
        raise _Nonsense("its marks make no sense")
    for name, spot in marks.items():
        if (
            not (0 < len(name) <= 64 and name.isprintable())
            or not isinstance(spot, list)
            or len(spot) != 6
            or any(type(v) is not int or abs(v) > REACH for v in spot)
        ):
            raise _Nonsense(f"its mark {name[:64]!r} is not a name with a box within {REACH} of the origin")
    return marks


def _parameters(params: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(params, dict) or len(params) > MAX_PARAMETERS:
        raise _Nonsense("its list of parameters makes no sense")
    for name, spec in params.items():
        plain = isinstance(spec, dict) and all(
            isinstance(v, str | int | float) or (isinstance(v, list) and all(isinstance(o, str) for o in v))
            for v in spec.values()
        )
        if (
            len(name) > 64
            or not plain
            or not {"kind", "default", "help"} <= spec.keys()
            or len(str(spec)) > 4000
        ):
            raise _Nonsense(f"parameter {name[:64]!r} makes no sense")
    return params
