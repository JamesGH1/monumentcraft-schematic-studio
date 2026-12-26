"""Values and mixtures of values: what a shape is filled with."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

AIR = "minecraft:air"

_VALUE = re.compile(r"(?:~?[a-z0-9_.:/-]+|@[A-Z][A-Z0-9_]*(?::[a-z_]+)?)(?:\[[a-z0-9_=,]+\])?")
_FACES = re.compile(r"(?:stairs|door|trapdoor|fence_gate|button)(?:\[|$)")


def check_value(value: Any) -> str:
    if not isinstance(value, str) or not _VALUE.fullmatch(value):
        raise ValueError(
            f"{value!r} is not a block value: write a role like '@WALL' or '@ROOF:stairs[facing=south]', "
            "an exact block like 'minecraft:stone', or '~minecraft:oak_fence' to let it join its neighbours"
        )
    if _FACES.search(value) and "facing=" not in value:
        raise ValueError(f"{value!r} has to say where it faces, for example [facing=south]")
    return value


@dataclass(frozen=True)
class Paint:
    """Several values, and a rule that says which one a cell gets. Usable wherever a value is."""

    values: tuple[str, ...]
    pick: Callable[[np.ndarray, np.ndarray, np.ndarray], Any]
    """Whole arrays x, y, z -> the number of the value for each cell."""


def pattern(values: Sequence[str], pick: Callable[[np.ndarray, np.ndarray, np.ndarray], Any]) -> Paint:
    """Your own rule: `pick(x, y, z)` gets whole arrays and returns the number of the value for each cell."""
    return Paint(tuple(check_value(v) for v in values), pick)


def chance(x: np.ndarray, y: np.ndarray, z: np.ndarray, seed: int) -> np.ndarray:
    """A fixed random number from 0 to 1 for every position: the same place and seed always give the same one."""
    h = np.full(np.broadcast_shapes(x.shape, y.shape, z.shape), seed % 2**64, np.uint64)
    for v in (x, y, z):
        h = (h ^ np.asarray(v, np.int64).astype(np.uint64)) * np.uint64(0x9E3779B97F4A7C15)
        h ^= h >> np.uint64(29)
    return (h * np.uint64(0xBF58476D1CE4E5B9) >> np.uint64(40)).astype(float) / 2**24


def mix(shares: Mapping[str, float], seed: int = 1) -> Paint:
    """Values scattered at random in these proportions: `mix({"@WALL": 5, "@WALL_WORN": 1})`."""
    limits = np.cumsum(list(shares.values()), dtype=float)
    limits /= limits[-1]
    return pattern(list(shares), lambda x, y, z: np.searchsorted(limits, chance(x, y, z, seed), side="right"))


def blend(values: Sequence[str], y0: float, y1: float, seed: int = 1) -> Paint:
    """The first value at height y0 passing into the last at y1, with ragged borders: moss at the foot of a wall."""
    n = len(values)

    def pick(x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
        at = (y - y0) / max(y1 - y0, 1) * (n - 1) + chance(x, y, z, seed)
        return np.clip(np.floor(at), 0, n - 1)

    return pattern(values, pick)


def checker(a: str, b: str, size: int = 1) -> Paint:
    """Squares of two values over a floor. One of an odd size lies centred on 0 0, so the floor is symmetric."""
    half = size // 2
    return pattern([a, b], lambda x, y, z: ((x + half) // size + (z + half) // size) % 2)
