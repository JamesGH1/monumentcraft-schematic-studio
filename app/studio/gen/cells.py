"""Sets of grid cells with `| & - ^`, in 2D (Shape) or 3D (Solid): the part both have in common."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any, Self

import numpy as np

EPS = 1e-6
MOST_CELLS = 100_000_000


class Cells:
    """A set of whole cells: a block of booleans whose first cell sits at `lo`.

    A cell is the unit square or cube around its coordinate, so a shape from -5 to 5 is 11 wide.
    """

    __slots__ = ("lo", "mask")
    AXES = ""

    def __init__(self, lo: Sequence[int], mask: np.ndarray):
        for axis in range(mask.ndim):
            used = np.flatnonzero(mask.any(axis=tuple(a for a in range(mask.ndim) if a != axis)))
            if len(used) == 0:
                self.lo, self.mask = (0,) * mask.ndim, np.zeros((0,) * mask.ndim, bool)
                return
            lo = (*lo[:axis], int(lo[axis]) + int(used[0]), *lo[axis + 1 :])
            mask = mask[(slice(None),) * axis + (slice(used[0], used[-1] + 1),)]
        self.lo: tuple[int, ...] = tuple(int(v) for v in lo)
        self.mask = mask

    @classmethod
    def where(cls, lo: Sequence[float], hi: Sequence[float], test: Callable[..., Any]) -> Self:
        """The cells between two inclusive corners whose centre passes `test(x, …)`, called with whole arrays."""
        low = [math.ceil(v - EPS) for v in lo]
        size = [max(math.floor(v + EPS) - a + 1, 0) for a, v in zip(low, hi, strict=True)]
        if math.prod(size) > MOST_CELLS:
            raise ValueError(f"a shape of {' x '.join(map(str, size))} cells is too big; check its numbers")
        axes = np.meshgrid(
            *(np.arange(a, a + n, dtype=float) for a, n in zip(low, size, strict=True)),
            indexing="ij",
            sparse=True,
        )
        return cls(low, np.array(np.broadcast_to(test(*axes), size), bool))

    # reading

    @property
    def hi(self) -> tuple[int, ...]:
        return tuple(a + n - 1 for a, n in zip(self.lo, self.mask.shape, strict=True))

    @property
    def bounds(self) -> tuple[int, ...]:
        """Lowest corner, then highest corner, inclusive."""
        if not self:
            raise ValueError("this shape is empty, so it has no bounds")
        return (*self.lo, *self.hi)

    def __len__(self) -> int:
        return int(np.count_nonzero(self.mask))

    def __bool__(self) -> bool:
        return self.mask.size > 0

    def __contains__(self, point: Sequence[int]) -> bool:
        index = tuple(p - a for p, a in zip(point, self.lo, strict=True))
        return all(0 <= i < n for i, n in zip(index, self.mask.shape, strict=True)) and bool(self.mask[index])

    def __eq__(self, other: object) -> bool:
        return type(other) is type(self) and self.lo == other.lo and np.array_equal(self.mask, other.mask)

    __hash__ = None  # type: ignore[assignment]

    def __repr__(self) -> str:
        if not self:
            return f"<{type(self).__name__}: empty>"
        span = ", ".join(f"{n} {a}..{b}" for n, a, b in zip(self.AXES, self.lo, self.hi, strict=True))
        return f"<{type(self).__name__}: {len(self)} cells, {span}>"

    def points(self) -> np.ndarray:
        """Every cell as int32[N, 2 or 3]."""
        return np.argwhere(self.mask).astype(np.int32) + np.array(self.lo, np.int32)

    def window(self, lo: Sequence[int], shape: Sequence[int]) -> np.ndarray:
        """The booleans of any other region, False where this set has nothing."""
        out = np.zeros(shape, bool)
        ours, theirs = [], []
        for a, n, b, m in zip(self.lo, self.mask.shape, lo, shape, strict=True):
            first, last = max(a, b), min(a + n, b + m)
            if first >= last:
                return out
            ours.append(slice(first - a, last - a))
            theirs.append(slice(first - b, last - b))
        out[tuple(theirs)] = self.mask[tuple(ours)]
        return out

    # combining

    def _merge(self, other: Self, how: Callable[[np.ndarray, np.ndarray], np.ndarray]) -> Self:
        if type(other) is not type(self):
            raise TypeError(
                f"a {type(self).__name__} combines with another {type(self).__name__}, not {type(other).__name__}; "
                "a 2D shape becomes solid with .up(y0, y1) or .deep(z0, z1)"
            )
        if not self or not other:
            lo, hi = (self.lo, self.hi) if self else (other.lo, other.hi)
        else:
            lo = [min(a, b) for a, b in zip(self.lo, other.lo, strict=True)]
            hi = [max(a, b) for a, b in zip(self.hi, other.hi, strict=True)]
        shape = [b - a + 1 for a, b in zip(lo, hi, strict=True)]
        if math.prod(shape) > MOST_CELLS:
            raise ValueError(
                f"these two shapes are too far apart to join ({' x '.join(map(str, shape))} cells)"
            )
        return type(self)(lo, how(self.window(lo, shape), other.window(lo, shape)))

    def __or__(self, other: Self) -> Self:
        return self._merge(other, np.logical_or)

    def __xor__(self, other: Self) -> Self:
        return self._merge(other, np.logical_xor)

    def __and__(self, other: Self) -> Self:
        return self._merge(other, np.logical_and)

    def __sub__(self, other: Self) -> Self:
        return self._merge(other, np.greater)

    # moving

    def shift(self, *by: int) -> Self:
        """The same cells moved by whole blocks along each axis."""
        if len(by) != len(self.lo) or any(v != int(v) for v in by):
            raise ValueError(f"shift takes {len(self.lo)} whole numbers ({', '.join(self.AXES)}), not {by}")
        return type(self)([a + int(v) for a, v in zip(self.lo, by, strict=True)], self.mask)

    def turned(self, quarters: int = 1, about: tuple[float, float] = (0, 0)) -> Self:
        """Turned clockwise seen from above by quarter turns, about a block or (at .5, .5) a corner of blocks."""
        out = self
        for _ in range(quarters % 4):  # x, z -> cx + cz - z, cz - cx + x
            across, along = about[0] + about[1], about[1] - about[0]
            if across != int(across):
                raise ValueError(
                    f"a quarter turn about {about} does not land on whole blocks: use two whole or two .5"
                )
            lo = list(out.lo)
            lo[0], lo[-1] = int(across) - out.hi[-1], int(along) + out.lo[0]
            out = type(self)(lo, np.flip(np.swapaxes(out.mask, 0, -1), 0))
        return out

    def mirrored(self, axis: str = "x", about: float = 0) -> Self:
        """Flipped along one axis, about a block (whole number) or a joint between blocks (.5)."""
        if axis not in self.AXES or 2 * about != int(2 * about):
            raise ValueError(f"mirrored takes an axis of {', '.join(self.AXES)} and a whole or .5 position")
        i = self.AXES.index(axis)
        lo = list(self.lo)
        lo[i] = int(2 * about) - self.hi[i]
        return type(self)(lo, np.flip(self.mask, i))


def spread(mask: np.ndarray, axis: int, before: int, after: int) -> np.ndarray:
    """Every True cell also marks `before` cells under it and `after` cells over it along one axis."""
    out = mask.copy()
    n = mask.shape[axis]

    def cut(a: int, b: int) -> tuple[slice, ...]:
        return (slice(None),) * axis + (slice(a, b),)

    for k in range(1, min(before, n - 1) + 1):
        out[cut(0, n - k)] |= mask[cut(k, n)]
    for k in range(1, min(after, n - 1) + 1):
        out[cut(k, n)] |= mask[cut(0, n - k)]
    return out
