"""The generator library: exact shapes, stairs that face the right way, and turns that turn everything."""

import time
from itertools import pairwise

import numpy as np
import pytest

from studio.connect import settle
from studio.gen import (
    Build,
    Shape,
    arch,
    bays,
    blend,
    box,
    curve,
    disc,
    ellipse,
    ellipsoid,
    hull,
    line,
    mix,
    octagon,
    param,
    pattern,
    polygon,
    rect,
    revolve,
    shape,
    stack,
    strip,
    tube,
)
from studio.gen.params import resolve
from studio.grid import SectionMap, Table
from studio.states import Registry, split
from studio.transform import turn, turn_positions

STONE = {
    "door": "oak_door",
    "pane": "glass_pane",
    "pillar": "oak_log",
    "block": "stone_bricks",
    "stairs": "stone_brick_stairs",
    "slab": "stone_brick_slab",
    "fence": "oak_fence",
}


def cells(b: Build) -> dict[tuple[int, int, int], str]:
    """What the build holds: position -> value, turned as the sandbox's parent turns it."""
    pos, ids, values = b.finish()
    named = [turn(*v) for v in values]
    return {tuple(p): named[i] for p, i in zip(pos.tolist(), ids.tolist(), strict=True)}


def finished(b: Build) -> dict[tuple[int, int, int], str]:
    """The same, as the exact states the game would show, every role made of stone bricks."""
    registry, values, states, raw = Registry.load(), Table("-"), Table(), SectionMap()
    placed = cells(b)
    ids = [
        values.id(registry.resolve_role(v, {split(v)[0].split(":")[0][1:]: STONE}) if v[0] == "@" else v)
        for v in placed.values()
    ]
    raw.set_many(np.array(list(placed), np.int32), np.array(ids, np.uint16))
    pos, found = SectionMap(settle(raw, values, states)).cells()
    return {tuple(p): states[i] for p, i in zip(pos.tolist(), found.tolist(), strict=True)}


def looks(states: dict) -> dict:
    """The same with every stair as the quarters it fills: a corner has two names, and both look alike."""
    out = {}
    for p, state in states.items():
        block, props = split(state)
        stair = block.endswith("_stairs")
        out[p] = (block, props["half"], frozenset(full_quarters(state))) if stair else state
    return out


def turned(placed: dict, rotate: int, mirror: str | None = None) -> dict:
    pos = turn_positions(np.array(list(placed)), rotate, mirror)
    return {tuple(p): turn(v, rotate, mirror) for p, v in zip(pos.tolist(), placed.values(), strict=True)}


def drawn(shape: Shape) -> list[str]:
    return ["".join(".#"[int(v)] for v in row) for row in shape.mask.T]


def pieces(points: set[tuple[int, ...]]) -> int:
    """How many groups of cells that touch face to face."""
    left, count = set(points), 0
    while left:
        count, queue = count + 1, [left.pop()]
        while queue:
            p = queue.pop()
            for axis in range(len(p)):
                for step in (-1, 1):
                    q = (*p[:axis], p[axis] + step, *p[axis + 1 :])
                    if q in left:
                        left.remove(q)
                        queue.append(q)
    return count


# shapes


def test_reaches_odd_and_even():
    assert disc(5).bounds == (-5, -5, 5, 5) and disc(4.5, at=(0.5, 0.5)).bounds == (-4, -4, 5, 5)
    assert drawn(disc(2)) == [".###.", "#####", "#####", "#####", ".###."]
    assert drawn(disc(1.5, at=(0.5, 0.5))) == [".##.", "####", "####", ".##."]
    assert rect(0, 0, 9, 3).bounds == (0, 0, 9, 3) and len(rect(0, 0, 9, 3)) == 40


@pytest.mark.parametrize("r", [1, 2, 7, 26, 100, 4.5, 12.5])
def test_round_and_eight_sided_shapes_are_fully_symmetric(r):
    c = (r % 1, r % 1)
    for plan in (
        disc(r, c),
        octagon(r, at=c),
        octagon(r, r + 3, at=c),
        disc(r, c).outline(),
        disc(r, c).grow(3),
    ):
        assert plan == plan.turned(1, c) == plan.mirrored("x", c[0]) == plan.mirrored("z", c[1])


def test_polygons():
    assert polygon([(0, 0), (4, 0), (4, 4), (0, 4)]) == rect(0, 0, 4, 4)
    assert drawn(polygon([(0, 0), (4, 0), (0, 4)])) == ["#####", "####.", "###..", "##...", "#...."]
    assert strip((0, 0), (9, 0), 3) == rect(0, -1, 9, 1)
    assert strip((0, 0.5), (9, 0.5), 4) == rect(0, -1, 9, 2)


def test_offsets():
    assert rect(0, 0, 9, 9).inset(2) == rect(2, 2, 7, 7)
    assert rect(0, 0, 9, 9).grow(2, sharp=True) == rect(-2, -2, 11, 11)
    assert disc(9).grow(3).bounds == disc(12).bounds and not disc(12) - disc(9).grow(3)
    assert len(rect(0, 0, 3, 3).inset(2)) == 0
    for plan in (disc(12), octagon(9), octagon(20) - disc(6)):
        assert pieces({tuple(p) for p in plan.outline().points()}) in (1, 2)  # one closed line per edge


def test_set_operations_and_moves():
    a, b = rect(0, 0, 4, 4), rect(3, 3, 8, 8)
    assert len(a | b) == 25 + 36 - 4 and (a & b) == rect(3, 3, 4, 4) and len(a - b) == 21 and len(a ^ b) == 53
    assert not (a & rect(50, 50, 60, 60)) and (a - a | b) == b
    assert a.turned(1, about=(0.5, 0.5)) == rect(-3, 0, 1, 4)
    with pytest.raises(ValueError, match="whole blocks"):
        a.turned(1, about=(0.5, 0))
    with pytest.raises(TypeError, match=r"\.up\(y0, y1\)"):
        a | a.up(0)


def test_arches():
    assert drawn(arch(5, 5).mirrored("z"))[:3] == [".###.", "#####", "#####"]
    assert drawn(arch(7, 8, rise=7).mirrored("z")) == ["...#...", "..###..", ".#####.", ".#####.", *["#######"] * 4]  # fmt: skip
    assert arch(4, 3, rise=0) == rect(0, 0, 3, 2)
    assert arch(6, 9) == arch(6, 9).mirrored("x", 2.5)


@pytest.mark.parametrize("length", range(5, 40))
def test_bays_are_symmetric_and_apart(length):
    for width, gap in ((1, 2), (2, 2), (3, 2), (3, 3)):
        at = bays(length, width, gap, margin=1)
        assert at == sorted(length - width - x for x in at)
        assert all(b - a in (width + gap, width + gap + 1) for a, b in pairwise(at))
        assert all(x >= 1 for x in at)


def test_solids():
    assert box((0, 0, 0), (2, 3, 4)) == rect(0, 0, 2, 4).up(0, 3)
    assert ellipsoid((0, 0, 0), 6).layer(0) == disc(6)
    cone = revolve([(0, 8), (8, 0)])
    assert [cone.layer(y).hi[0] for y in range(9)] == [8, 7, 6, 5, 4, 3, 2, 1, 0]
    assert disc(8).up(0, 9).shell(2, open="both").layer(5) == disc(8).outline(2)
    assert rect(0, 0, 3, 0).up(0, 1).lifted(lambda x, z: x / 2).layer(0) == rect(0, 0, 0, 0)


@pytest.mark.parametrize("r", [1, 1.5, 2, 3.5, 4.4])
def test_a_reach_is_the_same_everywhere(r):
    """`tube(r=1.5)` was 5 wide and `disc(1.5)` 3."""
    for at in ((0, 0), (0.5, 0.5)):
        assert tube([(at[0], 0, at[1]), (at[0], 9, at[1])], r).layer(5) == disc(r, at), at
        assert revolve([(0, r), (3, 9)], at).layer(0) == disc(r, at), at
    assert disc(2).grow(3).bounds == disc(5).bounds


def test_thin_things_hold_together():
    path = [(0, 0, 0), (9, 14, 3), (20, 11, 0), (30, 5, -8)]
    for solid in (line(path), tube(path, 0), tube(path, 1.5), line([(0, 0, 0), (-7, 33, 2)])):
        assert pieces({tuple(p) for p in solid.points()}) == 1
    assert (0, 0, 0) in line(path) and (30, 5, -8) in line(path)


def test_hull_follows_its_stations():
    box_like, narrow = [(0, 4), (6, 4)], [(2, 0), (8, 3)]
    ship = hull([(0, box_like), (20, box_like), (30, narrow)])
    assert ship == ship.mirrored("z") and ship.layer(3).window((10, -9), (1, 19)).sum() == 9
    assert ship.bounds == (0, 0, -4, 30, 8, 4) and (30, 8, 3) in ship and (30, 1, 0) not in ship


def test_smooth_curves_do_not_overshoot():
    c = curve([(0, 0), (1, 10), (2, 10), (9, 3)])
    at = c(np.linspace(-1, 12, 400))
    assert at.min() == 0 and at.max() == 10 and c(0) == 0 and c(9) == 3 and c(99) == 3
    assert np.allclose(curve([(0, 0), (5, 10)])(np.arange(6)), np.arange(6) * 2)


# building


def test_last_write_wins_and_air_is_a_value():
    b = Build()
    b.box((0, 0, 0), (2, 0, 0), "@A")
    b.set((1, 0, 0), "@B")
    b.carve(box((2, 0, 0), (2, 0, 0)))
    assert cells(b) == {(0, 0, 0): "@A", (1, 0, 0): "@B", (2, 0, 0): "minecraft:air"}


def component(b: Build) -> None:
    b.edge(rect(0, 0, 6, 3), 0, "@A", "in")
    b.roof(rect(1, 1, 6, 4), 2, "@A", ridge="x", overhang=1)
    b.steps(2, 3, "@A")
    b.set((9, 9, 9), "@A:fence_gate[facing=east,open=true]")
    b.set((9, 8, 9), "minecraft:oak_door[facing=north,half=lower,hinge=left]")


@pytest.mark.parametrize(
    ("rotate", "mirror"), [(90, None), (180, None), (270, None), (0, "x"), (90, "x"), (0, "z")]
)
def test_placing_turns_positions_and_blocks_like_the_engine(rotate, mirror):
    plain, placed = Build(), Build()
    component(plain)
    with placed.turned(rotate // 90):
        if mirror:
            with placed.mirrored(mirror):
                component(placed)
        else:
            component(placed)
    assert cells(placed) == turned(cells(plain), rotate, mirror)


def test_nested_frames():
    b = Build()
    with b.at(10, 5, 0), b.turned(1), b.at(2, 0, 0):
        b.set((1, 0, 0), "@A:stairs[facing=east]")
        b.mark("here", (0, 0, 0), (1, 1, 0))
        b.mark("here", (0, 0, 0))
    for i in b.repeat(3, (2, 0, 0)):
        b.set((0, 0, 0), f"@R{i}")
    assert cells(b) == {(10, 5, 3): "@A:stairs[facing=south]"} | {(2 * i, 0, 0): f"@R{i}" for i in range(3)}
    assert b.marks == {"here": [10, 5, 2, 10, 6, 3], "here_2": [10, 5, 2, 10, 5, 2]}


def test_sides_go_round_a_rectangle_seen_from_outside():
    b = Build()
    for side in b.sides(0, 0, 4, 2):
        b.set((0, 0, 0), f"@{side.name.upper()}")  # the left end of every wall
        b.set((side.width - 2, 1, 1), "@A:stairs[facing=north]")  # towards the wall, one block out
    assert cells(b) == {
        **{(0, 0, 2): "@SOUTH", (0, 0, 0): "@WEST", (4, 0, 0): "@NORTH", (4, 0, 2): "@EAST"},
        **{(3, 1, 3): "@A:stairs[facing=north]", (-1, 1, 1): "@A:stairs[facing=east]"},
        **{(1, 1, -1): "@A:stairs[facing=south]", (5, 1, 1): "@A:stairs[facing=west]"},
    }


def test_even_centres():
    b = Build()
    for _ in b.around(about=(0.5, 0.5)):
        b.set((1, 0, 1), "@A")
    assert set(cells(b)) == {(0, 0, 0), (1, 0, 0), (0, 0, 1), (1, 0, 1)}
    with pytest.raises(ValueError, match="whole blocks"), b.turned(1, about=(0.5, 0)):
        pass


# stairs and roofs: half of an early version's edge stairs faced inwards, and turns broke the symmetry

OUT = {"north": (0, -1), "east": (1, 0), "south": (0, 1), "west": (-1, 0)}


def full_quarters(state: str) -> set[tuple[int, int]]:
    """Which quarters of a stair, seen from above, have full height: (x, z) of -1 and 1."""
    _, props = split(state)
    fx, fz = OUT[props["facing"]]
    quarters = {(x, z) for x in (-1, 1) for z in (-1, 1)}
    back = {q for q in quarters if q[0] * fx + q[1] * fz > 0}
    shape, _, hand = props["shape"].partition("_")
    if shape == "straight":
        return back
    left = {q for q in quarters if q[0] * fz - q[1] * fx > 0}
    beside = left if hand == "left" else quarters - left
    return back & beside if shape == "outer" else back | beside


@pytest.mark.parametrize(
    "plan", [rect(0, 0, 9, 6), octagon(12), disc(9), octagon(20) - octagon(7), disc(8) | rect(0, 0, 14, 3)]
)
def test_edges_face_out_everywhere(plan):
    b = Build()
    b.edge(plan, 0, "@A", "out")
    states = finished(b)
    assert {(x, z) for x, _, z in states} == {tuple(p) for p in plan.outline().points().tolist()}
    for (x, _, z), state in states.items():
        for qx, qz in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
            open_quarter = any(p not in plan for p in ((x + qx, z), (x, z + qz), (x + qx, z + qz)))
            assert ((qx, qz) in full_quarters(state)) == open_quarter, (x, z, state)


SLANTED = polygon([(-9, -3), (2, -11), (10, 1), (4, 9), (-5, 8)])
BENT = rect(0, 0, 13, 4) | rect(0, 0, 5, 12)
PLANS = {
    **{f"disc {r}": (disc(r, (r % 1, r % 1)), r % 1) for r in (3, 7, 10, 4.5, 8.5)},
    **{f"octagon {r}": (octagon(r, r + 1, (r % 1, r % 1)), r % 1) for r in (5, 9, 6.5)},
    "ellipse": (ellipse(13, 8), 0),
    "ring": (octagon(12) - octagon(4), 0),
    "diamond": (shape(-9, -9, 9, 9, lambda x, z: abs(x) + abs(z) <= 9), 0),
    "hexagon": (polygon([(0, -12), (10, -6), (10, 6), (0, 12), (-10, 6), (-10, -6)]), 0),
    "cross": (rect(-9, -2, 9, 2) | rect(-2, -9, 2, 9), 0),
    "slanted": (SLANTED, 0),
    "bent": (BENT, 0),
    "thin": (rect(0, 0, 6, 0) | rect(0, 0, 0, 5), 0),
}


def crowned(plan: Shape, ridge: str | None = None) -> Build:
    """Everything that follows the edge of a plan, one above the other."""
    b = Build()
    for i, (facing, half) in enumerate((f, h) for f in ("in", "out") for h in ("bottom", "top")):
        b.edge(plan, 2 * i, "@A", facing, half)
    b.railing(plan, 8, "@A:fence")
    bell = curve([(0, 0.5), (1.5, 5), (5, 8), (12, 10)])
    for i, pitch in enumerate((0.5, 1, 2, bell)):
        b.roof(plan, 10 + 45 * i, "@A", pitch, ridge, overhang=i % 3, gable="@A" if ridge else None)
    return b


@pytest.mark.parametrize("name", PLANS)
def test_what_follows_an_edge_is_the_mirror_image_on_the_mirrored_plan(name):
    """Corners on slanted and round edges took the same of their two directions on both flanks."""
    plan, c = PLANS[name]
    for ridge, crosswise in ((None, None), ("x", "z")):
        here = finished(crowned(plan, ridge))
        for twin, rotate, mirror in (
            (crowned(plan.mirrored("x"), ridge), 0, "x"),
            (crowned(plan.turned(1), crosswise), 90, None),
        ):
            assert looks(finished(twin)) == looks(turned(here, rotate, mirror))
        if plan == plan.mirrored("x", c):
            flipped = {(int(2 * c) + x, y, z): s for (x, y, z), s in turned(here, 0, "x").items()}
            assert looks(flipped) == looks(here)


@pytest.mark.parametrize("plan", [octagon(9), disc(9), disc(12.5, (0.5, 0.5))])
def test_the_corners_of_a_round_roof_are_corners(plan):
    """No straight stair may stand where the layer above draws back on two sides."""
    b = Build()
    b.roof(plan, 0, "@A")
    states = finished(b)
    for (x, y, z), state in states.items():
        if "stairs" in state and (x, y + 1, z) not in states:
            low = [(dx, dz) for dx, dz in OUT.values() if (x + dx, y, z + dz) not in states]
            if len(low) == 2:
                assert len(full_quarters(state)) == 1, (x, y, z, state)


def test_a_big_slanted_roof_takes_no_time():
    """Rows of corners were once followed one step at a time: a minute for this one."""
    diamond = shape(-150, -150, 150, 150, lambda x, z: abs(x) + abs(z) <= 150)
    started = time.monotonic()
    Build().roof(diamond, 0, "@A", pitch=2)
    assert time.monotonic() - started < 8


def test_thin_plans_get_slabs():
    b = Build()
    b.edge(rect(0, 0, 5, 0), 0, "@A")
    assert set(cells(b).values()) == {"@A:slab[type=bottom]"}


@pytest.mark.parametrize("wide", [6, 7])
def test_gable_roof(wide):
    b = Build()
    peak = b.roof(rect(0, 0, 9, wide - 1), 5, "@A", ridge="x", overhang=1, gable="@W")
    states = finished(b)
    section = {(y, z): s for (x, y, z), s in states.items() if x == 4}
    for i in range((wide + 2) // 2):  # both slopes climb one block per block, facing the ridge
        if i < (wide + 1) // 2:
            assert "facing=south" in section[5 + i, -1 + i] and "facing=north" in section[5 + i, wide - i]
    assert peak == max(y for y, _ in section) == 5 + (wide + 1) // 2
    assert all("shape=straight" in s for s in states.values() if "stairs" in s)
    assert pieces(set(states)) == 1
    ends = [p for p in cells(b) if cells(b)[p] == "@W"]
    assert {x for x, _, _ in ends} == {0, 9}


@pytest.mark.parametrize("pitch", [0.5, 1, 2, 3, curve([(0, 0), (2, 6), (12, 9)], smooth=False)])
@pytest.mark.parametrize(
    "plan", [rect(0, 0, 14, 9), octagon(8), disc(7), rect(0, 0, 14, 5) | rect(0, 0, 5, 14)]
)
def test_roofs_cover_and_hold_together(plan, pitch):
    b = Build()
    b.roof(plan, 0, "@A", pitch=pitch, overhang=1)
    states = finished(b)
    assert pieces(set(states)) == 1
    assert {(x, z) for x, _, z in states} >= {tuple(p) for p in plan.points().tolist()}


def test_window_cuts_frames_and_glazes():
    b = Build()
    b.box((0, 0, -1), (6, 6, 0), "@W")
    b.window(arch(3, 4, rise=0).shift(2, 2), "@GLASS:pane", frame="@F", sill="@A", depth=2, recess=1)
    placed = cells(b)
    assert placed[3, 3, 0] == "minecraft:air" and placed[3, 3, -1] == "@GLASS:pane"
    assert placed[1, 3, 0] == placed[3, 6, 0] == "@F" and placed[3, 1, 0] == "@W"
    assert placed[1, 1, 1] == placed[5, 1, 1] == "@A:stairs[facing=north,half=top]"


def test_glass_outside_its_opening_is_refused_with_the_right_numbers():
    with pytest.raises(
        ValueError, match=r"recess=1 .* depth=1 .* use depth=2 or more, or a recess from 0 to 0"
    ):
        Build().window(rect(0, 0, 2, 2), "@GLASS", recess=1)


@pytest.mark.parametrize("mirror", [None, "x"])
def test_a_pair_of_doors_opens_from_the_middle(mirror):
    b = Build()
    b.door(0, 0, width=2)
    leaves = {p: split(v)[1] for p, v in turned(cells(b), 0, mirror).items()}
    assert len(leaves) == 4 and {d["facing"] for d in leaves.values()} == {"north"}
    left = min(x for x, _, _ in leaves)
    for (x, y, _), door in leaves.items():
        assert (door["hinge"], door["half"]) == ("left" if x == left else "right", ("lower", "upper")[y])


STOREYS = [
    (10, arch(3, 5, rise=2).shift(0, 2)),
    (9, arch(3, 6, rise=2).shift(0, 1)),
    (7, arch(1, 2).shift(0, 1)),
]


@pytest.mark.parametrize("bay", [6, 8, 11])
def test_a_facade_is_the_same_from_its_middle_for_any_width(bay):
    for width in range(1, 50):
        b = Build()
        row = b.facade(width, STOREYS, bay=bay)
        states = finished(b)
        flipped = {(x + width - 1, y, z): s for (x, y, z), s in turned(states, 0, "x").items()}
        assert looks(flipped) == looks(states), width
        assert row == sorted(width - 1 - x for x in row) and (row or width < 13)
        panes = {(x, y) for (x, y, z), v in cells(b).items() if z == 0 and v == "@GLASS:pane" and y > 19}
        assert {x for x, _ in panes} == set(row)


def test_facades_meet_round_the_corners_of_a_building():
    b = Build()
    for side in b.sides(-15, -15, 15, 15):
        b.facade(side.width, STOREYS, depth=2)
    states = finished(b)
    assert looks(states) == looks(turned(states, 90)) == looks(turned(states, 0, "x"))
    assert pieces(set(states)) == 1
    assert {(17, 25, z) for z in range(-17, 18)} <= set(states)  # the cornice closes round the corner


def test_a_facade_stays_plain_where_it_is_free():
    free = rect(10, 0, 20, 8)
    b = Build()
    row = b.facade(31, STOREYS, free=free, wrap=False)
    placed = cells(b)
    assert all(placed[x, y, 0] in ("@WALL", "@TRIM") for x, y in free.points().tolist())
    assert not [p for p in placed if p[2] > 0 and p[:2] in free] and row == [7, 15, 23]
    assert {x for x, _, _ in placed} == set(range(31))


@pytest.mark.parametrize(
    ("storeys", "options", "says"),
    [
        ([(8, arch(3, 5).shift(0, 2))], {"cornice": 1}, "goes from 2 to 6, .* room from 2 to 5, .* left: make the storey 9 high"),
        ([(8, arch(3, 5))], {}, "goes from 0 to 4, .* room from 2 to 4, .* shift the window up by 2 and make the storey 10 high"),
        ([(9, arch(5, 4).shift(0, 2))], {"bay": 6}, "bay=6 is too narrow: a window 5 wide .* need 8"),
        ([(9, arch(3, 4).shift(0, 2)), (9, arch(4, 4).shift(0, 2))], {}, "all widths odd, or all even"),
        ([(9, None)] * 2, {"wall": ["@A"]}, "2 storeys and 1 walls"),
    ],
)  # fmt: skip
def test_a_facade_says_what_does_not_fit(storeys, options, says):
    with pytest.raises(ValueError, match=says):
        Build().facade(30, storeys, **options)


def test_a_dormer_opens_into_the_roof():
    b = Build()
    b.roof(rect(-12, -20, 12, 0), 0, "@A")
    b.dormer(arch(3, 4, rise=2).shift(-1, 3))
    states = finished(b)
    assert pieces(set(states)) == 1 and looks(states) == looks(turned(states, 0, "x"))
    assert (0, 4, 0) in states and (0, 4, -1) not in states  # glass, and a room behind it


@pytest.mark.parametrize("wide", [1, 2, 3, 5])
def test_nothing_of_a_dormer_stands_above_its_ridge(wide):
    b = Build()
    b.dormer(rect(0, 0, wide - 1, 2))
    placed = cells(b)
    ridge = max(y for _, y, _ in placed)
    assert {v for (_, y, _), v in placed.items() if y == ridge} == {"@ROOF:slab[type=bottom]"}


@pytest.mark.parametrize("conifer", [False, True])
def test_trees_hold_together_and_keep_their_leaves(conifer):
    for height in (4, 7, 12, 20, 33):
        b = Build()
        b.tree(height, seed=-height, conifer=conifer)
        placed = cells(b)
        assert pieces(set(placed)) == 1 and max(y for _, y, _ in placed) in range(height - 2, height + 1)
        assert set(placed.values()) == {"@LEAVES[persistent=true]", "@TRUNK:pillar[axis=y]"}


def test_a_conifer_is_wide_at_its_foot_and_tapers_to_a_tip():
    for height in range(6, 34):
        b = Build()
        b.tree(height, conifer=True)
        leaves = [p for p, v in cells(b).items() if v.startswith("@LEAVES")]
        wide = [2 * max((x for x, y, _ in leaves if y == level), default=-1) + 1 for level in range(height)]
        skirts = [w for i, w in enumerate(wide[1:-1], 1) if w > wide[i - 1]]
        assert wide[-1] == 1 and wide[-2] == 3, (height, wide)
        assert skirts[0] == max(wide) >= max(5, height * 0.4), (height, wide)
        assert skirts == sorted(skirts, reverse=True), (height, wide)


def test_an_ellipsoid_says_what_it_takes():
    with pytest.raises(
        ValueError, match=r"the reach of an ellipsoid is one number or three numbers .*, not \(3, 4\)"
    ):
        ellipsoid((0, 0, 0), (3, 4))
    with pytest.raises(ValueError, match="the centre of an ellipsoid is three numbers"):
        ellipsoid(0, 3)


def test_steps_climb_away_from_you():
    b = Build()
    b.steps(1, 3, "@A", solid="@W")
    assert cells(b) == {
        **{(0, i, -i): "@A:stairs[facing=north,half=bottom]" for i in range(3)},
        **{(0, 0, -1): "@W", (0, 0, -2): "@W", (0, 1, -2): "@W"},
    }


@pytest.mark.parametrize("r", [2, 3, 5.5])
def test_spiral_has_every_step(r):
    b = Build()
    b.spiral(r, 0, 12, "@A", at=(r % 1, r % 1))
    heights = {y + (0.5 if "bottom" in v else 1) for (_, y, _), v in cells(b).items() if v != "minecraft:air"}
    assert heights == {h / 2 for h in range(1, 27)}


# values and parameters


def test_paints_are_fixed_and_follow_the_component():
    b = Build()
    for _ in b.around():
        with b.at(5, 0, 5):
            b.box((0, 0, 0), (9, 9, 0), mix({"@A": 3, "@B": 1}, seed=4))
    placed = cells(b)
    assert placed == turned(placed, 90) and 0.15 < list(placed.values()).count("@B") / len(placed) < 0.35
    b = Build()
    b.box((0, 0, 0), (9, 19, 9), blend(["@LOW", "@HIGH"], 0, 20))
    placed = cells(b)
    assert placed[3, 0, 3] == "@LOW" and sum(v == "@HIGH" for (_, y, _), v in placed.items() if y > 14) > 350
    with pytest.raises(ValueError, match="picked number 2"):
        b.box((0, 0, 0), (1, 1, 1), pattern(["@A", "@B"], lambda x, y, z: 2))


@pytest.mark.parametrize(
    ("value", "says"),
    [("Stone", "not a block value"), ("@wall", "not a block value"), ("@A:stairs[half=top]", "where it faces"), (5, "not a block value")],
)  # fmt: skip
def test_values_are_checked_where_they_are_written(value, says):
    with pytest.raises(ValueError, match=says):
        Build().set((0, 0, 0), value)


def test_limits_are_explained():
    b = Build(most_cells=1000)
    with pytest.raises(ValueError, match="more than 1,000 cells"):
        b.box((0, 0, 0), (99, 99, 99), "@A")
    with pytest.raises(ValueError, match="30000 blocks from the origin"):
        b.set((30001, 0, 0), "@A")
    with pytest.raises(ValueError, match="too big"):
        disc(10**6)
    with pytest.raises(ValueError, match="whole numbers"):
        b.set((0.5, 0, 0), "@A")
    with pytest.raises(ValueError, match="more than 1,000 blocks"):
        for i in range(30):
            b.box((0, i, 0), (9, i, 9), "@A")
        b.finish()


def test_made_up_names_are_stopped():
    b = Build()
    with pytest.raises(ValueError, match=r"'@A4096' is one value too many: .* at most 4,096"):
        for i in range(5000):
            b.set((i, 0, 0), f"@A{i}")


def test_overwriting_a_lot_costs_no_memory():
    b = Build(most_cells=1000)
    for i in range(100):
        b.box((0, 0, 0), (9, 9, 9), f"@A{i % 3}")
    assert b._pending <= 2000 and set(cells(b).values()) == {"@A0"}


def test_parameters():
    declared = {"n": param(3, 1, 9, "count"), "f": param(0.5, 0, 1, "part")}
    p = resolve(declared, {"n": 4.0})
    assert (p.n, p.f) == (4, 0.5) and isinstance(p.n, int)
    with pytest.raises(AttributeError, match="there are: n, f"):
        _ = p.radius
    with pytest.raises(ValueError, match="from 1 to 9"):
        param(12, 1, 9, "count")


def test_ellipse_and_stack():
    leaning = stack(0, 9, lambda y: ellipse(4, 2).shift(-(y // 3), 0))
    assert leaning.layer(9) == ellipse(4, 2).shift(-3, 0) and leaning.lo[0] == -7
