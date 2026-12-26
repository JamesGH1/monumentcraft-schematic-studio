"""Flat shapes: plans over (x, z), or the outline of something upright over (x, y).

Sizes are reaches: `disc(5)` goes from -5 to 5 and is 11 wide. For an even width put the centre on a joint
between blocks: `disc(4.5, at=(0.5, 0.5))` goes from -4 to 5 and is 10 wide.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np

from .cells import EPS, Cells, spread
from .solids import Solid

Point = tuple[float, float]


class Shape(Cells):
    """A flat set of cells. Combine with `| & - ^`; move with .shift, .turned, .mirrored."""

    __slots__ = ()
    AXES = "xz"

    def up(self, y0: int, y1: int | None = None) -> Solid:
        """This plan standing from layer y0 to y1, both included (one layer when y1 is left out)."""
        n = _count(y0, y1)
        return Solid((self.lo[0], y0, self.lo[1]), np.repeat(self.mask[:, None, :], n, axis=1))

    def deep(self, z0: int, z1: int | None = None) -> Solid:
        """This upright outline (x, y) pushed through from z0 to z1, both included."""
        n = _count(z0, z1)
        return Solid((*self.lo, z0), np.repeat(self.mask[:, :, None], n, axis=2))

    def grow(self, n: int, sharp: bool = False) -> Shape:
        """`n` blocks wider all round. Corners round off like a real offset; `sharp` keeps them square."""
        if n < 0:
            return self.inset(-n)
        room = np.pad(self.mask, n)
        if sharp:
            return Shape([a - n for a in self.lo], spread(spread(room, 0, n, n), 1, n, n))
        return Shape([a - n for a in self.lo], distance(room, n + 1) <= n + 0.5)

    def inset(self, n: int) -> Shape:
        """`n` blocks narrower all round (holes get wider)."""
        if n < 0:
            return self.grow(-n)
        room = np.pad(self.mask, 1)
        return Shape([a - 1 for a in self.lo], room & (distance(~room, n + 1) > n + 0.5))

    def outline(self, width: int = 1) -> Shape:
        """The outer `width` blocks, along holes too. Always joined face to face, so walls and railings close."""
        return self - self.inset(width)


def _count(first: int, last: int | None) -> int:
    n = 1 if last is None else last - first + 1
    if n < 1:
        raise ValueError(f"the first layer ({first}) is above the last ({last})")
    return n


def distance(mask: np.ndarray, limit: int | None = None) -> np.ndarray:
    """Blocks from every cell to the nearest True cell, centre to centre; infinite beyond `limit`."""
    limit = max(mask.shape) if limit is None else limit
    along = run_distance(mask, 0)
    best = along**2
    n = mask.shape[1]
    for k in range(1, min(limit, n - 1) + 1):
        best[:, k:] = np.minimum(best[:, k:], along[:, :-k] ** 2 + k * k)
        best[:, :-k] = np.minimum(best[:, :-k], along[:, k:] ** 2 + k * k)
    return np.sqrt(best)


def run_distance(mask: np.ndarray, axis: int) -> np.ndarray:
    """Blocks from every cell to the nearest True cell in its own row along one axis."""
    m = np.moveaxis(mask, axis, 0)
    n = len(m)
    at = np.arange(n, dtype=float)[:, None]
    before = at - np.maximum.accumulate(np.where(m, at, -np.inf), axis=0)
    after = np.minimum.accumulate(np.where(m, at, np.inf)[::-1], axis=0)[::-1] - at
    return np.moveaxis(np.minimum(before, after), 0, axis)


def shape(x0: float, z0: float, x1: float, z1: float, test: Callable[[Any, Any], Any]) -> Shape:
    """Any shape from a formula: the cells in the rectangle where `test(x, z)`, given whole arrays, is true."""
    return Shape.where((x0, z0), (x1, z1), test)


def rect(x0: int, z0: int, x1: int, z1: int) -> Shape:
    """A rectangle between two corners, both included."""
    return Shape.where((x0, z0), (x1, z1), lambda x, z: True)


def ellipse(rx: float, rz: float, at: Point = (0, 0)) -> Shape:
    """An ellipse reaching rx and rz blocks from its centre."""
    cx, cz = at
    return Shape.where(
        (cx - rx, cz - rz),
        (cx + rx, cz + rz),
        lambda x, z: ((x - cx) / (rx + 0.5)) ** 2 + ((z - cz) / (rz + 0.5)) ** 2 <= 1 + EPS,
    )


def disc(r: float, at: Point = (0, 0)) -> Shape:
    """A round disc reaching r blocks from its centre: 2r + 1 wide."""
    return ellipse(r, r, at)


def octagon(r: float, diagonal: float | None = None, at: Point = (0, 0)) -> Shape:
    """Eight sides, flat to the axes: r to the four straight sides, `diagonal` to the four slanted ones
    (same as r when left out). Always symmetric in all eight ways."""
    cx, cz = at
    slant = (r if diagonal is None else diagonal) * math.sqrt(2) + EPS
    return Shape.where(
        (cx - r, cz - r), (cx + r, cz + r), lambda x, z: np.abs(x - cx) + np.abs(z - cz) <= slant
    )


def polygon(points: Sequence[Point]) -> Shape:
    """Any outline through these corners, in order; cells on the line belong to it."""
    if len(points) < 3:
        raise ValueError(f"a polygon needs at least 3 corners, not {len(points)}")
    xs, zs = zip(*points, strict=True)

    def test(x: np.ndarray, z: np.ndarray) -> np.ndarray:
        inside = np.zeros(np.broadcast_shapes(x.shape, z.shape), bool)
        on_line = inside.copy()
        for (ax, az), (bx, bz) in zip(points, [*points[1:], points[0]], strict=True):
            if az != bz:
                inside ^= ((az > z) != (bz > z)) & (x < (bx - ax) * (z - az) / (bz - az) + ax)
            on_line |= _to_segment(x, z, (ax, az), (bx, bz)) <= EPS
        return inside | on_line

    return Shape.where((min(xs), min(zs)), (max(xs), max(zs)), test)


def _to_segment(x: Any, z: Any, a: Point, b: Point) -> Any:
    dx, dz = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dz * dz
    t = np.clip(((x - a[0]) * dx + (z - a[1]) * dz) / length, 0, 1) if length else 0
    return np.hypot(x - a[0] - t * dx, z - a[1] - t * dz)


def strip(a: Point, b: Point, width: float) -> Shape:
    """A straight band `width` wide from a to b, at any angle: spokes, roads, bridges. An odd width wants its
    line on whole coordinates, an even one on halves. On a slant, less than 2 wide touches only at corners."""
    dx, dz = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dz)
    if not length:
        raise ValueError(f"a strip needs two different ends, not {a} twice")
    dx, dz, half = dx / length, dz / length, width / 2

    def test(x: np.ndarray, z: np.ndarray) -> np.ndarray:
        along = (x - a[0]) * dx + (z - a[1]) * dz
        across = (z - a[1]) * dx - (x - a[0]) * dz
        return (along >= -EPS) & (along <= length + EPS) & (np.abs(across) < half - EPS)

    lo = min(a[0], b[0]) - half, min(a[1], b[1]) - half
    return Shape.where(lo, (max(a[0], b[0]) + half, max(a[1], b[1]) + half), test)


def arch(width: int, height: int, rise: float | None = None) -> Shape:
    """An upright opening, x from 0 to width-1 and y from 0 to height-1, with an arched head.

    `rise` is how much of the height the head takes: 0 is a flat top, less than width/2 a shallow
    (segmental) arch, width/2 a round one (the default), more a pointed gothic one. Small round arches come out
    square: a 3-wide one needs rise=2 to show.
    """
    half = width / 2
    rise = half if rise is None else rise
    if not 0 <= rise <= height:
        raise ValueError(f"the head of an arch rises between 0 and its height {height}, not {rise}")
    spring = height - rise

    def test(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        side, over = np.abs(x + 0.5 - half), y + 0.5 - spring
        if rise == 0:
            return over < 0
        if rise <= half:  # one circle through both springing points and the crown
            radius = (half**2 + rise**2) / (2 * rise)
            head = side**2 + (over + radius - rise) ** 2 <= radius**2 + EPS
        else:  # two circles, each springing from one side and meeting at the point
            radius = (half**2 + rise**2) / width
            head = (side + radius - half) ** 2 + over**2 <= radius**2 + EPS
        return (over < 0) | head

    return Shape.where((0, 0), (width - 1, height - 1), test)


def bays(length: int, width: int, gap: int, margin: int = 0) -> list[int]:
    """First blocks of as many `width`-wide items as fit along 0 .. length-1 with `gap` between them.

    Always mirror-symmetric: when the numbers don't come out even, the middle gap is one wider.
    `margin` keeps that many blocks free at each end.
    """
    if width < 1 or gap < 0:
        raise ValueError(f"bays need a width of at least 1 and a gap of at least 0, not {width} and {gap}")
    n = max((length - 2 * margin + gap) // (width + gap), 0)
    if n % 2 and (length - width) % 2:
        n -= 1
    left = [(length - (n * width + (n - 1) * gap)) // 2 + i * (width + gap) for i in range((n + 1) // 2)]
    return sorted({*left, *(length - width - x for x in left)})
