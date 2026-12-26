"""From a design to its blocks, small and at full size. The big ones print what they measured."""

import time

import numpy as np
import pytest
from engine import DIRT, GENERATORS, PALETTE, STONE, at, box, cells, new_design, put, reopened, result

from studio import litematic, nbt
from studio.design import DesignError
from studio.nbt import Double, Int, List
from studio.proposal import Proposal


@pytest.fixture
def design(tmp_path):
    return new_design(tmp_path)


def as_text(session):
    """The final blocks, in a form that doesn't depend on ids or on the order of sections."""
    pos, ids = session.blocks.cells()
    names = np.array(session.states.names)
    order = np.lexsort(pos.T)
    return pos[order].tolist(), names[ids[order]].tolist()


def test_layers_stack_and_air_carves(design):
    design.submit(
        "james",
        "stack",
        [
            put("floor", params={"width": 6, "depth": 6}),
            put("rug", params={"width": 2, "depth": 2, "value": "minecraft:red_wool"}, at=[1, 0, 1]),
            put("hole", params={"width": 1, "depth": 1, "value": "minecraft:air"}, at=[2, 0, 2]),
            cells((5, 0, 5, STONE)),
        ],
    )
    assert [at(design, *p) for p in ((0, 0, 0), (1, 0, 1), (2, 0, 2), (5, 0, 5))] == [
        "quartz_block",
        "red_wool",
        "air",
        "stone",
    ]
    design.submit("james", "floor on top", [{"op": "part_order", "ids": ["rug", "hole", "floor"]}])
    assert at(design, 1, 0, 1) == at(design, 2, 0, 2) == "quartz_block"
    assert at(design, 5, 0, 5) == "stone"


def test_a_part_turns_with_its_blocks_and_marks(design):
    def corner():
        """An L: three stairs going east from the origin, one stone south of it."""
        pos = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0], [0, 0, 1]])
        return result(pos, ["@FLOOR:stairs[facing=east]", STONE], np.array([0, 0, 0, 1]))

    GENERATORS["corner"] = corner
    ops = [{"op": "generator_put", "name": "corner", "code": "corner"}]
    ops.append({"op": "part_put", "id": "l", "generator": "corner", "at": [20, 3, -7], "rotate": 90})
    design.submit("james", "L", ops)
    # clockwise from above: east becomes south, south becomes west
    assert at(design, 20, 3, -5).startswith("quartz_stairs[facing=south")
    assert at(design, 19, 3, -7) == "stone"
    assert design.blocks.count() == 4
    assert design.model.placed["l"].marks["corner"] == [19, 3, -7, 20, 3, -6]


def test_a_parts_own_palette_lies_over_the_designs(design):
    wood = {"FLOOR": {"block": "minecraft:oak_planks"}}
    design.submit(
        "james",
        "two floors",
        [
            {"op": "palette_put", "name": "wood", "roles": wood},
            put("a"),
            put("b", at=[0, 5, 0], palette="wood"),
        ],
    )
    assert (at(design, 0, 0, 0), at(design, 0, 5, 0)) == ("quartz_block", "oak_planks")
    design.submit(
        "james", "gold", [{"op": "palette_put", "name": "main", "roles": {"FLOOR": {"block": "gold_block"}}}]
    )
    assert (at(design, 0, 0, 0), at(design, 0, 5, 0)) == ("gold_block", "oak_planks")


def test_an_imported_file_is_a_part_like_any_other(design, tmp_path):
    design.submit(
        "james", "corner", [put("a", params={"width": 3, "depth": 2}), cells((2, 1, 1, "~oak_fence"))]
    )
    file = tmp_path / "corner.litematic"
    litematic.write(file, design.blocks, design.states, name="corner", author="test")
    where = design.check_import("corner", file.read_bytes()).source
    design.submit(
        "james",
        "import",
        [{"op": "part_put", "id": "copy", "import": where, "at": [50, 0, 0], "rotate": 180}],
    )
    assert design.blocks.count() == 14
    assert at(design, 50, 0, 0) == at(design, 48, 0, -1) == "quartz_block"
    assert at(design, 48, 1, -1).startswith("oak_fence[")
    assert as_text(reopened(design)) == as_text(design)
    with pytest.raises(DesignError, match="choose a new name"):
        design.check_import("corner", b"something else")


def with_a_chest(tmp_path, design) -> bytes:
    """A file with a chest and what is in it, two armour stands, and a block that has another name now."""
    path = tmp_path / "chest.litematic"
    chest = {"id": "minecraft:chest", "x": Int(0), "y": Int(0), "z": Int(0)}
    stand = {"id": "minecraft:armor_stand", "Pos": List(map(Double, (0.5, 0.0, 0.5)))}
    design.submit("james", "chest", [cells((0, 0, 0, "minecraft:chest"), (1, 0, 0, STONE))])
    written = {"name": "chest", "author": "t", "block_entities": [chest], "entities": [stand, stand]}
    litematic.write(path, design.blocks, design.states, **written)
    root = nbt.load(path.read_bytes())
    palette = root["Regions"]["chest"]["BlockStatePalette"]
    next(entry for entry in palette if entry["Name"] == STONE)["Name"] = "minecraft:grass"
    design.undo("james")
    return nbt.dump(root)


def test_an_import_says_what_it_leaves_out_and_lands_with_its_part_only(design, tmp_path):
    data = with_a_chest(tmp_path, design)
    check = design.check_import("chest", data)
    gone, besides = check.warnings
    assert check.box == (0, 0, 0, 0, 0, 0)
    assert gone.startswith("1 block left out") and "minecraft:grass" in gone
    assert besides == (
        "left out: 1 block entity (chest contents, sign texts) and 2 entities (item frames, armour stands)"
    )
    part = {"op": "part_put", "id": "chest", "import": check.source}
    imports = design.store.path / "imports"
    design.submit("james", "limit", [{"op": "settings", "ai_limit": 0}])
    design.reject(design.submit("ai:x", "a chest", [part]).id, "james", "no")
    design.save_point()
    with pytest.raises(DesignError, match="bad"):
        design.check_import("bad", b"no litematic at all")
    design.store.flush()
    assert not imports.exists() or not list(imports.iterdir())

    design.tell("ai:x")
    design.submit("ai:x", "a chest", [part])
    design = reopened(design)  # the file waits as long as the suggestion does
    design.accept(design.proposal.id, 1, "james")
    assert (imports / "chest.litematic").read_bytes() == data
    assert at(reopened(design), 0, 0, 0).startswith("chest[")
    # what was looked at but never used is forgotten
    design.check_import("chest2", data)
    again = reopened(design)
    with pytest.raises(DesignError, match=r"imports/chest2\.litematic is missing"):
        again.submit("james", "late", [part | {"import": "imports/chest2.litematic"}])


def test_a_repaired_reader_reads_old_imports_again(design, tmp_path, monkeypatch):
    check = design.check_import("chest", with_a_chest(tmp_path, design))
    design.submit("james", "chest", [{"op": "part_put", "id": "chest", "import": check.source}])
    known = litematic._known_state

    def repaired(text):
        return known(text.replace("minecraft:grass", "minecraft:short_grass"))

    monkeypatch.setattr(litematic, "_known_state", repaired)
    assert at(reopened(design), 1, 0, 0) == "air"  # the same reader: from the cache
    monkeypatch.setattr("studio.compose.reader_hash", lambda: "another")
    assert at(reopened(design), 1, 0, 0) == "short_grass"


def test_a_generator_may_not_fill_the_table_of_values(design, monkeypatch):
    names = [f"mod:block_{i}" for i in range(5000)]
    pos = np.stack([np.arange(5000), np.zeros(5000), np.zeros(5000)], axis=1)
    monkeypatch.setitem(GENERATORS, "box", lambda: result(pos, names, np.arange(5000)))
    size = len(design.composer.source)
    with pytest.raises(DesignError, match="uses 5,000 different values; 4,096 is the most"):
        design.submit("james", "names", [put("floor")])
    assert len(design.composer.source) == size


def test_generator_output_is_cached_and_a_damaged_cache_is_not_trusted(design, monkeypatch):
    runs = []
    monkeypatch.setitem(GENERATORS, "box", lambda **p: runs.append(p) or box(**p))
    design.submit("james", "floor", [put("floor")])
    assert len(runs) == 1
    reopened(design)
    assert len(runs) == 1
    (entry,) = design.store.cache.glob("*.npz")
    data = bytearray(entry.read_bytes())
    data[len(data) // 2] ^= 0xFF
    entry.write_bytes(data)
    again = reopened(design)
    assert len(runs) == 2 and as_text(again) == as_text(design)


def test_incremental_equals_from_scratch(design):
    """Random edits of every kind, with fences and stairs that react to their neighbours across sections."""
    rng = np.random.default_rng(11)
    values = [
        STONE,
        "minecraft:air",
        "~minecraft:oak_fence",
        "~minecraft:oak_stairs[facing=east,half=bottom]",
    ]
    values += ["~minecraft:cobblestone_wall", "@FLOOR", "@FLOOR:stairs[facing=north]", DIRT]

    def spot():
        return rng.integers(-20, 36, 3).tolist()

    def random_box():
        a = rng.integers(-20, 30, 3)
        return [*a.tolist(), *(a + rng.integers(0, 14, 3)).tolist()]

    def random_op():
        kind = rng.integers(0, 9)
        value = str(rng.choice(values))
        if kind <= 1:
            return cells(*((*spot(), str(rng.choice(values))) for _ in range(40)))
        if kind == 2:
            where = str(rng.choice(["all", "air", "solid", "walls", "shell"]))
            return {"op": "fill", "box": random_box(), "value": value, "where": where}
        if kind == 3:
            return {"op": "replace", "from": ["stone", "oak_stairs", "quartz_block"], "to": "dirt"}
        if kind == 4:
            return {"op": "clear_edits", "box": random_box()}
        if kind == 5:
            block = str(rng.choice(["quartz_block", "gold_block", "oak_planks"]))
            return {
                "op": "palette_put",
                "name": "main",
                "roles": {"FLOOR": PALETTE["FLOOR"] | {"block": block}},
            }
        if kind == 6 and len(design.design.parts) > 1:
            return {"op": "part_order", "ids": rng.permutation(design.design.settings.order).tolist()}
        size = {k: int(rng.integers(1, 25)) for k in ("width", "height", "depth")}
        turned = {"rotate": int(rng.integers(0, 4)) * 90, "mirror": [None, "x", "z"][rng.integers(0, 3)]}
        return put(f"p{rng.integers(0, 3)}", params=size | {"value": value}, at=spot(), **turned)

    for step in range(120):
        actor = str(rng.choice(["james", "ai:a"], p=[0.9, 0.1]))  # an AI's change makes two commits
        if step % 4 == 3:
            step_back = design.undo if rng.random() < 0.6 else design.redo
            try:
                step_back("james")
            except ValueError as e:
                assert "nothing to" in str(e)
        else:
            asked = design.submit(actor, "random", [random_op()])
            if isinstance(asked, Proposal):
                design.accept(asked.id, asked.revision, "james")
                design.tell(actor)
        if step % 10 == 9:
            assert as_text(design) == as_text(reopened(design))
    assert design.blocks.count() > 1000


# full size


def ship(length=540, beam=60, height=130, seed=1):
    """About 1.4 million blocks in 1,300 sections: a hull with decks, fences and stairs, many materials."""
    y, z, x = np.indices((height, beam, length), np.int32)
    solid = (y % 6 == 0) | (x % 10 == 0) | (z % 12 == 0) | (z == beam - 1)
    rail = (y % 6 == 1) & (z % 12 == 6)
    kind = np.where(rail, 1, np.where(y % 12 == 0, 0, 2 + (x // 7 + y // 5) % 20))
    here = solid | rail
    colours = ("white", "orange", "yellow", "lime", "pink", "gray", "cyan", "purple", "blue", "red")
    names = [f"minecraft:{c}_{m}" for m in ("concrete", "terracotta") for c in colours]
    pos = np.stack([x[here], y[here], z[here]], axis=1)
    return result(pos, ["@FLOOR", "~minecraft:oak_fence", *names], kind[here])


def timed(label, action, times=1):
    spent = []
    for i in range(times):
        start = time.perf_counter()
        out = action(i)
        spent.append((time.perf_counter() - start) * 1000)
    worst = f", worst {max(spent):.1f}" if times > 1 else ""
    print(f"  {label}: {np.median(spent):.1f} ms{worst}")
    return np.median(spent), out


@pytest.mark.slow
def test_speed_on_a_big_design(tmp_path, monkeypatch):
    monkeypatch.setitem(GENERATORS, "ship", ship)
    session = new_design(tmp_path)
    ops = [{"op": "generator_put", "name": "ship", "code": "ship"}]
    ops.append({"op": "part_put", "id": "hull", "generator": "ship", "at": [-140, 3, -30]})
    timed("build the part and place it", lambda _: session.submit("james", "ship", ops))
    count = session.blocks.count()
    print(f"  {count:,} blocks in {len(session.blocks)} sections")
    session.save_point()

    opening, session = timed("open from the cache", lambda _: reopened(session), 3)
    floor = session.design.parts["hull"].at[1]
    edit, _ = timed(
        "one block",
        lambda i: session.submit("james", "dot", [cells((i * 5 - 130, floor + 40, i % 25, DIRT))]),
        40,
    )
    fence, _ = timed(
        "one fence next to others",
        lambda i: session.submit(
            "james", "rail", [cells((i * 3 - 130, floor + 1, 6 - 30 + 1, "~oak_fence"))]
        ),
        20,
    )
    swap = {"op": "replace", "from": ["quartz_block"], "to": "minecraft:smooth_stone"}
    replace, change = timed("replace all quartz", lambda _: session.submit("james", "smooth", [swap]))
    print(f"    ({change.blocks.total:,} blocks, {change.hand_cells:,} hand cells)")
    undo, _ = timed("undo it", lambda _: session.undo("james"))
    session.redo("james")
    after, _ = timed(
        "one block above a big hand layer",
        lambda i: session.submit("james", "dot", [cells((i * 5 - 129, floor + 40, i % 25, DIRT))]),
        20,
    )
    timed("save point", lambda _: session.save_point())
    timed("open with a big hand layer", lambda _: reopened(session))
    palette = {"op": "palette_put", "name": "main", "roles": {"FLOOR": {"block": "gold_block"}}}
    timed("change a palette", lambda _: session.submit("james", "gold", [palette]))
    timed(
        "move the part",
        lambda _: session.submit("james", "up", [{"op": "part_put", "id": "hull", "at": [0, 4, 0]}]),
    )

    assert change.blocks.total >= 200_000
    assert opening < 3000 and edit < 20 and fence < 30 and after < 30 and replace < 2000 and undo < 2000
