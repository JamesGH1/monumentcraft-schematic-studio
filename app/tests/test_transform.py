import itertools

import numpy as np
import pytest

from studio.states import Registry, fmt
from studio.transform import turn, turn_positions

REG = Registry.load()

UNTURNED = """
    age attached attachment berries bites bloom bottom can_summon candles charges conditional
    copper_golem_pose cracked crafting creaking_heart_state delay disarmed distance drag dusted eggs enabled
    extended eye face flower_amount half hanging has_book has_bottle_0 has_bottle_1 has_bottle_2 has_record
    hatch honey_level hydration in_wall instrument inverted layers leaves level lit locked mode moisture
    natural note occupied ominous open part persistent pickles power powered sculk_sensor_phase segment_amount
    short shrieking signal_fire slot_0_occupied slot_1_occupied slot_2_occupied slot_3_occupied slot_4_occupied
    slot_5_occupied snowy stage thickness tilt tip trial_spawner_state triggered unstable vault_state
    waterlogged"""
TURNED = """
    north east south west up down facing vertical_direction axis rotation orientation shape hinge type
    side_chain"""


def all_states():
    for block in REG._blocks.keys() - {"minecraft:cave_air", "minecraft:void_air"}:  # these are just air
        props = REG.props(block)
        for values in itertools.product(*props.values()):
            yield fmt(block, dict(zip(props, values, strict=True)))


def test_every_property_is_known():
    """A new Minecraft version with a new property must be looked at, not passed through."""
    names = {name for block in REG._blocks for name in REG.props(block)}
    assert names == {*TURNED.split(), *UNTURNED.split()}


def test_every_state_obeys_the_laws_of_turning():
    count = 0
    for s in all_states():
        count += 1
        r1, r2, r3, mx, mz = (turn(s, *op) for op in ((90,), (180,), (270,), (0, "x"), (0, "z")))
        assert all(REG.canonical(t) == t for t in (r1, r2, r3, mx, mz)), s
        assert turn(r1, 90) == r2 and turn(r2, 90) == r3 and turn(r3, 90) == s, s
        assert turn(mx, 0, "x") == s and turn(mz, 0, "z") == s and turn(mx, 180) == mz, s
        assert turn(mx, 90) == turn(r3, 0, "x") == turn(s, 90, "x"), s  # mirror first, then turn
    assert count == 29_871


CASES = """
rail[shape=north_east]                      | r90 rail[shape=south_east]     | x rail[shape=north_west]
rail[shape=north_east]                      | r180 rail[shape=south_west]    | z rail[shape=south_east]
rail[shape=north_south]                     | r90 rail[shape=east_west]      | x rail[shape=north_south]
rail[shape=ascending_east]                  | r90 rail[shape=ascending_south]| x rail[shape=ascending_west]
powered_rail[shape=ascending_south]         | r90 powered_rail[shape=ascending_west] | x powered_rail[shape=ascending_south]
oak_stairs[facing=north,shape=inner_left]   | r90 oak_stairs[facing=east,shape=inner_left]   | x oak_stairs[facing=north,shape=inner_right]
oak_stairs[facing=east,shape=outer_left]    | r180 oak_stairs[facing=west,shape=outer_left]  | z oak_stairs[facing=east,shape=outer_right]
oak_door[facing=east,hinge=left]            | r90 oak_door[facing=south,hinge=left]          | x oak_door[facing=west,hinge=right]
chest[facing=north,type=left]               | r90 chest[facing=east,type=left]               | x chest[facing=north,type=right]
copper_chest[facing=south,type=right]       | r90 copper_chest[facing=west,type=right]       | z copper_chest[facing=north,type=left]
oak_sign[rotation=1]                        | r90 oak_sign[rotation=5]                       | z oak_sign[rotation=7]
oak_hanging_sign[rotation=14]               | r90 oak_hanging_sign[rotation=2]               | x oak_hanging_sign[rotation=2]
white_banner[rotation=0]                    | r270 white_banner[rotation=12]                 | z white_banner[rotation=8]
player_head[rotation=4]                     | r90 player_head[rotation=8]                    | x player_head[rotation=12]
redstone_wire[east=side,north=up]           | r90 redstone_wire[east=up,south=side]          | x redstone_wire[north=up,west=side]
cobblestone_wall[east=low,north=tall]       | r90 cobblestone_wall[east=tall,south=low]      | x cobblestone_wall[north=tall,west=low]
oak_fence[east=true]                        | r90 oak_fence[south=true]                      | x oak_fence[west=true]
vine[north=true,up=true]                    | r90 vine[east=true,up=true]                    | z vine[south=true,up=true]
lever[face=ceiling,facing=north]            | r90 lever[face=ceiling,facing=east]            | z lever[face=ceiling,facing=south]
bell[attachment=single_wall,facing=east]    | r90 bell[attachment=single_wall,facing=south]  | x bell[attachment=single_wall,facing=west]
crafter[orientation=down_north]             | r90 crafter[orientation=down_east]             | z crafter[orientation=down_south]
jigsaw[orientation=west_up]                 | r90 jigsaw[orientation=north_up]               | x jigsaw[orientation=east_up]
oak_log[axis=x]                             | r90 oak_log[axis=z]                            | x oak_log[axis=x]
oak_log[axis=y]                             | r90 oak_log[axis=y]                            | z oak_log[axis=y]
red_bed[facing=north,part=head]             | r180 red_bed[facing=south,part=head]           | x red_bed[facing=north,part=head]
hopper[facing=down]                         | r90 hopper[facing=down]                        | x hopper[facing=down]
oak_trapdoor[facing=north,half=top]         | r270 oak_trapdoor[facing=west,half=top]        | z oak_trapdoor[facing=south,half=top]
oak_shelf[facing=north,side_chain=left]     | r90 oak_shelf[facing=east,side_chain=left]     | x oak_shelf[facing=north,side_chain=right]
piston_head[facing=west,type=sticky]        | r90 piston_head[facing=north,type=sticky]      | x piston_head[facing=east,type=sticky]
chiseled_bookshelf[facing=north,slot_0_occupied=true] | r90 chiseled_bookshelf[facing=east,slot_0_occupied=true] | x chiseled_bookshelf[facing=north,slot_0_occupied=true]
"""


@pytest.mark.parametrize("line", CASES.strip().splitlines(), ids=lambda line: line.split(" ", 1)[0])
def test_cases_worked_out_by_hand(line):
    start, *results = (part.strip() for part in line.split("|"))
    for result in results:
        op, want = result.split(" ", 1)
        got = (
            turn(REG.canonical(start), int(op[1:]), None)
            if op[0] == "r"
            else turn(REG.canonical(start), 0, op)
        )
        assert got == REG.canonical(want), op


def test_auto_and_role_values_turn_too():
    assert (
        turn("~minecraft:oak_stairs[facing=north,half=top]", 90)
        == "~minecraft:oak_stairs[facing=east,half=top]"
    )
    assert turn("@ROOF:stairs[facing=west]", 0, "x") == "@ROOF:stairs[facing=east]"
    assert turn("@WALL", 270, "z") == "@WALL"


def test_positions_move_with_their_blocks():
    """The cell in front of a block that faces some way is in front of it after every move."""
    ahead = dict(north=(0, 0, -1), east=(1, 0, 0), south=(0, 0, 1), west=(-1, 0, 0))
    for rotate, mirror, facing in itertools.product((0, 90, 180, 270), (None, "x", "z"), ahead):
        at = np.array([[5, 7, -3]], np.int32)
        both = turn_positions(np.concatenate((at, at + ahead[facing])), rotate, mirror)
        _, _, now = turn(f"minecraft:furnace[facing={facing}]", rotate, mirror)[:-1].partition("=")
        assert tuple(both[1] - both[0]) == ahead[now]
    assert turn_positions(np.array([[2, 1, 0]]), 90).tolist() == [[0, 1, 2]]


def test_wrong_moves_are_refused():
    with pytest.raises(ValueError, match="0, 90, 180 or 270"):
        turn("minecraft:stone", 45)
    with pytest.raises(ValueError, match="mirror"):
        turn("minecraft:stone", 0, "y")
