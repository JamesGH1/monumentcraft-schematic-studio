import json
from pathlib import Path

import numpy as np
import pytest

from studio.connect import affected, settle
from studio.grid import SectionMap, Table
from studio.states import Registry, parse

REG = Registry.load()
STEP = {"north": (0, 0, -1), "east": (1, 0, 0), "south": (0, 0, 1), "west": (-1, 0, 0), "above": (0, 1, 0)}


def settled(cells: dict[tuple[int, int, int], str]) -> dict[tuple[int, int, int], dict[str, str]]:
    """Final properties of a few cells given in short forms."""
    raw, values, states = SectionMap(), Table("-"), Table()
    pos = np.array(list(cells), np.int32)
    raw.set_many(pos, values.ids(REG.normal_value(v) for v in cells.values()))
    done = SectionMap(settle(raw, values, states))
    return {cell: parse(states[done.get(*cell)])[1] for cell in cells}


# "me | where: neighbour, ... | what must come out"; a side left out of the last column must not be joined
JOINS = """
~oak_fence          | north: ~oak_fence, east: ~spruce_fence                          | north east
~oak_fence          | north: ~nether_brick_fence, east: ~cobblestone_wall             |
~nether_brick_fence | north: ~nether_brick_fence, east: ~oak_fence, south: stone      | north south
~oak_fence          | north: ~glass_pane, east: ~iron_bars, south: glass              | south
~oak_fence          | north: ~oak_fence_gate[facing=east], east: ~oak_fence_gate[facing=east] | north
~oak_fence          | west: ~oak_fence_gate[facing=north,open=true]                   | west
~oak_fence          | north: oak_leaves, east: carved_pumpkin, south: melon, west: barrier |
~oak_fence          | north: shulker_box, east: jack_o_lantern, south: pumpkin, west: air |
~oak_fence          | north: oak_slab[type=double], east: oak_slab, south: oak_slab[type=top] | north
~oak_fence          | north: ~oak_stairs[facing=north], east: ~oak_stairs[facing=north] |
~oak_fence          | south: ~oak_stairs[facing=north], west: ~oak_stairs[facing=east] | south west
~oak_fence          | north: oak_stairs[facing=west,shape=inner_left], west: oak_stairs[facing=east,shape=outer_left] | north
~oak_fence          | north: oak_trapdoor[facing=north,open=true], east: oak_door[facing=west] | north
~oak_fence          | north: oak_trapdoor[facing=south,open=true], east: oak_door[facing=east] | east
~oak_fence          | north: white_carpet, east: torch, south: oak_sign, west: chest  |
~oak_fence          | north: snow[layers=8], east: snow[layers=7], west: create:shaft | north
~glass_pane         | north: ~iron_bars, east: ~cobblestone_wall, south: stone        | north east south
~glass_pane         | north: ~oak_fence_gate[facing=east], west: ~oak_fence, south: oak_leaves |
~copper_bars        | north: ~white_stained_glass_pane, east: tinted_glass            | north east
~cobblestone_wall   | north: ~glass_pane, east: ~brick_wall, south: ~oak_fence        | north east
~cobblestone_wall   | north: ~oak_fence_gate[facing=west], east: ~oak_fence_gate[facing=west] | north
~cobblestone_wall   | north: stone, east: birch_leaves, west: white_shulker_box       | north
"""


@pytest.mark.parametrize("line", JOINS.strip().splitlines())
def test_what_joins_what(line):
    me, around, joined = (part.strip() for part in line.split("|"))
    cells = {(0, 0, 0): me}
    for place in around.split(", "):
        side, value = place.split(": ")
        cells[STEP[side]] = value
    props = settled(cells)[0, 0, 0]
    assert {side for side in STEP if props.get(side) not in ("false", "none", None)} == set(joined.split())


WALLS = """
nothing around                | -                        | -               | post
one side                      | north                    | -               | post north=low
a straight run                | north south              | -               | north=low south=low
a corner                      | north east               | -               | post north=low east=low
a crossing                    | north east south west    | -               | north=low east=low south=low west=low
a run under a full block      | north south              | stone           | north=tall south=tall
a crossing under a full block | north east south west    | stone           | north=tall east=tall south=tall west=tall
an end under a full block     | north                    | stone           | post north=tall
a run under a bottom slab     | north south              | oak_slab        | north=tall south=tall
a run under a top slab        | north south              | oak_slab[type=top] | north=low south=low
a run under a carpet          | north south              | white_carpet    | north=tall south=tall
a run under a torch           | north south              | torch           | post north=low south=low
a run under a sign            | north south              | oak_sign        | post north=low south=low
a run under a lantern         | north south              | lantern         | post north=low south=low
a run under a hanging lantern | north south              | lantern[hanging=true] | north=low south=low
a run under a fence post      | north south              | ~oak_fence      | post north=low south=low
a run under a lone wall       | north south              | ~stone_brick_wall | post north=low south=low
a run under stairs            | north south              | ~oak_stairs     | north=tall south=tall
a run under top stairs        | north south              | ~oak_stairs[facing=north,half=top] | north=low south=low
a run under a mod block       | north south              | create:shaft    | north=low south=low
"""


@pytest.mark.parametrize("line", WALLS.strip().splitlines(), ids=lambda line: line.split("|")[0].strip())
def test_wall_posts_and_heights(line):
    _, sides, above, want = (part.strip() for part in line.split("|"))
    cells = {(0, 0, 0): "~cobblestone_wall"} | {STEP[s]: "stone" for s in sides.split() if s != "-"}
    if above != "-":
        cells[STEP["above"]] = above
    props = settled(cells)[0, 0, 0]
    got = {f"{side}={props[side]}" for side in STEP if props.get(side, "none") != "none"}
    assert got | ({"post"} if props["up"] == "true" else set()) == set(want.split())


def test_a_post_reaches_down_through_a_stack_of_walls():
    """Sections 0 to 3: a run of wall 60 high, with a lone post on top at one place."""
    cells = {(x, y, 0): "~cobblestone_wall" for x in range(5) for y in range(60)}
    plain = settled(cells)
    assert (
        plain[2, 0, 0]["up"] == "false"
        and plain[2, 0, 0]["east"] == "tall"
        and plain[2, 59, 0]["east"] == "low"
    )
    topped = settled(cells | {(2, 60, 0): "torch"})
    assert all(topped[2, y, 0]["up"] == "true" for y in range(60))
    assert topped[1, 0, 0]["up"] == "false"


STAIRS = """
nothing around                     | -                         | straight
the back meets stairs facing west  | north: facing=west        | outer_left
the back meets stairs facing east  | north: facing=east        | outer_right
the front meets stairs facing west | south: facing=west        | inner_left
the front meets stairs facing east | south: facing=east        | inner_right
other half                         | north: facing=west,half=top | straight
same way                           | north: facing=north       | straight
the back wins over the front       | north: facing=west; south: facing=east | outer_left
a row stays straight (outer)       | north: facing=west; east: facing=north | straight
a row stays straight (inner)       | south: facing=west; west: facing=north | straight
a row on the other side does not   | north: facing=west; west: facing=north | outer_left
"""


@pytest.mark.parametrize("line", STAIRS.strip().splitlines(), ids=lambda line: line.split("|")[0].strip())
def test_stair_corners(line):
    _, around, shape = (part.strip() for part in line.split("|"))
    cells = {(0, 0, 0): "~oak_stairs[facing=north]"}
    for place in around.split("; ") if around != "-" else ():
        side, props = place.split(": ")
        cells[STEP[side]] = f"~stone_stairs[{props}]"
    assert settled(cells)[0, 0, 0]["shape"] == shape


def test_a_fence_sees_the_corner_its_neighbour_becomes():
    """The stairs only have a solid face to the fence because of the stairs beyond them."""
    corner = {(0, 0, 0): "~oak_fence", (1, 0, 0): "~oak_stairs[facing=north]"}
    assert settled(corner)[0, 0, 0]["east"] == "false"
    assert settled(corner | {(1, 0, 1): "~oak_stairs[facing=west]"})[0, 0, 0]["east"] == "true"


def test_gates_sink_between_walls():
    gate, wall = "~oak_fence_gate[facing=north]", "~cobblestone_wall"
    assert settled({(0, 0, 0): gate, (1, 0, 0): wall})[0, 0, 0]["in_wall"] == "true"
    assert settled({(0, 0, 0): gate, (0, 0, 1): wall})[0, 0, 0]["in_wall"] == "false"


def test_exact_states_are_never_touched():
    odd = "oak_fence[north=true]"
    assert settled({(0, 0, 0): odd, (1, 0, 0): "~oak_fence"})[0, 0, 0]["north"] == "true"


def test_builds_settled_by_minecraft_itself():
    """Random builds that Mojang's own update code settled (data/BlockFacts.java makes the file)."""
    checked = 0
    for build in json.loads((Path(__file__).parent / "data/settled_builds.json").read_text()):
        sx, sy, sz = build["size"]
        at = (-3, 13, 14)  # across section borders
        values, states = Table("-"), Table()
        ids = values.ids(build["names"])
        raw, want = (np.array(build[k]).reshape(sy, sz, sx) for k in ("raw", "settled"))
        done = SectionMap(settle(SectionMap.from_dense(ids[raw], at), values, states))
        got = done.dense(at, (at[0] + sx - 1, at[1] + sy - 1, at[2] + sz - 1))
        for cell in np.argwhere(raw):
            assert (states[got[tuple(cell)]]) == build["names"][want[tuple(cell)]], f"at {cell[[2, 0, 1]]}"
            checked += 1
    assert checked > 1000


@pytest.fixture
def busy():
    """A dense random mix of everything that joins, five sections high."""
    rng = np.random.default_rng(3)
    values = Table("-")
    kinds = ["~oak_fence", "~glass_pane", "~oak_fence_gate[facing=east]", "stone", "oak_leaves", "torch"]
    kinds += [
        f"~oak_stairs[facing={f},half={h}]" for f in ("north", "east", "west") for h in ("top", "bottom")
    ]
    ids = values.ids(REG.normal_value(v) for v in kinds + ["~cobblestone_wall"] * 12)
    cells = np.where(rng.random((80, 40, 40)) < 0.8, ids[rng.integers(0, len(ids), (80, 40, 40))], 0)
    cells[:, 10:14, 10:30] = ids[-1]  # walls standing on walls the whole way up
    return SectionMap.from_dense(cells.astype(np.uint16), (-20, -7, 3)), values, ids, rng


def test_a_section_alone_equals_the_same_section_from_everything(busy):
    raw, values, _, rng = busy
    states = Table()
    everything = settle(raw, values, states)
    keys = list(raw.sections)
    for _ in range(12):
        some = [keys[i] for i in rng.choice(len(keys), rng.integers(1, 4), replace=False)]
        part = settle(raw, values, states, some)
        assert part.keys() == set(some)
        assert all(np.array_equal(part[k], everything[k]) for k in some)


def test_redoing_the_affected_sections_is_enough(busy):
    raw, values, ids, rng = busy
    states = Table()
    before = settle(raw, values, states)
    for _ in range(10):
        x, y, z = rng.integers((-20, -7, 3), (20, 73, 43))
        if rng.random() < 0.5:
            x, z = rng.integers(-10, 10), rng.integers(13, 17)  # inside the tall walls
        n = int(rng.integers(1, 20))
        box = np.stack(np.meshgrid(range(x, x + 2), range(y, y + n), [z], indexing="ij"), -1).reshape(-1, 3)
        changed = raw.set_many(box.astype(np.int32), int(rng.choice([0, *ids])))
        redo = affected(raw, values, changed)
        after = before | settle(raw, values, states, redo)
        full = settle(raw, values, states)
        assert changed <= redo
        assert all(np.array_equal(after[k], full.get(k, np.zeros(4096))) for k in after)
        before = after


def test_a_change_far_from_anything_that_joins_affects_only_itself():
    values = Table("-")
    ids = values.ids(["minecraft:stone", "~minecraft:oak_fence[waterlogged=false]"])
    raw = SectionMap.from_dense(np.full((16, 48, 48), ids[0]), (0, 0, 0))
    assert affected(raw, values, {(1, 0, 1)}) == {(1, 0, 1)}
    raw.set_many(np.array([[13, 0, 20]], np.int32), int(ids[1]))
    assert affected(raw, values, {(1, 0, 1)}) == {(1, 0, 1)}
    raw.set_many(np.array([[14, 0, 20]], np.int32), int(ids[1]))  # two cells from the border
    assert affected(raw, values, {(1, 0, 1)}) == {(1, 0, 1), (0, 0, 1)}
