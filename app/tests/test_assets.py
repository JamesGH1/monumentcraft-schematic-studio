import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from types import SimpleNamespace

import numpy as np
import pytest

from studio import assets, config
from studio.assets import Assets, AssetsError
from studio.states import Registry, fmt
from studio.transform import turn

DOWN, UP, NORTH, SOUTH, WEST, EAST = range(6)
LAYER, CULL, SHADE, TINT = 20, 21, 22, 23


def look(state: str) -> dict:
    return Assets.load().model(Registry.load().canonical(state))


def pixels(layer: int) -> np.ndarray:
    count, raw = Assets.load().textures()
    return np.frombuffer(raw, np.uint8).reshape(count, 16, 16, 4)[layer].astype(int)


def corners(quad: list) -> np.ndarray:
    return np.array(quad[:12], float).reshape(4, 3)


def mask(*faces: int) -> int:
    return sum(1 << face for face in faces)


def test_only_the_known_jar_is_used(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "JAR", tmp_path / "client.jar")
    monkeypatch.setattr(config, "CACHE", tmp_path / "cache")
    with pytest.raises(AssetsError, match="download"):
        assets.bake()
    config.JAR.write_bytes(b"something else")
    with pytest.raises(AssetsError, match="SHA-1"):
        assets.bake()
    assert not list((tmp_path / "cache").glob("look-*"))


@pytest.mark.jar
def test_everybody_waits_for_one_bake(tmp_path, monkeypatch):
    """Twelve browsers' requests once started twelve bakes, and none of them ever finished."""
    monkeypatch.setattr(config, "CACHE", tmp_path)
    monkeypatch.setattr(assets, "_loaded", cache(assets._loaded.__wrapped__))
    monkeypatch.setattr(assets, "Assets", type("Fake", (Assets,), {"__init__": lambda self, folder: None}))
    started = []

    def bake(*_args, **_options):
        started.append(1)
        time.sleep(0.2)
        assets._folder().mkdir()
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(assets.subprocess, "run", bake)
    with ThreadPoolExecutor(12) as pool:
        assert len({id(looks) for looks in pool.map(lambda _: Assets.load(), range(12))}) == 1
    assert len(started) == 1


@pytest.mark.jar
class TestModels:
    def test_a_plain_block_is_a_cube(self):
        stone = look("stone")
        assert stone["cube"] == [stone["cube"][0]] * 6 and stone["quads"] == []
        assert (stone["solid"], stone["layer"], stone["group"]) == (63, 0, 0)

    def test_lying_logs_are_cubes_with_turned_bark(self):
        upright, lying = look("oak_log[axis=y]")["cube"], look("oak_log[axis=x]")["cube"]
        assert upright[UP] == lying[EAST] == lying[WEST]
        bark = pixels(upright[NORTH])
        turned = pixels(lying[NORTH])
        assert any((np.rot90(bark, k) == turned).all() for k in (1, 3))

    def test_grass_sides_are_dirt_with_a_green_edge(self):
        cube = look("grass_block")["cube"]
        top, side = pixels(cube[UP]), pixels(cube[NORTH])
        assert (top[..., 1] > top[..., 0]).all() and (top[..., 0] > top[..., 2]).all()
        assert (side[0, :, 1] > side[0, :, 0]).all() and side[-1, :, 0].mean() > side[-1, :, 1].mean() + 20

    def test_what_a_neighbour_hides(self):
        assert look("oak_slab[type=bottom]")["solid"] == mask(DOWN)
        assert look("oak_slab[type=top]")["solid"] == mask(UP)
        assert look("oak_slab[type=double]")["cube"]
        # the back of stairs is two faces that only together fill the side
        assert look("oak_stairs[facing=east]")["solid"] == mask(DOWN, EAST)
        assert look("oak_stairs[facing=north,half=top]")["solid"] == mask(UP, NORTH)
        for holes in ("glass", "oak_leaves", "chest", "oak_fence", "water", "iron_bars", "spawner"):
            assert look(holes)["solid"] == 0, holes

    def test_only_faces_in_the_sides_can_be_hidden(self):
        for quad in look("oak_stairs[facing=east]")["quads"]:
            side = quad[CULL]
            where = corners(quad)
            step = (where[:, 1] == 8).all() or (where[:, 0] == 8).all()
            assert (side == -1) == step

    def test_see_through(self):
        assert [look(b)["layer"] for b in ("stone", "glass", "red_stained_glass", "ice")] == [0, 1, 2, 2]
        assert look("water_cauldron[level=3]")["layer"] == 1  # iron and water at once: not blended

    def test_groups(self):
        group = {
            b: look(b)["group"] for b in ("glass", "red_stained_glass", "oak_leaves", "glass_pane", "ice")
        }
        assert 0 not in group.values() and len(set(group.values())) == 5
        assert (
            look("water[level=0]")["group"]
            == look("water[level=5]")["group"]
            == look("bubble_column")["group"]
        )
        assert look("oak_leaves[distance=1]")["group"] == group["oak_leaves"]
        assert look("packed_ice")["group"] == look("stone")["group"] == 0

    @pytest.mark.parametrize(
        "state", ["oak_stairs[facing=east,shape=inner_left]", "oak_wall_sign[facing=north]"]
    )
    @pytest.mark.parametrize("degrees", [90, 180, 270])
    def test_turning_the_state_turns_the_shape(self, state, degrees):
        def shape(name, spin):
            c, s = round(math.cos(math.radians(spin))), round(math.sin(math.radians(spin)))
            matrix = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])  # clockwise seen from above
            return {
                tuple(sorted(map(tuple, ((corners(q) - 8) @ matrix + 8).round(2).tolist())))
                for q in look(name)["quads"]
            }

        full = Registry.load().canonical(state)
        assert shape(full, degrees) == shape(turn(full, degrees), 0)

    @pytest.mark.parametrize("facing", ["north", "east", "south", "west"])
    def test_stairs_keep_their_planks_lying_the_same_way(self, facing):
        tops = [q for q in look(f"oak_stairs[facing={facing}]")["quads"] if q[SHADE] == UP]
        assert len(tops) == 2
        for quad in tops:
            uv = np.array(quad[12:20]).reshape(4, 2)
            assert np.allclose(uv, corners(quad)[:, [0, 2]])

    def test_fence_arms_reach_the_neighbour(self):
        def reach(state):
            return max(corners(q)[:, 0].max() for q in look(state)["quads"])

        assert reach("oak_fence") == 10 and reach("oak_fence[east=true]") == 16

    def test_colours_from_the_state(self):
        def tint(state):
            return look(state)["quads"][0][TINT]

        assert tint("redstone_wire[power=0]") == 0x4C0000 and tint("redstone_wire[power=15]") == 0xFF3200
        assert tint("short_grass") == 0x91BD59 and tint("poppy") == 0xFFFFFF

    def test_water_is_lower_under_air(self):
        water = look("water[level=0]")
        assert water["cube"] and water["layer"] == 2
        assert max(corners(q)[:, 1].max() for q in water["surface"]) == pytest.approx(128 / 9, abs=1e-3)
        assert "surface" not in look("stone")

    def test_double_chests_are_open_towards_each_other(self):
        for half, open_side in (("right", EAST), ("left", WEST)):
            sides = {q[SHADE] for q in look(f"chest[facing=south,type={half}]")["quads"]}
            assert sides == set(range(6)) - {open_side}

    def test_unknown_blocks_get_a_colour_of_their_own(self):
        shown = [Assets.load().model(f"mod:block_{i}[lit=true]") for i in range(20)]
        assert all(m["cube"] and m["solid"] == 63 for m in shown)
        assert len({m["cube"][0] for m in shown}) > 10
        assert Assets.load().model("mod:block_3") == shown[3]

    def test_the_picker_knows_every_name(self):
        blocks = Assets.load().placeable()
        names = {block["id"]: block["name"] for block in blocks}
        assert names["minecraft:oak_log"] == "Oak Log" and names["minecraft:red_bed"] == "Red Bed"
        assert all(block["state"] in Assets.load()._states for block in blocks)

    def test_every_block_one_can_place_has_its_picture(self):
        for block in Assets.load().placeable():
            model = Assets.load().model(block["state"])
            used = {*(model["cube"] or ()), *(quad[LAYER] for quad in model["quads"])}
            assert used and 0 not in used, block["id"]


@pytest.mark.jar
@pytest.mark.slow
def test_every_state_of_the_game_bakes(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CACHE", tmp_path)
    assets.bake()
    fresh = Assets(assets._folder())
    count, raw = fresh.textures()
    assert len(raw) == count * 1024 and count <= 2048  # as many layers as a browser surely takes
    assert len(fresh._states) == 29873 and len({s.split("[")[0] for s in fresh._states}) == 1168
    nothing = [s for s in fresh._states if not (m := fresh.model(s))["cube"] and not m["quads"]]
    defaults = {fmt(b, Registry.load().defaults(b)) for b in {s.split("[")[0] for s in nothing}}
    assert defaults & set(nothing) == {"minecraft:air", "minecraft:cave_air", "minecraft:void_air"}
    for line in fresh._models:
        model = json.loads(line)
        assert not (model["cube"] and model["quads"])
        assert all(0 <= layer < count for layer in model["cube"] or ())
        for quad in model["quads"] + model.get("surface", []):
            assert len(quad) == 24 and 0 <= quad[LAYER] < count
            assert min(quad[12:20]) >= -0.01 and max(quad[12:20]) <= 16.01
