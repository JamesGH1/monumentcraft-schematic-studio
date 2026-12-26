"""`Build`: puts values at positions. The last write to a cell wins."""

from __future__ import annotations

import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from types import FrameType
from typing import NamedTuple

import numpy as np

from .architecture import Architecture
from .cells import Cells
from .paint import AIR, Paint, check_value
from .solids import Solid

LIMIT = 30_000
"""Furthest a block may be from the origin along any axis."""
MOST_VALUES = 4096
"""Different values in one build. A real one has some dozens; thousands come from names made in a loop."""
GENERATOR = "<generator>"
"""The file name a generator's code is compiled under."""


class Frame(NamedTuple):
    """Where local coordinates land: x' = a*x + b*z + dx, y' = y + dy, z' = c*x + d*z + dz."""

    a: int = 1
    b: int = 0
    c: int = 0
    d: int = 1
    dx: int = 0
    dy: int = 0
    dz: int = 0

    def then(self, a: int, b: int, c: int, d: int, dx: float, dy: float, dz: float) -> Frame:
        """This frame with another one inside it."""
        if any(v != int(v) for v in (dx, dy, dz)):
            raise ValueError(
                "this move does not land on whole blocks: move by whole numbers, mirror about a whole or .5 "
                "position, and turn about two whole numbers or two .5"
            )
        return Frame(
            self.a * a + self.b * c,
            self.a * b + self.b * d,
            self.c * a + self.d * c,
            self.c * b + self.d * d,
            int(self.a * dx + self.b * dz + self.dx),
            int(dy + self.dy),
            int(self.c * dx + self.d * dz + self.dz),
        )

    def move(self, pos: np.ndarray) -> np.ndarray:
        x, y, z = pos.T
        return np.stack(
            [self.a * x + self.b * z + self.dx, y + self.dy, self.c * x + self.d * z + self.dz], axis=1
        )

    @property
    def turn(self) -> tuple[int, str | None]:
        """(degrees clockwise, mirror): what block values need. Mirroring east-west comes first."""
        flip = self.a * self.d - self.b * self.c  # -1 when mirrored
        return {(1, 0): 0, (0, 1): 90, (-1, 0): 180, (0, -1): 270}[self.a * flip, self.c * flip], (
            "x" if flip < 0 else None
        )


_QUARTERS = ((1, 0, 0, 1), (0, -1, 1, 0), (-1, 0, 0, -1), (0, 1, -1, 0))


class Build(Architecture):
    """The design being made. Coordinates are x east, y up, z south, whole blocks.

    Shapes say where, values say what: `b.fill(disc(8).up(0, 12).shell(), "@WALL")`.
    """

    def __init__(self, most_cells: int = 8_000_000):
        self._most = most_cells
        self._frame = Frame()
        self._values: dict[tuple[str, int, str | None], int] = {}
        self.first_use: list[int | None] = []
        """For each value: the line of the generator that used it first."""
        self._writes: list[tuple[np.ndarray, np.ndarray]] = []  # (place, value number); see _place
        self._pending = 0
        self.marks: dict[str, list[int]] = {}

    # writing

    def fill(self, where: Solid, value: str | Paint) -> None:
        """Every cell of a solid becomes `value`."""
        if not isinstance(where, Solid):
            hint = (
                "make a flat shape solid with .up(y0, y1) or .deep(z0, z1)"
                if isinstance(where, Cells)
                else ""
            )
            raise TypeError(f"fill takes a solid, not {type(where).__name__}; {hint}")
        self.put(where.points(), value)

    def box(self, a: Sequence[int], b: Sequence[int], value: str | Paint) -> None:
        """Everything between two corners, both included."""
        lo, hi = np.minimum(a, b), np.maximum(a, b)
        if (lo != np.floor(lo)).any() or (hi != np.floor(hi)).any():
            raise ValueError(f"box corners are whole numbers, not {tuple(a)} and {tuple(b)}")
        size = [int(v) for v in hi - lo + 1]
        if size[0] * size[1] * size[2] > self._most:
            raise ValueError(f"a box of {size[0]} x {size[1]} x {size[2]} is more than {self._most:,} cells")
        self.put(np.indices(size, np.int32).reshape(3, -1).T + lo.astype(np.int32), value)

    def set(self, at: Sequence[int], value: str) -> None:
        """One block."""
        self.put([at], value)

    def carve(self, where: Solid) -> None:
        """Make a solid empty: air, which also clears whatever lies below this part in the design."""
        self.fill(where, AIR)

    def put(self, positions: Sequence[Sequence[int]] | np.ndarray, value: str | Paint) -> None:
        """Any list or array of [x, y, z] positions."""
        pos = np.asarray(positions)
        if pos.size == 0:
            return
        if pos.ndim != 2 or pos.shape[1] != 3 or (pos != np.floor(pos)).any():
            raise ValueError(f"positions are whole numbers in rows of x, y, z, not {str(positions)[:80]}")
        if np.abs(pos).max() > 2 * LIMIT:
            raise ValueError(f"nothing can be further than {LIMIT} blocks from the origin")
        pos = pos.astype(np.int32)
        if isinstance(value, Paint):
            picked = np.broadcast_to(np.asarray(value.pick(*pos.T)), len(pos)).astype(np.int64)
            if picked.min() < 0 or picked.max() >= len(value.values):
                raise ValueError(f"a pattern of {len(value.values)} values picked number {picked.max()}")
            ids = np.array([self._id(v) for v in value.values], np.uint16)[picked]
        else:
            ids = np.full(len(pos), self._id(value), np.uint16)
        moved = self._frame.move(pos)
        if np.abs(moved).max() > LIMIT:
            raise ValueError(f"nothing can be further than {LIMIT} blocks from the origin")
        self._writes.append((_place(moved), ids))
        self._pending += len(pos)
        if self._pending > 2 * self._most:
            self._settle()

    def _id(self, value: str) -> int:
        check_value(value)
        turned = (value, *(self._frame.turn if "[" in value else (0, None)))
        number = self._values.get(turned)
        if number is None:
            number = len(self._values)
            if number == MOST_VALUES:
                raise ValueError(
                    f"{value!r} is one value too many: a build has at most {MOST_VALUES:,} different ones, "
                    "and turned copies count apart. Are names being made up in a loop?"
                )
            self._values[turned] = number
            self.first_use.append(line_in_generator(sys._getframe()))
        return number

    def mark(self, name: str, a: Sequence[int], b: Sequence[int] | None = None) -> None:
        """Name a point or a box, so it can be found and measured later. A name used again gets _2, _3, …"""
        corners = self._frame.move(np.array([a, a if b is None else b]).astype(np.int64))
        free, n = name, 1
        while free in self.marks:
            n += 1
            free = f"{name}_{n}"
        self.marks[free] = [*map(int, corners.min(0)), *map(int, corners.max(0))]

    # placing: inside these, coordinates are local and everything lands moved

    @contextmanager
    def _inside(self, a: int, b: int, c: int, d: int, dx: float, dy: float, dz: float) -> Iterator[None]:
        before = self._frame
        self._frame = before.then(a, b, c, d, dx, dy, dz)
        try:
            yield
        finally:
            self._frame = before

    def at(self, x: int = 0, y: int = 0, z: int = 0):
        """`with b.at(10, 0, 5):` moves the origin there."""
        return self._inside(1, 0, 0, 1, x, y, z)

    def turned(self, quarters: int, about: tuple[float, float] = (0, 0)):
        """`with b.turned(1):` turns clockwise seen from above, by quarter turns; blocks turn along."""
        a, b, c, d = _QUARTERS[quarters % 4]
        x, z = about
        return self._inside(a, b, c, d, x - a * x - b * z, 0, z - c * x - d * z)

    def mirrored(self, axis: str = "x", about: float = 0):
        """`with b.mirrored("x"):` flips east and west ("z": north and south) about a block or, at .5, a joint."""
        if axis not in ("x", "z"):
            raise ValueError(f'mirror along "x" or "z", not {axis!r}')
        if axis == "x":
            return self._inside(-1, 0, 0, 1, 2 * about, 0, 0)
        return self._inside(1, 0, 0, -1, 0, 0, 2 * about)

    def repeat(self, count: int, step: Sequence[int]) -> Iterator[int]:
        """`for i in b.repeat(4, (6, 0, 0)):` runs the body once per copy, each moved on by `step`."""
        for i in range(count):
            with self.at(*(i * v for v in step)):
                yield i

    def around(self, copies: int = 4, about: tuple[float, float] = (0, 0)) -> Iterator[int]:
        """`for i in b.around():` runs the body four times (or twice), turned evenly around a centre."""
        if copies not in (2, 4):
            raise ValueError(f"blocks turn by quarters, so 2 or 4 copies, not {copies}")
        for i in range(copies):
            with self.turned(i * 4 // copies, about):
                yield i

    def both(self, axis: str = "x", about: float = 0) -> Iterator[int]:
        """`for i in b.both("x"):` runs the body as it is (0) and mirrored (1)."""
        yield 0
        with self.mirrored(axis, about):
            yield 1

    def sides(self, x0: int, z0: int, x1: int, z1: int) -> Iterator[Side]:
        """`for side in b.sides(x0, z0, x1, z1):` works on the four walls of a rectangle, one after another.

        Inside, you stand in front of the wall: x runs 0 .. side.width-1 from left to right, z = 0 is the wall
        itself, z = 1 is one block out towards you and z = -1 one block in. Draw it as if it faced south.
        """
        wide, deep = x1 - x0 + 1, z1 - z0 + 1
        for i, (name, width, x, z) in enumerate(
            (("south", wide, x0, z1), ("west", deep, x0, z0), ("north", wide, x1, z0), ("east", deep, x1, z1))
        ):
            with self.at(x, 0, z), self.turned(i):
                yield Side(name, width)

    # the result

    def _settle(self) -> tuple[np.ndarray, np.ndarray]:
        """Keep only the last write to each cell, in order of position."""
        if not self._writes:
            return np.zeros(0, np.int64), np.zeros(0, np.uint16)
        places = np.concatenate([p for p, _ in self._writes])
        ids = np.concatenate([i for _, i in self._writes])
        self._writes = []
        order = np.argsort(places, kind="stable")
        places, ids = places[order], ids[order]
        last = np.append(places[1:] != places[:-1], True)
        places, ids = places[last], ids[last]
        if len(places) > self._most:
            raise ValueError(f"this build has more than {self._most:,} blocks")
        self._writes = [(places, ids)]
        self._pending = len(places)
        return places, ids

    def finish(self) -> tuple[np.ndarray, np.ndarray, list[tuple[str, int, str | None]]]:
        """Positions int32[N,3], value numbers uint16[N], and the values, each with the turn it still needs."""
        places, ids = self._settle()
        x, y, z = (places >> shift & 0xFFFF for shift in (0, 32, 16))
        pos = np.stack([x, y, z], axis=1, dtype=np.int32, casting="unsafe") - np.int32(LIMIT)
        return pos, ids, list(self._values)


def _place(pos: np.ndarray) -> np.ndarray:
    """Each position as one number, ordered by y, then z, then x."""
    x, y, z = (pos + LIMIT).astype(np.int64).T
    return y << 32 | z << 16 | x


def line_in_generator(frame: FrameType | None) -> int | None:
    """The line of the generator that led to this frame."""
    while frame is not None and frame.f_code.co_filename != GENERATOR:
        frame = frame.f_back
    return frame.f_lineno if frame else None


class Side(NamedTuple):
    """One wall of a rectangle, from `b.sides`."""

    name: str
    width: int
