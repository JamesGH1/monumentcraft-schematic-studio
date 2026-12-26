"""The ready-made generators, run as the studio runs them, and the examples in the guide."""

import json
import re
from collections import Counter

import numpy as np
import pytest
from test_gen import looks

from studio import sandbox
from studio.connect import settle
from studio.grid import SectionMap, Table
from studio.states import Registry
from studio.transform import turn, turn_positions

pytestmark = pytest.mark.sandbox
LIBRARY = sandbox.HERE / "library"
NAMES = sorted(p.stem for p in LIBRARY.glob("*.py"))
EXAMPLES = re.findall(r"```python\n(.*?)```", (sandbox.LIBRARY / "GUIDE.md").read_text(), re.S)
PLAIN = {
    **{"block": "stone_bricks", "stairs": "stone_brick_stairs", "slab": "stone_brick_slab"},
    **{"pane": "glass_pane", "pillar": "oak_log", "door": "oak_door"},
}


def palette(name: str) -> dict[str, dict[str, str]]:
    return json.loads((LIBRARY / "palettes" / f"{name}.json").read_text())


def make(name: str, **params) -> sandbox.GenResult:
    return sandbox.run((LIBRARY / f"{name}.py").read_text(), params)


def finished(result: sandbox.GenResult, materials: dict[str, dict[str, str]]) -> tuple[SectionMap, Table]:
    """The exact blocks the game would show."""
    registry, values, states, raw = Registry.load(), Table("-"), Table(), SectionMap()
    named = [registry.normal_value(v) for v in result.values]
    ids = values.ids(registry.resolve_role(v, materials) if v[0] == "@" else v for v in named)
    raw.set_many(result.pos, ids[result.idx])
    return SectionMap(settle(raw, values, states)), states


def box(result: sandbox.GenResult) -> tuple[list[int], list[int]]:
    return result.pos.min(axis=0).tolist(), result.pos.max(axis=0).tolist()


def pieces(blocks: SectionMap) -> int:
    """How many groups of blocks that touch face to face."""
    left = {tuple(p) for p in blocks.cells()[0].tolist()}
    count = 0
    while left:
        count, queue = count + 1, [left.pop()]
        while queue:
            x, y, z = queue.pop()
            for q in (
                (x + 1, y, z),
                (x - 1, y, z),
                (x, y + 1, z),
                (x, y - 1, z),
                (x, y, z + 1),
                (x, y, z - 1),
            ):
                if q in left:
                    left.remove(q)
                    queue.append(q)
    return count


@pytest.mark.parametrize("name", NAMES)
def test_every_generator_with_its_palette(name):
    result = make(name)
    assert all(v.startswith("@") or v == "minecraft:air" for v in result.values), "roles only"
    blocks, states = finished(result, palette(name))  # raises when a role, a kind or a block does not exist
    assert pieces(blocks) == 1 and result.marks
    used = {v[1:].split("[")[0].split(":")[0] for v in result.values if v[0] == "@"}
    assert used <= palette(name).keys()
    assert all(Registry.load().canonical(s) == s for s in states.names)


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("end", ["low", "high"])
def test_every_parameter_at_its_ends(name, end):
    code = (LIBRARY / f"{name}.py").read_text()
    for parameter, spec in sandbox.describe(code).items():
        value = spec.get(end, not spec["default"])
        if (name, parameter, end) != (
            "liner",
            "scale",
            "high",
        ):  # takes two seconds; the ship's own test covers size
            assert len(make(name, **{parameter: value}).pos), parameter


def test_void_platform_is_the_same_after_a_quarter_turn():
    result = make("void_platform")
    assert box(result)[0][::2] == [-100, -100] and box(result)[1][::2] == [100, 100]
    blocks, states = finished(result, palette("void_platform"))
    pos, ids = blocks.cells()
    for rotate in (90, 180):
        moved = [states.find(turn(s, rotate)) for s in states.names]
        assert None not in moved
        there = blocks.get_many(turn_positions(pos, rotate).astype(np.int32))
        assert np.array_equal(there, np.array(moved, np.uint16)[ids])


def test_void_platform_ring_is_apart_from_the_deck_except_at_the_bridges():
    """An early version had its ring grown into the deck on the diagonals."""
    result = make("void_platform")
    walk = {(x, z) for x, y, z in result.pos.tolist() if y == 0}
    for along in range(12, 90, 7):  # rays between the eight bridges: deck, 7 blocks of air, ring
        ray = [(d, round(d * along / 100)) in walk for d in range(30, 101)]
        gaps = "".join(".#"[v] for v in ray).strip(".")
        if along not in (89, 96):
            assert re.fullmatch(r"#+\.{4,9}#+", gaps), (along, gaps)


@pytest.mark.parametrize(
    ("name", "but_for"), [("hall", {"HAND", "DOOR"}), ("terminal", {"HAND", "BALLAST", "BALLAST_DARK"})]
)
def test_both_halves_of_a_building_are_alike(name, but_for):
    """All but the hands of its clock, a single door, and gravel."""
    result = make(name)
    odd = [v[1:].split("[")[0].split(":")[0] in but_for for v in result.values]
    ignored = {
        (side * x, y, z) for x, y, z in result.pos[np.array(odd)[result.idx]].tolist() for side in (1, -1)
    }
    blocks, states = finished(result, palette(name))
    pos, ids = blocks.cells()
    placed = [(tuple(p), states[i]) for p, i in zip(pos.tolist(), ids.tolist(), strict=True)]
    here = looks(dict(placed))
    there = looks({(-x, y, z): turn(state, 0, "x") for (x, y, z), state in placed})
    assert len(here) > 15_000 and len(ignored) < 5_000
    assert {p for p in here.keys() | there.keys() if here.get(p) != there.get(p)} <= ignored


def test_liner_has_the_real_ships_measures():
    result = make("liner")
    (x0, y0, z0), (x1, y1, z1) = box(result)
    assert x1 - x0 + 1 == 269 and z1 - z0 + 1 in (28, 29) and y0 == 0 and y1 + 1 == 62
    assert result.marks["funnel_1"][4] + 1 == 53
    blocks, _ = finished(result, palette("liner"))
    pos = {tuple(p) for p in blocks.cells()[0].tolist()}
    hull = {(x, y, z) for x, y, z in pos if y < 20}
    assert hull == {(x, y, -z) for x, y, z in hull}


def test_a_million_blocks_in_three_seconds():
    result = make("liner", scale=2.0, solid=True)
    assert len(result.pos) > 1_300_000 and result.seconds < 3


def test_too_many_blocks_is_a_clean_error():
    with pytest.raises(sandbox.GeneratorError, match="more than 8,000,000 blocks"):
        make("liner", scale=4.0, solid=True)


@pytest.mark.parametrize("code", EXAMPLES)
def test_examples_in_the_guide(code):
    result = sandbox.run(code, {})
    roles = Counter(v[1:].split("[")[0].split(":")[0] for v in result.values if v[0] == "@")
    blocks, _ = finished(result, dict.fromkeys(roles, PLAIN))
    assert pieces(blocks) == 1 and blocks.count() > 1000


def test_the_guide_names_everything():
    from studio import gen
    from studio.gen.build import Build

    guide = (sandbox.LIBRARY / "GUIDE.md").read_text()
    assert len(EXAMPLES) == 2
    helpers = [n for n in gen.__all__ if n[0].islower()]
    methods = [f"b.{n}" for n in dir(Build) if n[0] != "_" and n != "finish"]
    assert [n for n in helpers + methods if n not in guide] == []
    assert len(guide) < 7000
