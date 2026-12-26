"""What the engine tests share: a design folder in a temporary place, and a stand-in for the sandbox."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from studio.sandbox import GeneratorError, GenResult
from studio.session import Session
from studio.store import create

STONE, DIRT, GLASS, AIR = (f"minecraft:{n}" for n in ("stone", "dirt", "glass", "air"))
PALETTE = {"FLOOR": {"block": "minecraft:quartz_block", "stairs": "minecraft:quartz_stairs"}}


def box(width: int = 4, height: int = 1, depth: int = 4, value: str = "@FLOOR") -> GenResult:
    y, z, x = np.indices((height, depth, width), np.int32)
    return result(np.stack([x.ravel(), y.ravel(), z.ravel()], axis=1), [value])


def result(pos: np.ndarray, values: list[str], idx: np.ndarray | None = None) -> GenResult:
    idx = np.zeros(len(pos), np.uint16) if idx is None else idx
    return GenResult(
        pos.astype(np.int32), idx.astype(np.uint16), values, {"corner": [0, 0, 0, 1, 0, 1]}, "", 0.0
    )


def broken(**_params) -> GenResult:
    raise GeneratorError("error", "name 'wdth' is not defined", 3)


GENERATORS: dict[str, Callable[..., GenResult]] = {"box": box, "broken": broken}


def run(code: str, params: dict[str, Any]) -> GenResult:
    return GENERATORS[code](**params)


def new_design(tmp_path: Path, slug: str = "base") -> Session:
    """An open design with a palette and the `box` generator, committed."""
    session = Session.open(create(slug, "Void base", tmp_path), run)
    session.submit(
        "james",
        "set up",
        [
            {"op": "palette_put", "name": "main", "roles": PALETTE},
            {"op": "generator_put", "name": "box", "code": "box"},
        ],
    )
    session.save_point("set up")
    return session


def reopened(session: Session) -> Session:
    """The same design, opened again from its files."""
    session.store.flush()
    return Session.open(session.store.path, run)


def files(session: Session) -> dict[str, bytes]:
    """The design's text files as they are on disk."""
    session.store.flush()
    folder = session.store.path
    return {
        str(path.relative_to(folder)): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file() and path.suffix in (".json", ".py", ".txt") and path.parts[-2][0] != "."
    }


def put(name: str, **fields: Any) -> dict[str, Any]:
    return {"op": "part_put", "id": name, "generator": "box", **fields}


def cells(*spots: tuple[int, int, int, str]) -> dict[str, Any]:
    return {"op": "set", "cells": [list(s) for s in spots]}


def at(session: Session, x: int, y: int, z: int) -> str:
    return session.states[session.blocks.get(x, y, z)].removeprefix("minecraft:")
