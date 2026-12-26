"""Runs one generator inside the sandbox. sandbox.py starts it; nothing here is trusted by it.

A job comes in as JSON on stdin. The answer goes out on its own file descriptor as one frame: MAGIC, the
length of a JSON header, the header, then int32[N,3] positions and uint16[N] value numbers.
"""

import contextlib
import json
import os
import random
import resource
import signal
import struct
import sys
import time
import traceback

MAGIC = b"SSG1"
LAST_WORDS = 0.4
"""Seconds before the end of its time at which a generator that still runs is stopped from inside."""


class BadParams(ValueError):
    pass


def main() -> None:
    out = open(int(sys.argv[1]), "wb", closefd=False)  # noqa: SIM115
    out.write(MAGIC)
    out.flush()
    job = json.loads(sys.stdin.buffer.read())
    resource.setrlimit(resource.RLIMIT_AS, (job["memory"], job["memory"]))

    def out_of_time(_signal: int, frame) -> None:
        """Only the generator knows where it is stuck, and once it is killed from outside nobody does."""
        from studio_gen.build import line_in_generator

        message = f"it was still running after {job['seconds']:g} seconds"
        reply(out, {"error": {"kind": "timeout", "message": message, "line": line_in_generator(frame)}}, [])

    signal.signal(signal.SIGALRM, out_of_time)
    signal.setitimer(signal.ITIMER_REAL, max(job["ends"] - time.monotonic() - LAST_WORDS, 0.01))
    try:
        header, body = answer(job)
    except BaseException as error:
        header, body = {"error": explain(error)}, []
    signal.setitimer(signal.ITIMER_REAL, 0)
    reply(out, header, body)


def reply(out, header: dict, body: list) -> None:
    """Send the frame and end at once, without waiting for threads the generator left running."""
    with contextlib.suppress(RuntimeError, OSError, ValueError):  # it was just printing, or closed its output
        sys.stdout.flush()
    text = json.dumps(header).encode()
    out.write(struct.pack("<I", len(text)) + text)
    for array in body:
        out.write(array)
    out.flush()
    os._exit(0)


def answer(job: dict) -> tuple[dict, list]:
    import numpy as np
    import studio_gen
    from studio_gen.build import GENERATOR
    from studio_gen.params import Param, resolve

    # the same code and parameters always give the same build, also when it forgets to seed
    random.seed(0)
    np.random.seed(0)
    fresh = np.random.default_rng
    np.random.default_rng = lambda seed=0: fresh(seed)

    module = {"__name__": "generator", "__file__": GENERATOR}
    exec(compile(job["code"], GENERATOR, "exec"), module)
    declared = module.get("PARAMS", {})
    if not isinstance(declared, dict) or not all(isinstance(p, Param) for p in declared.values()):
        raise ValueError(
            'PARAMS is a dict of name -> param(…), choice(…) or flag(…), like {"r": param(8, 2, 40, "…")}'
        )
    if job["params"] is None:
        return {"params": {name: p.describe() for name, p in declared.items()}}, []
    if not callable(module.get("build")):
        raise ValueError("a generator has a function build(p, b) that puts blocks into b")

    try:
        params = resolve(declared, job["params"])
    except ValueError as error:
        raise BadParams(str(error)) from None
    b = studio_gen.Build(job["most_cells"])
    module["build"](params, b)
    pos, ids, values = b.finish()
    return {"cells": len(pos), "values": values, "lines": b.first_use, "marks": b.marks}, [
        np.ascontiguousarray(pos, "<i4").data,
        np.ascontiguousarray(ids, "<u2").data,
    ]


def explain(error: BaseException) -> dict:
    """What went wrong, in words, and the line of the generator it happened on."""
    from studio_gen.build import GENERATOR

    kind = (
        "memory" if isinstance(error, MemoryError) else "params" if isinstance(error, BadParams) else "error"
    )
    try:
        message = str(error)
    except Exception:
        message = "an error that cannot be shown"
    if isinstance(error, SyntaxError) and error.filename in (GENERATOR, None):
        return {"kind": "syntax", "message": error.msg, "line": error.lineno}
    lines = [
        line
        for frame, line in traceback.walk_tb(error.__traceback__)
        if frame.f_code.co_filename == GENERATOR
    ]
    if isinstance(error, SystemExit):
        message = "the generator called exit(); let build() return instead"
    elif isinstance(error, MemoryError):
        message = "it needs more memory than a generator may use"
    elif isinstance(error, ModuleNotFoundError):
        message += "; only numpy, the standard library and studio_gen are there"
    elif isinstance(error, RecursionError):
        message = "a function calls itself without end"
    elif not isinstance(error, ValueError) or not message:
        message = f"{type(error).__name__}: {message}"
    return {"kind": kind, "message": message, "line": lines[-1] if lines else None}


if __name__ == "__main__":
    main()
