"""Building parts on top of `Build`: windows, doors, whole walls, dormers, columns, stairs, trees.

Upright parts are drawn facing south, towards you, in the wall at z = 0; `sides` and `turned` place them.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from itertools import pairwise
from typing import TYPE_CHECKING

import numpy as np

from .edges import Edges, role_kind
from .paint import chance
from .shapes import Shape, disc, rect, shape
from .solids import Solid, ellipsoid, stack

if TYPE_CHECKING:
    from .build import Build
    from .paint import Paint


class Architecture(Edges):
    """The methods of `Build` that know about buildings."""

    def window(
        self: Build,
        opening: Shape,
        glass: str | None = None,
        frame: str | Paint | None = None,
        sill: str | None = None,
        depth: int = 1,
        recess: int = 0,
    ) -> None:
        """An opening in the wall at z = 0 that you stand in front of (see `sides`): window, doorway or arcade.

        `opening` is an upright shape such as `arch(3, 5).shift(x, y)`. It is cut `depth` blocks into the wall and
        glazed `recess` blocks behind the face. `frame` replaces the wall right around it; `sill` is a role whose
        stairs stick out under it.
        """
        if not 0 <= recess < depth:
            raise ValueError(
                f"recess={recess} hangs the glass outside the opening, which is cut depth={depth} into the wall: "
                f"use depth={max(recess, 0) + 1} or more, or a recess from 0 to {max(depth, 1) - 1}"
            )
        x0, y0, x1, _ = opening.bounds
        self.carve(opening.deep(1 - depth, 0))
        if frame is not None:
            around = opening.grow(1, sharp=True) - opening
            if sill is not None or glass is None:
                around &= rect(x0 - 1, y0, x1 + 1, around.hi[1])
            self.fill(around.deep(0), frame)
        if glass is not None:
            self.fill(opening.deep(-recess), glass)
        if sill is not None:
            self.fill(rect(x0 - 1, y0 - 1, x1 + 1, y0 - 1).deep(1), _under(sill))

    def door(self: Build, x: int, y: int, door: str = "@DOOR", width: int = 1) -> None:
        """A door two blocks high in the wall at z = 0, opening inwards; `width=2` makes a pair, hinged outside.

        x, y is its lower left block. It fills those blocks only: cut a higher doorway with `window` first.
        """
        if width not in (1, 2):
            raise ValueError(f"a door is 1 block wide, or 2 for a pair, not {width}; repeat it for more")
        for i, hinge in enumerate(("left", "right")[:width]):
            for half, up in (("lower", 0), ("upper", 1)):
                leaf = role_kind(door, "door", facing="north", half=half, hinge=hinge)
                self.set((x + i, y + up, 0), leaf)

    def facade(
        self: Build,
        width: int,
        storeys: Sequence[tuple[int, Shape | None]],
        wall: str | Paint | Sequence[str | Paint] = "@WALL",
        trim: str = "@TRIM",
        glass: str = "@GLASS:pane",
        *,
        y: int = 0,
        bay: int = 8,
        pilaster: int = 1,
        cornice: int = 2,
        depth: int = 1,
        free: Shape | None = None,
        wrap: bool = True,
    ) -> list[int]:
        """A whole wall at z = 0 from x = 0 to width - 1, the same from its middle to both ends.

        `storeys` are (height, window) from the ground up. A window is an upright shape drawn from the floor of its
        storey, `arch(3, 5).shift(0, 2)` with its sill at 2; None leaves the storey blank. Every storey ends in a
        band, the top one in a cornice that sticks out `cornice` blocks; a plinth runs along the foot.
        `bay` is about the distance from pilaster to pilaster; what is left over widens the piers at the corners.
        `wall` may be a list with one value for each storey. `depth` is how thick the wall is; the glass
        of a thick one lies one block in. `free` is an upright shape where the wall stays plain, for a door or a
        tower. `wrap` carries bands and corner piers round to the next wall of `sides`; without it they stop at
        the ends. Returns the first x of every window in the top row, to line dormers up with.
        """
        walls = wall if isinstance(wall, list | tuple) else [wall] * len(storeys)
        if not storeys or len(walls) != len(storeys):
            raise ValueError(f"{len(storeys)} storeys and {len(walls)} walls: give one wall, or one for each")
        openings = sorted({w.mask.shape[0] for _, w in storeys if w})
        if len({w % 2 for w in openings}) > 1:
            raise ValueError(
                f"windows {' and '.join(map(str, openings))} wide can't stand exactly above each other: "
                "make all widths odd, or all even"
            )
        posts, gaps = _rhythm(width, bay, pilaster, max(openings, default=1))
        end = int(wrap)

        def outside(x0: int, y0: int, x1: int, y1: int, z: int, value: str) -> None:
            """A piece in front of the wall, but not where it stays free."""
            piece = rect(x0, y0, x1, y1)
            piece = piece - free if free else piece
            if piece:
                self.fill(piece.deep(z), value)

        floor, row = y, []
        for i, ((height, window), value) in enumerate(zip(storeys, walls, strict=True)):
            band = cornice if i == len(storeys) - 1 else 1  # layers of trim that close this storey
            top = floor + height - 1
            for z in range(depth):  # at a corner the inner blocks belong to the face of the next wall
                self.box((z * end, floor, -z), (max(width - 1 - z * end, z * end), top, -z), value)
            self.box((0, top - max(band, 1) + 1, 0), (width - 1, top, 0), trim)
            if window:
                x0, y0, x1, y1 = window.bounds
                lowest, highest = int(i == 0) + 1, height - max(band, 1) - 2
                if y0 < lowest or y1 > highest:
                    low = max(lowest - y0, 0)
                    tall = max(y1 + low + height - highest, height)
                    raise ValueError(
                        f"the window of storey {i + 1} goes from {y0} to {y1}, but between its floor and its band "
                        f"there is room from {lowest} to {highest}, a block for the sill and one for the frame left: "
                        + (f"shift the window up by {low}" if low else "")
                        + (" and " if low and tall > height else "")
                        + (f"make the storey {tall} high" if tall > height else "")
                    )
                row = []
                for left, right in gaps:
                    at = (left + right + x0 - x1) // 2
                    opening = window.shift(at - x0, floor)
                    if not (free and free & opening.grow(1, sharp=True)):
                        self.window(opening, glass, trim, trim, depth, min(depth - 1, 1))
                        row.append(at)
            if pilaster:
                for first, last in posts:
                    wide = first - end * (first == 0), last + end * (last == width - 1)
                    outside(wide[0], floor, wide[1], top - band, 1, trim)
            if i == 0:
                step = role_kind(trim, "stairs", facing="north", half="bottom")
                outside(-end, floor, width - 1 + end, floor, 1, step)
                self.box((0, floor, 0), (width - 1, floor, 0), trim)
            for out in range(1, band + 1):
                level = top - band + out
                for z in range(1, out):
                    outside(-end * z, level, width - 1 + end * z, level, z, trim)
                outside(-end * out, level, width - 1 + end * out, level, out, _under(trim))
            floor = top + 1
        return row

    def dormer(
        self: Build,
        window: Shape,
        trim: str = "@TRIM",
        roof: str = "@ROOF",
        glass: str = "@GLASS:pane",
        depth: int | None = None,
    ) -> None:
        """A small gabled house with a window in its front at z = 0, running back into the roof behind it.

        `window` is an upright shape like for `window`; the front is one block wider on each side. `depth` is how
        far it runs back; left out it is as deep as it is high, enough for a roof that rises a block per block.
        """
        x0, y0, x1, y1 = window.bounds
        deep = y1 - y0 + 2 + (x1 - x0 + 3) // 2 if depth is None else depth
        house = rect(x0 - 1, -deep, x1 + 1, 0)
        self.fill(house.outline().up(y0 - 1, y1 + 1), trim)
        self.carve(house.inset(1).up(y0, y1 + 1))
        self.window(window, glass, sill=trim)
        ridge = self.roof(house, y1 + 2, roof, ridge="z", gable=trim)
        back = shape(
            x0 - 1, y1 + 2, x1 + 1, ridge - 1, lambda x, y: y - y1 - 2 <= np.minimum(x - x0, x1 - x) + 1
        )
        self.fill(back.deep(-deep), roof)  # else daylight comes through over the steps of the stairs

    def soffit(self: Build, opening: Shape, z0: int, z1: int, role: str) -> None:
        """Rounds the head of an arch from z0 to z1: upside-down stairs in the corners of its steps."""
        mask = np.pad(opening.mask, 1)
        cell, above = mask[1:-1, 1:-1], mask[1:-1, 2:]
        left, right = mask[:-2, 1:-1], mask[2:, 1:-1]
        for corner, facing in ((~left & right, "west"), (left & ~right, "east")):
            cells = Shape(opening.lo, cell & ~above & corner)
            if cells:
                self.fill(cells.deep(z0, z1), role_kind(role, "stairs", facing=facing, half="top"))

    def column(
        self: Build,
        plan: Shape,
        y0: int,
        y1: int,
        value: str | Paint,
        capital: str | None = None,
        base: str | None = None,
    ) -> None:
        """A shaft from y0 to y1; the roles `capital` and `base` flare it out by one block at its head and foot."""
        self.fill(plan.up(y0, y1), value)
        flare = plan.grow(1, sharp=True)
        for role, y, half in ((base, y0, "bottom"), (capital, y1, "top")):
            if role is not None:
                self.edge(flare, y, role, "in", half)
                self.fill(plan.up(y), role)

    def steps(self: Build, width: int, rise: int, role: str, solid: str | Paint | None = None) -> None:
        """A straight flight going up northwards, away from you: x 0 .. width-1, the first step at y 0, z 0.

        `solid` fills it down to the floor with that value; without it the underside is smooth and open."""
        for i in range(rise):
            if solid is not None and i:
                self.box((0, 0, -i), (width - 1, i - 1, -i), solid)
            elif i:
                under = role_kind(role, "stairs", facing="south", half="top")
                self.box((0, i - 1, -i), (width - 1, i - 1, -i), under)
            self.box((0, i, -i), (width - 1, i, -i), role_kind(role, "stairs", facing="north", half="bottom"))

    def spiral(
        self: Build,
        r: float,
        y0: int,
        y1: int,
        role: str,
        post: str | Paint | None = None,
        at: tuple[float, float] = (0, 0),
        clockwise: bool = True,
    ) -> None:
        """A spiral stair of slabs from y0 to y1, half a block per step, winding up in a round well of reach r.

        The well is cleared first. It starts in the east and turns clockwise seen from above unless told not to.
        `post` is the newel in the middle.
        """
        well = disc(r, at)
        newel = disc(max(r * 0.2, 0.5 if at[0] % 1 else 0), at)
        self.carve(well.up(y0, y1))
        tread = (well - newel).points()
        angle = np.arctan2(tread[:, 1] - at[1], tread[:, 0] - at[0]) * (1 if clockwise else -1)
        steps = 8 * math.ceil(r) + 1
        step = np.zeros(1, int)
        while len(np.unique(step)) < steps:  # as many to a turn as leave none without a block
            steps -= 1
            step = np.floor(angle / (2 * math.pi) * steps + 1e-9).astype(int) % steps
        for turn in range((2 * (y1 - y0 + 1) - 1) // steps + 1):
            n = step + turn * steps
            for odd, half in enumerate(("bottom", "top")):
                use = (n % 2 == odd) & (y0 + n // 2 <= y1)
                pos = np.stack([tread[use, 0], y0 + n[use] // 2, tread[use, 1]], axis=1)
                self.put(pos, role_kind(role, "slab", type=half))
        if post is not None:
            self.fill(newel.up(y0, y1), post)

    def tree(
        self: Build,
        height: int = 12,
        reach: float | None = None,
        trunk: str = "@TRUNK",
        leaves: str = "@LEAVES",
        seed: int = 1,
        conifer: bool = False,
    ) -> None:
        """A tree standing on 0 0 0, with a round crown, or in tiers to a point as a `conifer`.

        `reach` is that of its crown (a good third of the height when left out). Another `seed` gives another tree
        of the same kind. The leaves never decay.
        """
        if height < 4:
            raise ValueError(f"a tree is at least 4 blocks high, not {height}")
        leaf, bark = f"{leaves}[persistent=true]", f"{trunk}:pillar[axis=y]"
        if conifer:
            crown, stem = _conifer(height, height * 0.2 + 1 if reach is None else reach)
            self.fill(crown, leaf)
            self.fill(stem, bark)
            return
        stem = disc(height // 20)
        reach = height * 0.38 if reach is None else reach
        luck = np.random.default_rng(seed % 2**32)
        middle = height - 1 - reach * 0.9
        crown = ellipsoid((0, middle, 0), (0.75 * reach, 0.9 * reach, 0.75 * reach))
        first = luck.uniform(0, 2 * math.pi)
        for i in range(6):  # smaller balls all round make it lumpy
            turn, size = first + i * math.pi / 3, reach * luck.uniform(0.45, 0.6)
            out = reach - size
            ball = (out * math.cos(turn), middle + reach * luck.uniform(-0.4, 0.3), out * math.sin(turn))
            crown |= ellipsoid(ball, (size, 0.8 * size, size))
        core = crown - crown.shell() | stem.up(0, max(round(middle), 0))
        near = core
        for step in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
            near |= core.shift(*step) | core.shift(*(-v for v in step))
        self.fill(core, leaf)
        skin = (crown & near).points()  # leaves missing here and there, but none without a hold
        self.put(skin[chance(*skin.T, seed) < 0.85], leaf)
        self.fill(stem.up(0, max(round(middle), 0)), bark)


def _conifer(height: int, reach: float) -> tuple[Solid, Solid]:
    """Crown and trunk of a fir: skirts one above the other, each wide at its foot, drawn in towards a tip."""
    foot, tip = max(height // 7, 1), height - 1
    layers = tip - foot
    skirts = max(round(layers / (2 if height < 18 else 3)), 1)
    widths = {tip: 0.0}
    for i in range(skirts):
        first, last = (foot + (layers * n + skirts // 2) // skirts for n in (i, i + 1))
        width = 1 + (reach - 0.7) * (1 - i / skirts)  # the lowest ends a bit beyond `reach`: that looks round
        for y in range(first, last):
            widths[y] = max(width * (1 - 0.5 * (y - first) / (last - first)), 1)

    def layer(y: int) -> Shape:
        r = widths[y]
        return shape(-reach, -reach, reach, reach, lambda x, z: x * x + z * z <= r * r)

    def core(y: int) -> Shape:  # hidden in the leaves all the way up
        thick = height // 20
        return disc(thick if widths.get(y, reach) >= 1.5 * thick + 1 else 0)

    return stack(foot, tip, layer), stack(0, tip - 1, core)


def _under(role: str) -> str:
    """Stairs hanging upside down against the wall: a sill, a band, a cornice."""
    return role_kind(role, "stairs", facing="north", half="top")


def _rhythm(
    width: int, bay: int, post: int, opening: int
) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """The pilasters along a wall, first and last block of each, and the bays between them. Mirror-symmetric.

    All bays are equally wide and hold a framed opening exactly in their middle. What does not divide goes to the
    piers at the ends, and one block to the pilaster in the middle where the numbers are odd.
    """
    least = opening + 2 + post
    if bay < least:
        raise ValueError(
            f"bay={bay} is too narrow: a window {opening} wide with its frame and a pilaster of {post} need {least}"
        )
    best = (math.inf, 0, 0, 0)
    for step in range(least, width):
        for n in range(1, (width - post) // step + 1):
            rest = width - post - n * step
            if (step - least) % 2 or (rest % 2 and n % 2):
                continue
            best = min(best, (2 * abs(step - bay) + rest // 2 + rest % 2, step, n, rest))
    _, step, n, rest = best
    if not n:  # too short for even one bay
        return [(0, min(post, width) - 1), (max(width - post, 0), width - 1)], []
    extra, odd = divmod(rest, 2)
    starts = [extra + i * step + (odd if 2 * i > n else 0) for i in range(n + 1)]
    posts = [(at, at + post - 1 + (odd if 2 * i == n else 0)) for i, at in enumerate(starts)]
    posts = [(0, posts[0][1]), *posts[1:-1], (posts[-1][0], width - 1)]
    return posts, [(a[1] + 1, b[0] - 1) for a, b in pairwise(posts)]
