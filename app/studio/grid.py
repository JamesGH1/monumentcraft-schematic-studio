"""Blocks as numbers: a table of values, and a sparse map of 16x16x16 sections holding their ids.

Id 0 always means "empty". A stored section is read-only and may be shared by several maps, so copying
a map is cheap and a snapshot never changes under its reader.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from typing import Any

import numpy as np

SIZE = 16
CELLS = SIZE**3
MAX_IDS = 65535

Key = tuple[int, int, int]
Box = tuple[int, int, int, int, int, int]


class Table:
    """An append-only list of strings. An id never changes its meaning."""

    __slots__ = ("_columns", "_ids", "names")

    def __init__(self, zero: str = "minecraft:air", names: Iterable[str] = ()):
        self.names: list[str] = [zero]
        self._columns: dict[Callable[[str], Any], np.ndarray] = {}
        self._ids: dict[str, int] = {zero: 0}
        for name in names:
            self.id(name)

    def id(self, name: str) -> int:
        found = self._ids.get(name)
        if found is None:
            found = len(self.names)
            if found > MAX_IDS:
                raise OverflowError(
                    f"this design has seen {MAX_IDS:,} different values, the most it can; open it again to start afresh"
                )
            self.names.append(name)
            self._ids[name] = found
        return found

    def ids(self, names: Iterable[str]) -> np.ndarray:
        return np.fromiter((self.id(n) for n in names), np.uint16)

    def find(self, name: str) -> int | None:
        return self._ids.get(name)

    def column(self, about: Callable[[str], Any], first: Any, dtype: np.dtype) -> np.ndarray:
        """`about(name)` for every name as an array by id, with `first` for id 0. Each is worked out once."""
        known = self._columns.get(about)
        if known is None:
            known = np.array([first], dtype)
        if len(known) < len(self.names):
            fresh = np.array([about(name) for name in self.names[len(known) :]], dtype)
            known = self._columns[about] = np.concatenate([known, fresh])
        return known

    def __getitem__(self, i: int) -> str:
        return self.names[i]

    def __len__(self) -> int:
        return len(self.names)


def section_index(pos: np.ndarray) -> np.ndarray:
    """Index of each world position inside its own section."""
    local = pos & (SIZE - 1)
    return local[:, 1] * 256 + local[:, 2] * 16 + local[:, 0]


def positions(key: Key, index: np.ndarray) -> np.ndarray:
    """World positions int32[N,3] of cell numbers inside a section."""
    index = index.astype(np.int32)
    pos = np.empty((len(index), 3), np.int32)
    pos[:, 0] = key[0] * 16 + (index & 15)
    pos[:, 1] = key[1] * 16 + (index >> 8)
    pos[:, 2] = key[2] * 16 + ((index >> 4) & 15)
    return pos


def by_section(pos: np.ndarray) -> Iterator[tuple[Key, np.ndarray]]:
    """Group world positions by section: yields (key, row numbers), rows in their original order."""
    if len(pos) == 0:
        return
    keys = pos >> 4
    low = keys.min(axis=0)
    span = (keys.max(axis=0) - low + 1).astype(np.int64)
    if int(span[0]) * int(span[1]) * int(span[2]) > 2**62:
        raise ValueError("positions too far apart")
    k = (keys - low).astype(np.int64)
    packed = (k[:, 1] * span[2] + k[:, 2]) * span[0] + k[:, 0]
    order = np.argsort(packed, kind="stable")
    packed = packed[order]
    starts = np.flatnonzero(np.r_[True, packed[1:] != packed[:-1]])
    for a, b in zip(starts, np.r_[starts[1:], len(order)], strict=True):
        rows = order[a:b]
        key = keys[rows[0]]
        yield (int(key[0]), int(key[1]), int(key[2])), rows


def _frozen(section: np.ndarray) -> np.ndarray:
    section.flags.writeable = False
    return section


class SectionMap:
    """Sparse blocks. `sections[(sx, sy, sz)]` is a read-only uint16[4096], index y*256 + z*16 + x."""

    __slots__ = ("sections",)

    def __init__(self, sections: dict[Key, np.ndarray] | None = None):
        self.sections: dict[Key, np.ndarray] = sections if sections is not None else {}

    def copy(self) -> SectionMap:
        return SectionMap(dict(self.sections))

    def __len__(self) -> int:
        return len(self.sections)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SectionMap):
            return NotImplemented
        return self.sections.keys() == other.sections.keys() and all(
            a is other.sections[k] or np.array_equal(a, other.sections[k]) for k, a in self.sections.items()
        )

    __hash__ = None  # type: ignore[assignment]

    # reading

    def get(self, x: int, y: int, z: int) -> int:
        section = self.sections.get((x >> 4, y >> 4, z >> 4))
        return 0 if section is None else int(section[(y & 15) * 256 + (z & 15) * 16 + (x & 15)])

    def get_many(self, pos: np.ndarray) -> np.ndarray:
        """Ids at int[N,3] world positions."""
        out = np.zeros(len(pos), np.uint16)
        for key, rows in by_section(pos):
            section = self.sections.get(key)
            if section is not None:
                out[rows] = section[section_index(pos[rows])]
        return out

    def count(self) -> int:
        return sum(int(np.count_nonzero(s)) for s in self.sections.values())

    def counts(self) -> dict[int, int]:
        """How many cells hold each id (0 left out)."""
        if not self.sections:
            return {}
        total = np.zeros(MAX_IDS + 1, np.int64)
        for section in self.sections.values():
            found = np.bincount(section)
            total[: len(found)] += found
        total[0] = 0
        return {int(i): int(total[i]) for i in np.flatnonzero(total)}

    def cells(self) -> tuple[np.ndarray, np.ndarray]:
        """Every non-empty cell: int32[N,3] positions and their ids, section by section."""
        if not self.sections:
            return np.zeros((0, 3), np.int32), np.zeros(0, np.uint16)
        keys = np.array(list(self.sections), np.int32) * SIZE
        block = np.stack(list(self.sections.values()))
        which, index = np.nonzero(block)
        pos = np.empty((len(which), 3), np.int32)
        pos[:, 0] = keys[which, 0] + (index & 15)
        pos[:, 1] = keys[which, 1] + (index >> 8)
        pos[:, 2] = keys[which, 2] + ((index >> 4) & 15)
        return pos, block[which, index]

    def box(self) -> Box | None:
        """Smallest inclusive box holding every non-empty cell."""
        used = {k: s for k, s in self.sections.items() if s.any()}
        if not used:
            return None
        keys = np.array(list(used))
        lo, hi = keys.min(axis=0), keys.max(axis=0)
        low, high = [], []
        for axis, pick in ((0, (0, 1)), (1, (1, 2)), (2, (0, 2))):  # x, y, z of the [y, z, x] cube
            first = [used[k].reshape(16, 16, 16).any(axis=pick) for k in used if k[axis] == lo[axis]]
            last = [used[k].reshape(16, 16, 16).any(axis=pick) for k in used if k[axis] == hi[axis]]
            low.append(int(lo[axis]) * 16 + int(np.flatnonzero(np.logical_or.reduce(first))[0]))
            high.append(int(hi[axis]) * 16 + int(np.flatnonzero(np.logical_or.reduce(last))[-1]))
        return (low[0], low[1], low[2], high[0], high[1], high[2])

    def dense(self, lo: tuple[int, int, int], hi: tuple[int, int, int]) -> np.ndarray:
        """Ids of an inclusive box as uint16[Y, Z, X]."""
        shape = (hi[1] - lo[1] + 1, hi[2] - lo[2] + 1, hi[0] - lo[0] + 1)
        out = np.zeros(shape, np.uint16)
        for sy in range(lo[1] >> 4, (hi[1] >> 4) + 1):
            for sz in range(lo[2] >> 4, (hi[2] >> 4) + 1):
                for sx in range(lo[0] >> 4, (hi[0] >> 4) + 1):
                    section = self.sections.get((sx, sy, sz))
                    if section is None:
                        continue
                    (ya, yb), (za, zb), (xa, xb) = (
                        (max(lo[a], s * 16), min(hi[a], s * 16 + 15)) for a, s in ((1, sy), (2, sz), (0, sx))
                    )
                    out[
                        ya - lo[1] : yb - lo[1] + 1, za - lo[2] : zb - lo[2] + 1, xa - lo[0] : xb - lo[0] + 1
                    ] = section.reshape(16, 16, 16)[
                        ya - sy * 16 : yb - sy * 16 + 1,
                        za - sz * 16 : zb - sz * 16 + 1,
                        xa - sx * 16 : xb - sx * 16 + 1,
                    ]
        return out

    # writing

    def put(self, key: Key, section: np.ndarray) -> None:
        """Store a whole section; an empty one is dropped."""
        if section.any():
            self.sections[key] = _frozen(section)
        else:
            self.sections.pop(key, None)

    def set_many(self, pos: np.ndarray, ids: np.ndarray | int) -> set[Key]:
        """Write ids at world positions (a repeated position keeps its last value). Returns touched sections."""
        touched = set()
        single = np.isscalar(ids) or np.ndim(ids) == 0
        for key, rows in by_section(pos):
            old = self.sections.get(key)
            section = np.zeros(CELLS, np.uint16) if old is None else old.copy()
            section[section_index(pos[rows])] = ids if single else ids[rows]  # type: ignore[index]
            self.put(key, section)
            touched.add(key)
        return touched

    @classmethod
    def from_dense(cls, array: np.ndarray, lo: tuple[int, int, int]) -> SectionMap:
        """Build from ids [Y, Z, X] whose first cell is at world position `lo` (x, y, z)."""
        out = cls()
        if array.size == 0:
            return out
        starts = (lo[1], lo[2], lo[0])
        first = [s >> 4 for s in starts]
        pad = [(s & 15, -(s + n) & 15) for s, n in zip(starts, array.shape, strict=True)]
        full = (
            np.pad(np.asarray(array, np.uint16), pad)
            if any(a or b for a, b in pad)
            else np.asarray(array, np.uint16)
        )
        ny, nz, nx = (n // 16 for n in full.shape)
        blocks = full.reshape(ny, 16, nz, 16, nx, 16).transpose(0, 2, 4, 1, 3, 5).reshape(-1, CELLS)
        for i in np.flatnonzero(blocks.any(axis=1)):
            y, rest = divmod(int(i), nz * nx)
            z, x = divmod(rest, nx)
            out.sections[(first[2] + x, first[0] + y, first[1] + z)] = _frozen(blocks[i].copy())
        return out
