import pytest

from studio.states import KINDS, Registry, StateError, fmt, parse

REG = Registry.load()
STAIRS = "minecraft:oak_stairs[facing=north,half=bottom,shape=straight,waterlogged=false]"


@pytest.mark.parametrize(
    ("text", "normal"),
    [
        ("stone", "minecraft:stone"),
        (" oak_stairs ", STAIRS),
        (
            "minecraft:oak_stairs[half=top, facing=east]",
            STAIRS.replace("north", "east").replace("bottom", "top"),
        ),
        ("~oak_stairs", "~minecraft:oak_stairs[facing=north,half=bottom,waterlogged=false]"),
        ("~oak_fence", "~minecraft:oak_fence[waterlogged=false]"),
        ("~iron_bars", "~minecraft:iron_bars[waterlogged=false]"),
        ("~stone_brick_wall", "~minecraft:stone_brick_wall[waterlogged=false]"),
        (
            "~oak_fence_gate[facing=east]",
            "~minecraft:oak_fence_gate[facing=east,open=false,powered=false]",
        ),
        ("~stone", "minecraft:stone"),  # nothing to work out: the exact state
        ("@FLOOR", "@FLOOR"),
        ("@FLOOR:block", "@FLOOR"),
        ("@ROOF:stairs[half=top,facing=south]", "@ROOF:stairs[facing=south,half=top]"),
        ("@BEAM[axis=x]", "@BEAM[axis=x]"),
        ("create:shaft[b=1,a=2]", "create:shaft[a=2,b=1]"),  # mods: kept, not judged
        ("~create:shaft", "create:shaft"),
        ("cave_air", "minecraft:air"),  # the game's words for the air it made itself
        ("~void_air", "minecraft:air"),
    ],
)
def test_normal_values(text, normal):
    assert REG.normal_value(text) == normal
    assert REG.normal_value(normal) == normal


@pytest.mark.parametrize(
    ("text", "says", "suggests"),
    [
        (
            "smooth_quartz_wall",
            "has no block",
            "minecraft:smooth_quartz_stairs",
        ),  # invented, the classic AI mistake
        ("polished_andesite_wall", "has no block", "minecraft:polished_andesite"),
        ("chain", "has no block", "minecraft:iron_chain"),  # its name before 1.21.9
        ("grass", "has no block", None),  # its name before 1.20.3
        ("oak_stair", "has no block", "minecraft:oak_stairs"),
        ("stone[axis=y]", "has no property 'axis'", None),
        ("oak_log[axis=q]", "x, y, z", None),
        ("oak_stairs[facing=up]", "north, south, west, east", None),
        ("oak_log[axis=x", "closing", None),
        ("oak_log[axis]", "property=value", None),
        ("oak_log[axis=x,axis=y]", "twice", None),
        ("Oak Planks", "not a block state", None),
        ("", "not a block state", None),
        ("~oak_fence[north=true]", "neighbours", None),
        ("~nope", "has no block", None),
        ("@floor", "not a role", None),
        ("@FLOOR:stair", "not a kind", "stairs"),
        ("@ROOF:stairs[shape=inner_left]", "neighbours", None),
        ("@ROOF:stairs[axis=x]", "no stairs has axis=x", None),
        ("@BEAM[axis=sideways]", "no block has axis=sideways", None),
    ],
)
def test_wrong_values_say_what_would_be_right(text, says, suggests):
    with pytest.raises(StateError) as error:
        REG.normal_value(text)
    assert says in str(error.value)
    if suggests:
        assert suggests in error.value.suggestions


def test_huge_nonsense_is_not_echoed_back():
    with pytest.raises(StateError) as error:
        REG.canonical("x" * 5_000_000 + " !")
    assert len(str(error.value)) < 500


def test_the_whole_block_list():
    blocks = [entry["id"] for entry in REG.placeable()]
    assert len(blocks) == len(set(blocks)) > 1000
    assert {REG.placeable()[0]["group"], REG.placeable()[-1]["group"]} == {
        "Building Blocks",
        "Operator Utilities",
    }
    assert all(REG.canonical(entry["state"]) == entry["state"] for entry in REG.placeable())
    kinds = {kind: [b for b in blocks if REG.kind_of(b) == kind] for kind in KINDS}
    assert all(kinds.values())
    assert "minecraft:iron_bars" in kinds["pane"]
    assert "minecraft:pale_moss_carpet" in kinds["carpet"]  # it has a wall's properties
    assert "minecraft:quartz_pillar" in kinds["pillar"]


PALETTE = {
    "ROOF": {"block": "minecraft:deepslate", "stairs": "minecraft:deepslate_tile_stairs"},
    "BEAM": {"block": "minecraft:white_concrete", "pillar": "minecraft:quartz_pillar[axis=z]"},
    "RAIL": {"fence": "minecraft:oak_fence", "block": "minecraft:cobblestone_wall"},
    "MACHINE": {"block": "mekanism:steel_casing", "stairs": "minecraft:stone"},
}


@pytest.mark.parametrize(
    ("role", "value"),
    [
        ("@ROOF", "minecraft:deepslate[axis=y]"),
        ("@ROOF[axis=x]", "minecraft:deepslate[axis=x]"),
        (
            "@ROOF:stairs[facing=south]",
            "~minecraft:deepslate_tile_stairs[facing=south,half=bottom,waterlogged=false]",
        ),
        ("@BEAM[axis=x]", "minecraft:white_concrete"),  # a direction only a log would have
        ("@BEAM:pillar", "minecraft:quartz_pillar[axis=z]"),
        ("@BEAM:pillar[axis=x]", "minecraft:quartz_pillar[axis=x]"),
        ("@RAIL:fence", "~minecraft:oak_fence[waterlogged=false]"),
        ("@RAIL", "~minecraft:cobblestone_wall[waterlogged=false]"),
        ("@MACHINE", "mekanism:steel_casing"),
    ],
)
def test_roles(role, value):
    assert REG.resolve_role(role, PALETTE) == value


@pytest.mark.parametrize(
    ("role", "says"),
    [
        ("@ROOFS", "no role ROOFS (did you mean ROOF"),
        ("@ROOF:slab", "has no slab in the palette (it has block, stairs)"),
        ("@MACHINE:stairs", "minecraft:stone is a block, the palette lists it as stairs"),
    ],
)
def test_roles_the_palette_cannot_fill(role, says):
    with pytest.raises(StateError) as error:
        REG.resolve_role(role, PALETTE)
    assert says in str(error.value)


def test_parse_and_fmt_are_inverse():
    assert parse(STAIRS)[0] == "minecraft:oak_stairs"
    assert fmt(*parse(STAIRS)) == STAIRS
