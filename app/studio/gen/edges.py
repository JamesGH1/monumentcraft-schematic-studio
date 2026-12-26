"""What follows the edge of a plan: runs of stairs that turn its corners, railings, roofs.

They take a material role such as "@ROOF" and use its stairs, slab and full block; the palette decides which.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import numpy as np

from .shapes import Shape, distance, run_distance
from .solids import Curve

if TYPE_CHECKING:
    from .build import Build
    from .paint import Paint

FACINGS = ("north", "east", "south", "west")
_STEPS = ((0, -1), (1, 0), (0, 1), (-1, 0))
_DIAGONALS = ((1, -1), (1, 1), (-1, 1), (-1, -1))  # each between the step of its number and the next
LEVEL = 4
"""In an array of directions: a cell of the edge without one."""


def role_kind(role: str, kind: str, **props: str) -> str:
    """`role_kind("@ROOF", "stairs", facing="south")` -> `@ROOF:stairs[facing=south]`."""
    if not re.fullmatch(r"@[A-Z][A-Z0-9_]*", role):
        raise ValueError(
            f"{role!r} has to be a plain role like '@ROOF': this part needs its block, stairs and slab, "
            "and the palette supplies those"
        )
    return f"{role}:{kind}[{','.join(f'{k}={v}' for k, v in sorted(props.items()))}]"


def outward(mask: np.ndarray, stairs: np.ndarray | None = None, along: int | None = None) -> np.ndarray:
    """Which way the stairs on the edge of a flat mask turn their backs or fronts: for every cell the direction
    out of the shape (index into FACINGS), -1 away from the edge, LEVEL where no stair would look right.

    A stair at a corner only bends when the stair beside it stands crosswise. So all corners in a row look the same
    way along the edge: clockwise, or the other way when the row breaks off there; when it breaks off at both ends
    none of them can bend, and they are LEVEL. That keeps mirrored shapes mirrored.

    `stairs` says which cells get one, all by default. A corner standing alone among them is helped to bend by
    turning the inner corners beside it into stairs too. `along` ignores the two ends of that axis.
    """
    room = np.pad(mask, 1)
    if along is not None:
        room = np.pad(mask, [(1, 1) if i == along else (0, 0) for i in (0, 1)], mode="edge")
        room = np.pad(room, [(0, 0) if i == along else (1, 1) for i in (0, 1)])

    def near(cells: np.ndarray, i: int) -> np.ndarray:
        return _beside(np.pad(cells, 1), *_STEPS[i])

    side = [~_beside(room, *_STEPS[i]) for i in range(4)]
    quarter = [side[i] | side[(i + 1) % 4] | ~_beside(room, *_DIAGONALS[i]) for i in range(4)]
    touched = np.where(mask, np.sum(quarter, axis=0), 0)  # quarters of the cell that touch the outside
    outer, inner = touched == 3, touched == 1
    if stairs is None:
        stairs = mask
    else:
        stairs = stairs | inner & np.logical_or.reduce([near(outer & stairs, i) for i in range(4)])

    out = np.where(touched > 0, LEVEL, -1).astype(np.int8)
    ahead = np.full(mask.shape, -1, np.int8)  # for corners: the direction of the next cell along the edge ...
    back = ahead.copy()  # ... and of the one before
    for i in range(4):
        end = outer & side[i] & near(inner, (i + 2) % 4)  # a slanted shape that ends two blocks wide
        end &= near(end, (i + 1) % 4) | near(end, i - 1)
        out[end | (touched == 2) & quarter[i - 1] & quarter[i]] = i
        ahead[(outer & ~quarter[i]) | (inner & quarter[i - 1])] = i
        back[(outer & ~quarter[i - 1]) | (inner & quarter[i])] = i
    straight = stairs & (out >= 0) & (out < LEVEL)
    corner = stairs & (outer | inner) & ~straight
    clash = np.zeros_like(mask)  # where the edge runs close to itself, the stairs would bend each other
    for i in range(4):
        open_to = np.where(corner, (ahead != i) & (back != i), out % 2 == i % 2)
        clash |= open_to & near(corner | straight & (out % 2 != i % 2), i)
    straight, corner = straight & ~clash, corner & ~clash
    out[~straight & (touched > 0)] = LEVEL
    facing = out.copy()
    for onward in (back, ahead):
        good = _held(corner, np.where(straight, facing, -1), onward)
        out[good] = np.where(outer, (onward + 2) % 4, onward)[good]
    return out


def _held(corner: np.ndarray, straight: np.ndarray, onward: np.ndarray) -> np.ndarray:
    """The corners from which the edge, followed `onward` from corner to corner, comes to a straight stair standing
    crosswise, or round to itself. `straight` has the direction of every straight stair, -1 elsewhere."""
    corner, straight, onward = (
        np.pad(a, 1, constant_values=c) for a, c in ((corner, 0), (straight, -1), (onward, 0))
    )
    at = np.nonzero(corner)
    way = onward[at]
    there = tuple(a + np.array(_STEPS)[way, i] for i, a in enumerate(at))
    count = len(way)
    breaks, holds = count, count + 1
    number = np.where(straight >= 0, holds, breaks)
    number[at] = np.arange(count)
    leads = number[there]
    leads[(leads == holds) & (straight[there] % 2 == way % 2)] = breaks
    leads = np.append(leads, (breaks, holds))
    for _ in range(count.bit_length()):  # each round doubles how far everyone looks
        leads = leads[leads]
    held = np.zeros_like(corner)
    held[at] = leads[:count] != breaks
    return held[1:-1, 1:-1]


def _beside(room: np.ndarray, dx: int, dz: int) -> np.ndarray:
    """What each cell of an array with a border has next to it."""
    return room[1 + dx : room.shape[0] - 1 + dx, 1 + dz : room.shape[1] - 1 + dz]


class Edges:
    """The methods of `Build` that go round a plan."""

    def edge(self: Build, plan: Shape, y: int, role: str, facing: str = "out", half: str = "bottom") -> None:
        """A run of stairs along the inside of a plan's outline, corners joined.

        `facing="out"` puts the tall side outwards (a kerb or parapet), `"in"` puts it inwards (a step up, a
        roof's eave). `half="top"` hangs the stairs upside down: with `"in"` that is a cornice or a bevel under
        a deck. Where the plan is one block thin it lays slabs.
        """
        if facing not in ("in", "out") or half not in ("bottom", "top"):
            raise ValueError(
                f'facing is "in" or "out" and half "bottom" or "top", not {facing!r} and {half!r}'
            )
        if plan:
            self._stairs(plan, outward(plan.mask), y, role, 0 if facing == "out" else 2, half)

    def _stairs(self: Build, plan: Shape, codes: np.ndarray, y: int, role: str, flip: int, half: str) -> None:
        for code in range(5):
            cells = Shape(plan.lo, codes == code)
            if cells:
                value = (
                    role_kind(role, "slab", type=half)
                    if code == LEVEL
                    else role_kind(role, "stairs", facing=FACINGS[(code + flip) % 4], half=half)
                )
                self.fill(cells.up(y), value)

    def railing(self: Build, plan: Shape, y: int, value: str, gaps: Shape | None = None) -> None:
        """A closed railing on a plan's outline, open where it crosses `gaps`: `"@RAIL:fence"`, `:wall`, `:pane`."""
        line = plan.outline()
        self.fill((line - gaps if gaps else line).up(y), value)

    def roof(
        self: Build,
        plan: Shape,
        y: int,
        role: str,
        pitch: float | Curve = 1,
        ridge: str | None = None,
        overhang: int = 0,
        gable: str | Paint | None = None,
    ) -> int:
        """A roof over any plan, with stairs and slabs on its slopes; returns the height of its top layer.

        It rises from every edge towards the middle: a hip roof on a rectangle, a cone on a disc, a pavilion on
        an octagon. `ridge="x"` or `"z"` makes it a gable roof with its ridge along that axis. `pitch` is the
        rise per block (0.5 shallow, 1 with plain stairs, 2 steep), or a `curve` from distance in from the edge
        to height, for mansards, bells and domes. y is the layer of the eave, usually one above the wall.
        `overhang` widens it past the walls; `gable` is the value that closes the walls up to the roof (without it
        the ends of a gable roof stay open).
        """
        if ridge not in (None, "x", "z"):
            raise ValueError(f'ridge is "x", "z" or left out for a hip roof, not {ridge!r}')
        if not plan:
            raise ValueError("a roof needs a plan that is not empty")
        eaves = plan.grow(overhang, sharp=bool(plan.mask.all()))
        room = np.pad(eaves.mask, 1)
        away = distance(~room) if ridge is None else run_distance(~room, 1 if ridge == "x" else 0)
        inward = away[1:-1, 1:-1] - 0.5
        rise = pitch(inward) if isinstance(pitch, Curve) else inward * pitch
        halves = np.where(eaves.mask, np.maximum(np.floor(2 * rise + 0.5), 1), 0).astype(int)
        top = (halves + 1) // 2  # layers up to and including the surface; 0 outside
        lined = np.pad(top, 1)
        across = _STEPS if ridge is None else _STEPS[0::2] if ridge == "x" else _STEPS[1::2]
        lowest = np.min(
            [np.maximum(_beside(lined, *step), 1) for step in across], axis=0
        )  # outside is the eave
        highest = np.max([_beside(lined, *step) for step in _STEPS + _DIAGONALS], axis=0)
        first = np.minimum(lowest, top)
        layers = np.arange(1, int(top.max()) + 1)[None, :, None]
        body = (layers >= first[:, None, :]) & (layers < top[:, None, :]) & eaves.mask[:, None, :]
        self._body(eaves, y, body, role)
        along = None if ridge is None else 0 if ridge == "x" else 1
        for level in range(1, int(top.max()) + 1):
            here = top == level
            codes = outward(top >= level, here & (highest > level), along)
            flat = here & ((codes < 0) | (codes == LEVEL))
            codes[codes == LEVEL] = -1
            self._stairs(eaves, codes, y + level - 1, role, 2, "bottom")
            slabs, blocks = (
                Shape(eaves.lo, flat & (halves % 2 == 1)),
                Shape(eaves.lo, flat & (halves % 2 == 0)),
            )
            if slabs:
                self.fill(slabs.up(y + level - 1), role_kind(role, "slab", type="bottom"))
            if blocks:
                self.fill(blocks.up(y + level - 1), role)
        if gable is not None or ridge is None:
            wall = plan.outline().window(eaves.lo, eaves.mask.shape)
            self._body(
                eaves, y, (layers < first[:, None, :]) & wall[:, None, :], role if gable is None else gable
            )
        return y + int(top.max()) - 1

    def _body(self: Build, plan: Shape, y: int, mask: np.ndarray, value: str | Paint) -> None:
        self.put(np.argwhere(mask) + np.array([plan.lo[0], y, plan.lo[1]]), value)
