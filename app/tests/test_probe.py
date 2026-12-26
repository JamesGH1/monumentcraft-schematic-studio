import numpy as np
import pytest

from studio import probe
from studio.grid import SectionMap, Table
from studio.states import StateError


def build(cells: dict[tuple[int, int, int], str]) -> tuple[SectionMap, Table]:
    table, grid = Table(), SectionMap()
    grid.set_many(np.array(list(cells), np.int32), table.ids(cells.values()))
    return grid, table


def block(low, high, state="minecraft:stone"):
    axes = [range(a, b + 1) for a, b in zip(low, high, strict=True)]
    return {(x, y, z): state for x in axes[0] for y in axes[1] for z in axes[2]}


STAIRS = "minecraft:oak_stairs[facing={},half=bottom,shape={},waterlogged=false]"


def test_size_and_levels():
    grid, table = build(block((-20, 5, 3), (-1, 7, 12)) | block((-20, 8, 3), (-20, 8, 3), "minecraft:dirt"))
    found = probe.measure(grid, table)
    assert found["blocks"] == 601 and found["box"] == [-20, 5, 3, -1, 8, 12]
    assert found["levels"] == {"5..7": 200, "8": 1}


def test_a_box_measures_only_what_is_in_it():
    grid, table = build(block((0, 0, 0), (40, 3, 3)))
    assert probe.measure(grid, table, (10, 1, 1, 19, 90, 2))["box"] == [10, 1, 1, 19, 3, 2]
    assert probe.measure(grid, table, (100, 0, 0, 120, 9, 9)) == {"blocks": 0}
    assert probe.measure(SectionMap(), Table()) == {"blocks": 0}


def test_symmetry_turns_the_blocks_too():
    pair = {(0, 0, 0): STAIRS.format("east", "outer_left"), (5, 0, 0): STAIRS.format("west", "outer_right")}
    found = probe.measure(*build(block((1, 0, 0), (4, 0, 0)) | pair))["symmetry"]
    assert found["x"] == {"middle": 2.5, "matching": 1.0}

    wrong = {(0, 0, 0): STAIRS.format("east", "straight"), (5, 0, 0): STAIRS.format("east", "straight")}
    found = probe.measure(*build(block((1, 0, 0), (4, 0, 0)) | wrong))["symmetry"]["x"]
    assert found["matching"] == pytest.approx(4 / 6, abs=1e-4)
    assert [m["at"] for m in found["mismatches"]] == [[0, 0, 0], [5, 0, 0]]
    east, west = (STAIRS.format(side, "straight") for side in ("east", "west"))
    assert found["mismatches"][0] | {"at": 0} == {"at": 0, "is": east, "should_be": west}


def test_a_corner_of_stairs_has_two_names_and_one_shape():
    """`east,outer_right` is the same quarter as `south,outer_left`; the mirror image may come with either."""
    for corner in ("outer", "inner"):
        pair = {
            (0, 0, 0): STAIRS.format("east", f"{corner}_right"),
            (5, 0, 0): STAIRS.format("south", f"{corner}_right"),
        }
        assert probe.measure(*build(pair))["symmetry"]["x"]["matching"] == 1.0
    pair[5, 0, 0] = STAIRS.format("south", "inner_left")
    found = probe.measure(*build(pair | block((2, 0, 1), (3, 0, 1))))["symmetry"]["x"]
    assert (found["different"], found["box"]) == (2, [0, 0, 0, 5, 0, 0])


def test_what_is_too_big_to_measure_is_refused_not_tried():
    grid, table = build(block((0, 0, 0), (0, 0, 0)) | block((1500, 200, 1500), (1500, 200, 1500)))
    with pytest.raises(ValueError, match="1501 x 201 x 1501 is too much to measure at once"):
        probe.measure(grid, table)
    assert probe.measure(grid, table, (0, 0, 0, 1000, 200, 200))["blocks"] == 1


def test_pieces_touch_by_sides_only():
    cells = block((0, 0, 0), (9, 0, 9)) | block((10, 1, 0), (11, 1, 0)) | block((0, 1, 9), (0, 30, 9))
    cells |= block((3, 20, 3), (3, 20, 5), "minecraft:lantern[hanging=false,waterlogged=false]")
    pieces = probe.measure(*build(cells))["pieces"]
    assert pieces["count"] == 3 and pieces["biggest"] == 130
    assert [(p["blocks"], p["box"]) for p in pieces["others"]] == [
        (3, [3, 20, 3, 3, 20, 5]),
        (2, [10, 1, 0, 11, 1, 0]),
    ]
    assert pieces["others"][0]["one_block"].startswith("minecraft:lantern")


def test_a_line_that_ends_at_the_edge_does_not_touch_the_next_line():
    cells = {(3, 0, 0): "minecraft:stone", (0, 0, 1): "minecraft:stone", (3, 1, 1): "minecraft:stone"}
    assert probe.measure(*build(cells))["pieces"]["count"] == 3


def test_pieces_match_a_plain_flood_fill():
    rng = np.random.default_rng(3)
    cells = {tuple(map(int, p)): "minecraft:stone" for p in np.argwhere(rng.random((24, 20, 22)) < 0.3)}
    left, sizes = set(cells), []
    while left:
        queue, size = [left.pop()], 0
        while queue:
            x, y, z = queue.pop()
            size += 1
            for step in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
                beside = (x + step[0], y + step[1], z + step[2])
                if beside in left:
                    left.remove(beside)
                    queue.append(beside)
        sizes.append(size)
    pieces = probe.measure(*build(cells))["pieces"]
    assert (pieces["count"], pieces["biggest"]) == (len(sizes), max(sizes))


def test_profile_groups_equal_slices():
    hull = block((0, 0, 4), (2, 3, 6)) | block((3, 0, 2), (9, 5, 8)) | block((12, 0, 5), (12, 0, 5))
    grid, _ = build(hull)
    # from and to in x, lowest and highest y, lowest and highest z
    assert probe.profile(grid, "x") == [[0, 2, 0, 3, 4, 6], [3, 9, 0, 5, 2, 8], [12, 12, 0, 0, 5, 5]]
    assert probe.profile(grid, "y") == [[0, 0, 0, 12, 2, 8], [1, 3, 0, 9, 2, 8], [4, 5, 3, 9, 2, 8]]
    assert probe.profile(grid, "z")[0] == [2, 3, 3, 9, 0, 5]


def test_find_by_id_and_by_some_properties():
    cells = {(x, 9 - x, 0): STAIRS.format("north" if x % 2 else "south", "straight") for x in range(8)}
    grid, table = build(cells | {(0, 0, 0): "minecraft:stone"})
    found = probe.find(grid, table, "oak_stairs", limit=2)
    assert found == {"count": 8, "positions": [[7, 2, 0], [6, 3, 0]], "box": [0, 2, 0, 7, 9, 0]}
    assert probe.find(grid, table, "minecraft:oak_stairs[facing=north]")["count"] == 4
    assert probe.find(grid, table, "dirt") == {"count": 0, "positions": []}
    with pytest.raises(StateError):
        probe.find(grid, table, "oak_stair")
