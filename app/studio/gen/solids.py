"""Solid shapes over (x, y, z): boxes, towers, domes, hulls, tubes."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from itertools import pairwise
from typing import TYPE_CHECKING, Any

import numpy as np

from .cells import EPS, MOST_CELLS, Cells, spread

if TYPE_CHECKING:
    from .shapes import Shape

Point3 = tuple[float, float, float]


class Solid(Cells):
    """A set of cells in space. Combine with `| & - ^`; move with .shift, .turned, .mirrored."""

    __slots__ = ()
    AXES = "xyz"

    def shell(self, thickness: int = 1, open: str = "") -> Solid:
        """Hollow, with walls `thickness` thick. `open` leaves out the "top", the "bottom" or "both"."""
        if open not in ("", "top", "bottom", "both"):
            raise ValueError(f'open is "top", "bottom" or "both", not {open!r}')
        t = thickness
        outside = np.pad(~self.mask, t, constant_values=True)
        near = np.zeros_like(outside)
        for k in range(-t, t + 1):  # round in plan, like Shape.outline
            side = int(math.sqrt((t + 0.5) ** 2 - k * k))
            near |= np.roll(spread(outside, 2, side, side), k, axis=0)
        near = spread(near, 1, 0 if open in ("top", "both") else t, 0 if open in ("bottom", "both") else t)
        return Solid(self.lo, self.mask & near[t:-t, t:-t, t:-t])

    def layer(self, y: int) -> Shape:
        """The plan of one layer."""
        from .shapes import Shape

        i = y - self.lo[1]
        if not 0 <= i < self.mask.shape[1]:
            return Shape((0, 0), np.zeros((0, 0), bool))
        return Shape((self.lo[0], self.lo[2]), self.mask[:, i])

    def shadow(self) -> Shape:
        """The plan of all layers together, as its shadow at noon."""
        from .shapes import Shape

        return Shape((self.lo[0], self.lo[2]), self.mask.any(axis=1))

    def lifted(self, by: Callable[[Any, Any], Any]) -> Solid:
        """Every column moved up by `by(x, z)`, rounded to whole blocks: a ship's sheer, a humped bridge, a road."""
        if not self:
            return self
        x, z = np.meshgrid(*(np.arange(self.lo[i], self.hi[i] + 1.0) for i in (0, 2)), indexing="ij")
        lift = np.floor(np.broadcast_to(by(x, z), x.shape) + 0.5).astype(int)
        low, rows = int(lift.min()), np.argwhere(self.mask)
        out = np.zeros(np.add(self.mask.shape, (0, int(lift.max()) - low, 0)), bool)
        out[rows[:, 0], rows[:, 1] + lift[rows[:, 0], rows[:, 2]] - low, rows[:, 2]] = True
        return Solid((self.lo[0], self.lo[1] + low, self.lo[2]), out)

    def between(self, y0: int, y1: int) -> Solid:
        """Only the layers from y0 to y1."""
        first, last = max(y0 - self.lo[1], 0), max(y1 - self.lo[1] + 1, 0)
        return Solid((self.lo[0], self.lo[1] + first, self.lo[2]), self.mask[:, first:last])


def solid(a: Point3, b: Point3, test: Callable[[Any, Any, Any], Any]) -> Solid:
    """Any solid from a formula: the cells between two corners where `test(x, y, z)`, given whole arrays, is true."""
    return Solid.where(np.minimum(a, b), np.maximum(a, b), test)


def box(a: Point3, b: Point3) -> Solid:
    """Everything between two opposite corners, both included."""
    return solid(a, b, lambda x, y, z: True)


def ellipsoid(centre: Point3, reach: float | Point3) -> Solid:
    """A ball reaching that many blocks from its centre, or an egg with a reach each along x, y and z. `.between`
    makes it a dome."""
    reach = (reach,) * 3 if np.ndim(reach) == 0 else reach
    for name, given in (("centre", centre), ("reach", reach)):
        if np.shape(given) != (3,):
            also = "one number or " if name == "reach" else ""
            raise ValueError(f"the {name} of an ellipsoid is {also}three numbers (x, y, z), not {given!r}")

    def test(*axes: np.ndarray) -> np.ndarray:
        return sum(((v - c) / (r + 0.5)) ** 2 for v, c, r in zip(axes, centre, reach, strict=True)) <= 1 + EPS

    return Solid.where(
        [c - r for c, r in zip(centre, reach, strict=True)],
        [c + r for c, r in zip(centre, reach, strict=True)],
        test,
    )


class Curve:
    """A line through points, read as a function: `curve([(0, 8), (20, 5)])(10)`. Make it with `curve`."""

    def __init__(self, points: Sequence[tuple[float, float]], smooth: bool):
        self.at, self.values = (np.array(v, float) for v in zip(*sorted(points), strict=True))
        steps = np.diff(self.at)
        if len(steps) == 0 or (steps <= 0).any():
            raise ValueError("a curve needs at least two points, each at a different position")
        self.first, self.last = float(self.at[0]), float(self.at[-1])
        self.slopes = _smooth_slopes(steps, np.diff(self.values) / steps) if smooth else None

    def __call__(self, at: Any) -> Any:
        """The value there (or the array of values); the ends go on flat."""
        if self.slopes is None:
            return np.interp(at, self.at, self.values)
        x = np.clip(at, self.first, self.last)
        i = np.clip(np.searchsorted(self.at, x, side="right") - 1, 0, len(self.at) - 2)
        width = self.at[i + 1] - self.at[i]
        t = (x - self.at[i]) / width
        a, b = self.values[i], self.values[i + 1]
        bend = (
            t
            * (1 - t)
            * ((1 - t) * (self.slopes[i] * width - (b - a)) - t * (self.slopes[i + 1] * width - (b - a)))
        )
        return a + t * (b - a) + bend


def _smooth_slopes(steps: np.ndarray, rises: np.ndarray) -> np.ndarray:
    """Slopes at the points of a monotone cubic (Fritsch-Butland), so a smooth curve never overshoots its points."""
    slopes = np.zeros(len(rises) + 1)
    slopes[0], slopes[-1] = rises[0], rises[-1]
    a, b = rises[:-1], rises[1:]
    same = a * b > 0
    w1, w2 = 2 * steps[1:] + steps[:-1], steps[1:] + 2 * steps[:-1]
    slopes[1:-1][same] = (w1 + w2)[same] / (w1[same] / a[same] + w2[same] / b[same])
    return slopes


def curve(points: Sequence[tuple[float, float]], smooth: bool = True) -> Curve:
    """A function through (position, value) points: smooth without overshooting, or straight pieces."""
    return Curve(points, smooth)


def stack(y0: int, y1: int, plan: Callable[[int], Shape]) -> Solid:
    """One plan per layer: `plan(y)` gives the shape of layer y. For anything that changes on its way up."""
    layers = [(y, s) for y in range(y0, y1 + 1) if (s := plan(y))]
    if not layers:
        return Solid((0, 0, 0), np.zeros((0, 0, 0), bool))
    lo = [min(s.lo[i] for _, s in layers) for i in (0, 1)]
    size = [max(s.hi[i] for _, s in layers) - lo[i] + 1 for i in (0, 1)]
    mask = np.zeros((size[0], y1 - y0 + 1, size[1]), bool)
    for y, s in layers:
        mask[:, y - y0] = s.window(lo, size)
    return Solid((lo[0], y0, lo[1]), mask)


def revolve(profile: Curve | Sequence[tuple[float, float]], at: tuple[float, float] = (0, 0)) -> Solid:
    """A round body from its reach at each height, `[(y, r), …]` or a `curve` of those: towers, domes, spires,
    balusters. Each layer is `disc(r)`; below 0 it is empty."""
    reach = profile if isinstance(profile, Curve) else Curve(profile, smooth=False)
    y0, y1 = math.ceil(reach.first - EPS), math.floor(reach.last + EPS)
    most = float(reach.values.max())
    cx, cz = at

    def test(x: np.ndarray, y: np.ndarray, z: np.ndarray) -> np.ndarray:
        r = np.asarray(reach(y))
        x, z = np.abs(x - cx), np.abs(z - cz)
        return (np.maximum(x, z) <= r + EPS) & (x**2 + z**2 <= (r + 0.5) ** 2 + EPS)

    return Solid.where((cx - most, y0, cz - most), (cx + most, y1, cz + most), test)


def hull(stations: Sequence[tuple[float, Sequence[tuple[float, float]]]], centre: float = 0) -> Solid:
    """A ship's hull along x from its half-widths: `[(x, [(y, half), …]), …]`.

    Each station is one cross-section from its keel (first point) up to its rail (last point), half the width at
    each height. Between stations everything flows smoothly, the keel and rail lines included. `centre` is the
    z of the middle line.
    """
    rows = np.linspace(0, 1, 49)
    xs, keels, rails, halves = [], [], [], []
    for x, points in sorted(stations, key=lambda s: s[0]):
        section = Curve(points, smooth=True)
        xs.append(x)
        keels.append(section.first)
        rails.append(section.last)
        halves.append(section(section.first + rows * (section.last - section.first)))
    keel, rail = (Curve(list(zip(xs, v, strict=True)), smooth=True) for v in (keels, rails))
    along = np.arange(math.ceil(xs[0] - EPS), math.floor(xs[-1] + EPS) + 1)
    table = np.stack(
        [Curve(list(zip(xs, v, strict=True)), smooth=True)(along) for v in np.array(halves).T], axis=1
    )
    lo_y, hi_y = math.ceil(min(keels) - EPS), math.floor(max(rails) + EPS)
    ys = np.arange(lo_y, hi_y + 1)
    half = np.empty((len(along), len(ys)))
    for i, x in enumerate(along):
        k, r = keel(x), rail(x)
        half[i] = np.interp(ys, k + rows * (r - k), table[i], left=-1, right=-1)
    reach = float(half.max())
    return solid(
        (along[0], lo_y, centre - reach),
        (along[-1], hi_y, centre + reach),
        lambda x, y, z: np.abs(z - centre) <= half[:, :, None] + EPS,
    )


def tube(path: Sequence[Point3], r: float) -> Solid:
    """A round bar reaching r blocks around a path of points, so `disc(r)` in section: pipes, arms, cables."""
    points = np.array(path, float)
    lo, hi = np.floor(points.min(0) - r - 1).astype(int), np.ceil(points.max(0) + r + 1).astype(int)
    if math.prod((hi - lo + 1).tolist()) > MOST_CELLS:
        raise ValueError("this tube spans too many cells; check its points")
    mask = np.zeros(hi - lo + 1, bool)
    for a, b in pairwise(points):
        p, q = np.floor(np.minimum(a, b) - r - 1).astype(int), np.ceil(np.maximum(a, b) + r + 1).astype(int)
        axes = np.meshgrid(
            *(np.arange(i, j + 1.0) for i, j in zip(p, q, strict=True)), indexing="ij", sparse=True
        )
        d, away = b - a, [v - c for v, c in zip(axes, a, strict=True)]
        t = np.clip(sum(v * c for v, c in zip(away, d, strict=True)) / max(float(d @ d), EPS), 0, 1)
        off = [np.abs(v - t * c) for v, c in zip(away, d, strict=True)]
        near = np.logical_and.reduce([v <= r + EPS for v in off])
        near &= sum(v**2 for v in off) <= (r + 0.5) ** 2 + EPS
        i, j = p - lo, q - lo + 1
        mask[i[0] : j[0], i[1] : j[1], i[2] : j[2]] |= near
    return Solid(lo.tolist(), mask) | line(path)


def line(path: Sequence[Point3]) -> Solid:
    """A line one block thin through points, every step sharing a face with the next: masts, stays, chains."""
    cells = [tuple(round(v) for v in path[0])]
    for a, b in pairwise(path):
        a, b = np.array(a, float), np.array(b, float)
        for t in np.linspace(0, 1, 2 * math.ceil(float(np.abs(b - a).max())) + 2)[1:]:
            goal = np.floor(a + t * (b - a) + 0.5 + EPS).astype(int)
            for axis in np.argsort(np.abs(b - a), kind="stable"):  # sideways first, so no step is diagonal
                here = list(cells[-1])
                while here[axis] != goal[axis]:
                    here[axis] += 1 if goal[axis] > here[axis] else -1
                    cells.append(tuple(here))
    points = np.array(cells)
    lo = points.min(0)
    mask = np.zeros(points.max(0) - lo + 1, bool)
    mask[tuple((points - lo).T)] = True
    return Solid(lo.tolist(), mask)
