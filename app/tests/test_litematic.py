import contextlib
import gzip
import os
import struct
import subprocess
import sys

import nucleation
import numpy as np
import pytest

from studio import litematic, nbt
from studio.grid import SectionMap, Table
from studio.litematic import LitematicError, read, write
from studio.nbt import Byte, Double, Float, Int, List, Long, NbtError, Short
from studio.states import Registry

REG = Registry.load()
AIR = "minecraft:air"


def many_states(count: int) -> list[str]:
    """Different exact states with and without properties."""
    lists = [REG.props(e["id"]) for e in REG.placeable()]
    names = [e["state"] for e, props in zip(REG.placeable(), lists, strict=True) if "has_record" not in props]
    return names[:: max(1, len(names) // count)][:count]


def random_build(size: tuple[int, int, int], palette: int, at=(0, 0, 0), seed=1) -> tuple[SectionMap, Table]:
    """A box with `palette` states besides air, every one used, tight in all directions."""
    states = Table()
    ids = states.ids(many_states(palette))
    rng = np.random.default_rng(seed)
    cells = np.where(rng.random(size) < 0.6, ids[rng.integers(0, len(ids), size)], 0).astype(np.uint16)
    flat = cells.reshape(-1)
    flat[0] = flat[-1] = ids[0]
    flat[1 : 1 + len(ids)] = ids
    return SectionMap.from_dense(cells, at), states


def litematica_decodes(path) -> dict[tuple[int, int, int], str]:
    """Every cell, read one by one the way Litematica 0.27.15 does (LitematicaBitArray.getAt, palette with air
    registered first)."""
    out = {}
    for region in nbt.load(path.read_bytes())["Regions"].values():
        palette = [AIR]
        for i, entry in enumerate(region["BlockStatePalette"]):
            props = ",".join(f"{k}={v}" for k, v in sorted(entry.get("Properties", {}).items()))
            text = entry["Name"] + (f"[{props}]" if props else "")
            if i > 0 or text != AIR:
                palette.append(text)
        bits = max(2, (len(region["BlockStatePalette"]) - 1).bit_length())
        longs = [int(v) & (1 << 64) - 1 for v in region["BlockStates"]]
        sx, sy, sz = (int(region["Size"][a]) for a in "xyz")
        for index in range(sx * sy * sz):
            first, last, shift = index * bits // 64, ((index + 1) * bits - 1) // 64, index * bits % 64
            value = longs[first] >> shift
            if first != last:
                value |= longs[last] << (64 - shift)
            out[index % sx, index // (sx * sz), index // sx % sz] = palette[value & (1 << bits) - 1]
    return out


# (y, z, x) sizes; 5 bits in rows of 7 and 9 bits in rows of 13 make values straddle the 64-bit numbers
@pytest.mark.parametrize(
    ("size", "palette"),
    [((1, 1, 1), 1), ((3, 5, 7), 2), ((4, 4, 4), 3), ((5, 9, 3), 4), ((17, 7, 7), 25), ((11, 13, 13), 300)],
)
@pytest.mark.parametrize("at", [(0, 0, 0), (-37, -61, 5)])
def test_three_readers_agree_with_what_was_written(tmp_path, size, palette, at):
    build, states = random_build(size, palette, at)
    path = tmp_path / "a.litematic"
    written = write(path, build, states, name="Test", author="James")
    assert (written.origin, written.size) == (at, (size[2], size[0], size[1]))
    assert (
        written.blocks == build.count() and written.states == palette and written.bytes == path.stat().st_size
    )

    loaded = read(path)
    assert (loaded.name, loaded.author, loaded.size, loaded.warnings) == ("Test", "James", written.size, [])
    one_by_one = litematica_decodes(path)
    other = nucleation.Schematic.from_litematic(path.read_bytes())
    assert len(one_by_one) == np.prod(size)
    for (x, y, z), text in one_by_one.items():
        want = states[build.get(x + at[0], y + at[1], z + at[2])]
        assert text == want == loaded.states[loaded.blocks.get(x, y, z)]
        seen = other.get_block_string(x, y, z) or AIR
        assert REG.canonical(seen) == want


def test_the_header_is_what_litematica_expects(tmp_path):
    build, states = random_build((3, 4, 5), 6, (-9, 70, 2))
    path = tmp_path / "a.litematic"
    write(path, build, states, name="Hull", author="James", description="Zoë 🚢", time_ms=1234567890123)
    root = nbt.load(path.read_bytes())
    assert (root["MinecraftDataVersion"], root["Version"], root["SubVersion"]) == (4790, 7, 1)
    meta, region = root["Metadata"], root["Regions"]["Hull"]
    assert meta["EnclosingSize"] == region["Size"] == {"x": 5, "y": 3, "z": 4}
    assert region["Position"] == {"x": 0, "y": 0, "z": 0}
    assert (meta["RegionCount"], meta["TotalVolume"], meta["TotalBlocks"]) == (1, 60, build.count())
    assert meta["TimeCreated"] == meta["TimeModified"] == 1234567890123 and type(meta["TimeCreated"]) is Long
    assert meta["Description"] == "Zoë 🚢"
    assert region["BlockStatePalette"][0] == {"Name": AIR}  # anything else shifts every block in the game


def test_the_same_build_gives_the_same_bytes(tmp_path):
    build, states = random_build((9, 9, 9), 40)
    pos, ids = build.cells()
    shuffled = Table(names=reversed(states.names[1:]))
    again = SectionMap()
    again.set_many(pos - 100, shuffled.ids(states[i] for i in ids))
    files = [tmp_path / "a", tmp_path / "b"]
    for path, args in zip(files, ((build, states), (again, shuffled)), strict=True):
        write(path, *args, name="x", author="y", time_ms=5)
    assert files[0].read_bytes() == files[1].read_bytes()


def test_block_entities_and_entities_move_with_the_build(tmp_path):
    build, states = random_build((4, 4, 4), 3, (-10, 5, 100))
    item = {"Slot": Byte(3), "id": "minecraft:stone", "count": Int(64), "tag": List([Float(0.5)])}
    chest = {"id": "minecraft:chest", "x": Int(-9), "y": Int(6), "z": Int(101), "Items": List([item])}
    frame = {
        "id": "minecraft:item_frame",
        "Pos": List(map(Double, (-8.5, 6.5, 101.03125))),
        "block_pos": np.array([-9, 6, 101], np.int32),
        "Air": Short(-1),
    }
    path = tmp_path / "a.litematic"
    write(path, build, states, name="x", author="y", block_entities=[chest], entities=[frame])
    loaded = read(path)
    assert loaded.block_entities == [chest | {"x": 1, "y": 1, "z": 1}]
    assert type(loaded.block_entities[0]["Items"][0]["Slot"]) is Byte
    assert loaded.entities[0]["Pos"] == [1.5, 1.5, 1.03125]
    assert loaded.entities[0]["block_pos"].tolist() == [1, 1, 1]
    second = tmp_path / "b.litematic"
    write(
        second,
        loaded.blocks,
        loaded.states,
        name="x",
        author="y",
        block_entities=loaded.block_entities,
        entities=loaded.entities,
        time_ms=0,
    )
    assert nbt.encode(nbt.load(second.read_bytes())["Regions"]) == nbt.encode(
        nbt.load(path.read_bytes())["Regions"]
    )


def region(position, size, palette, cells) -> dict:
    """A region from cell indexes listed in file order (x fastest, then z, then y)."""
    entries = List({"Name": p} if isinstance(p, str) else p for p in palette)
    bits = max(2, (len(palette) - 1).bit_length())
    number = sum(c << i * bits for i, c in enumerate(cells))
    raw = number.to_bytes(-(-len(cells) * bits // 64) * 8, "little")
    xyz = [dict(zip("xyz", map(Int, v), strict=True)) for v in (position, size)]
    return {
        "Position": xyz[0],
        "Size": xyz[1],
        "BlockStatePalette": entries,
        "BlockStates": np.frombuffer(raw, "<i8").astype(np.int64),
    }


def saved(path, regions: dict, **changes):
    root = {
        "MinecraftDataVersion": Int(4790),
        "Version": Int(6),
        "Metadata": {},
        "Regions": regions,
    } | changes
    path.write_bytes(nbt.dump(root))
    return path


def test_regions_with_negative_sizes_merge(tmp_path):
    """Position is the corner the player clicked first: a size of -3 covers it and two cells before it."""
    a = region((5, 0, 5), (-3, 1, -2), [AIR, "minecraft:stone"], [1, 0, 0, 0, 0, 1])  # x 3..5, z 4..5
    b = region((5, 0, 5), (2, 2, 1), [AIR, "minecraft:dirt"], [0, 1, 0, 1])  # overlaps a at 5 0 5, with air
    loaded = read(saved(tmp_path / "a", {"a": a, "b": b}))
    assert loaded.size == (4, 2, 2) and loaded.name == "a" and loaded.warnings == []
    pos, ids = loaded.blocks.cells()
    found = {tuple(p): loaded.states[i] for p, i in zip(pos.tolist(), ids, strict=True)}
    stone, dirt = "minecraft:stone", "minecraft:dirt"
    assert found == {(0, 0, 0): stone, (2, 0, 1): stone, (3, 0, 1): dirt, (3, 1, 1): dirt}


def test_what_the_game_does_not_have_is_told(tmp_path):
    old_wall = {"Name": "minecraft:cobblestone_wall", "Properties": {"north": "true", "up": "true"}}
    palette = [AIR, "minecraft:grass", old_wall, "create:shaft", "minecraft:never_used"]
    path = saved(
        tmp_path / "a",
        {"r": region((0, 0, 0), (4, 1, 1), palette, [1, 1, 2, 3])},
        MinecraftDataVersion=Int(2586),
    )
    loaded = read(path)
    assert [loaded.states[loaded.blocks.get(x, 0, 0)] for x in range(4)] == [
        AIR,
        AIR,
        "minecraft:cobblestone_wall[east=none,north=none,south=none,up=true,waterlogged=false,west=none]",
        "create:shaft",
    ]
    version, *rest = loaded.warnings
    assert "older Minecraft" in version and "2586" in version
    assert [w.split(":")[0] for w in rest] == ["2 blocks left out", "1 block changed from minecraft"]
    assert "short_grass" in rest[0] and "north" in rest[1]


def good_file(tmp_path) -> bytes:
    build, states = random_build((6, 6, 6), 20)
    write(tmp_path / "good", build, states, name="x", author="y")
    return (tmp_path / "good").read_bytes()


def test_damaged_files_give_a_clean_error(tmp_path):
    good = good_file(tmp_path)
    inside = gzip.decompress(good)
    rng = np.random.default_rng(0)
    path = tmp_path / "bad"
    damaged = [
        b"",
        b"PK\x03\x04",
        good[:-1],
        good[: len(good) // 2],
        gzip.compress(b""),
        gzip.compress(inside + b"\0"),
    ]
    damaged += [gzip.compress(inside[:n]) for n in range(0, len(inside), 97)]
    for data in damaged:
        path.write_bytes(data)
        with pytest.raises(LitematicError, match="bad: "):
            read(path)
    for _ in range(400):  # any other damage is found, or harmless, but never a crash
        noisy = bytearray(inside)
        for at in rng.integers(0, len(inside), 3):
            noisy[at] = rng.integers(0, 256)
        path.write_bytes(gzip.compress(bytes(noisy), 1))
        with contextlib.suppress(LitematicError):
            read(path)


def bomb(*parts: bytes) -> bytes:
    """A compound with one entry called "a"."""
    return gzip.compress(b"\x0a\0\0" + b"".join(parts))


@pytest.mark.parametrize(
    ("data", "says"),
    [
        (bomb(b"\x07\0\x01a", struct.pack(">i", 300 << 20), bytes(300 << 20)), "more than 256 MB"),
        (bomb(b"\x0c\0\x01a", struct.pack(">i", 2**31 - 1)), "cut short"),
        (bomb(b"\x0c\0\x01a", struct.pack(">i", -1)), "a length in it is wrong"),
        (bomb(b"\x09\0\x01a\x0a", struct.pack(">i", 2**31 - 1)), "more than 2,000,000 tags"),
        (bomb(b"\x09\0\x01a\x00", struct.pack(">i", 5)), "no type"),
        (bomb(b"\x09\0\x01a", b"\x09\0\0\0\x01" * 100_000), "nested deeper"),
        (bomb(b"\x0a\0\x01a" * 100_000), "nested deeper"),
        (bomb(b"\x63\0\x01a"), "no tag type 99"),
    ],
    ids=lambda v: v if isinstance(v, str) else "",
)
def test_bombs_are_refused(tmp_path, data, says):
    (tmp_path / "bomb").write_bytes(data)
    with pytest.raises(LitematicError, match=says):
        read(tmp_path / "bomb")


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"Size": (2_000_000_000, 1, 2)}, "limit is 100,000"),
        ({"Size": (90_000, 1, 90_000)}, "too big"),
        ({"Size": (0, 1, 1)}, "no size"),
        ({"Size": (5, 1, 1)}, None),  # still one 64-bit number, so nobody can tell
        ({"Size": (64, 1, 1)}, "does not fit"),
        ({"cells": [3, 0]}, "outside its palette"),
    ],
)
def test_impossible_regions_are_refused(tmp_path, changes, says):
    r = region(
        (0, 0, 0), changes.get("Size", (2, 1, 1)), [AIR, "minecraft:stone"], changes.get("cells", [1, 1])
    )
    path = saved(tmp_path / "a", {"r": r})
    if says is None:
        assert read(path).blocks.count() == 2
    else:
        with pytest.raises(LitematicError, match=says):
            read(path)


def test_air_of_any_kind_is_nothing(tmp_path):
    palette = [AIR, "minecraft:cave_air", "minecraft:void_air", "minecraft:stone"]
    loaded = read(saved(tmp_path / "a", {"r": region((0, 0, 0), (4, 1, 1), palette, [0, 1, 2, 3])}))
    assert loaded.blocks.count() == 1 and loaded.warnings == []


@pytest.mark.parametrize(
    ("full", "says"),
    [(True, "40,000,000 blocks"), pytest.param(False, "too far apart", marks=pytest.mark.slow)],
)
@pytest.mark.sandbox
def test_a_small_file_that_unpacks_to_too_much_is_refused(tmp_path, full, says):
    """127 kB on disk: 536 million blocks of stone, or one block in each of 131,072 sections."""
    size = (512, 2048, 512)
    cells = np.full(2**29 // 32, 0x5555555555555555 if full else 0, np.int64)
    if not full:
        cells.reshape(2048, 512, 16)[::16, ::16, ::1] = np.int64(1)
    r = region((0, 0, 0), (1, 1, 1), [AIR, "minecraft:stone"], [0])
    r |= {"Size": dict(zip("xyz", map(Int, size), strict=True)), "BlockStates": cells}
    path = saved(tmp_path / "a", {"r": r})
    assert path.stat().st_size < 400_000
    code = f"import pathlib; from studio.litematic import read; read(pathlib.Path({str(path)!r}))"
    limit = ["systemd-run", "--user", "--scope", "-q", "-p", "MemoryMax=1500M", "-p", "MemorySwapMax=0"]
    done = subprocess.run([*limit, sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 1 and says in done.stderr


def test_a_write_that_goes_wrong_leaves_the_old_file(tmp_path, monkeypatch):
    path = tmp_path / "a.litematic"
    path.write_text("the last good export")
    build, states = random_build((5, 5, 5), 9)
    real = litematic._pack_into

    def off_by_one(out, cells, bits, start):
        cells = cells.copy()
        cells[7] = (cells[7] + 1) % 10
        real(out, cells, bits, start)

    monkeypatch.setattr(litematic, "_pack_into", off_by_one)
    with pytest.raises(LitematicError, match="nothing was saved"):
        write(path, build, states, name="x", author="y")
    assert os.listdir(tmp_path) == ["a.litematic"] and path.read_text() == "the last good export"


def test_builds_no_litematic_can_hold(tmp_path):
    states = Table(names=["minecraft:stone"])
    with pytest.raises(LitematicError, match="empty"):
        write(tmp_path / "a", SectionMap(), states, name="x", author="y")
    far = SectionMap()
    far.set_many(np.array([[0, 0, 0], [30_000, 0, 30_000]], np.int32), 1)
    with pytest.raises(LitematicError, match="too big"):
        write(tmp_path / "a", far, states, name="x", author="y")
    assert os.listdir(tmp_path) == []


def test_nbt_keeps_every_type():
    root = {
        "numbers": List([Long(-(2**63)), Long(2**63 - 1)]),
        "float": Float(0.10000000149011612),
        "double": Double(0.1),
        "empty": List(tag=10),
        "lists": List([List([Byte(-128)]), List(tag=8)]),
        "bytes": np.array([-1, 127], np.int8),
        "text": "Zoë 🚢 \0 \ud83d",
    }
    data = nbt.dump(root)
    back = nbt.load(data)
    assert nbt.dump(back) == data
    assert [type(v) for v in back.values()] == [type(v) for v in root.values()]
    assert back["empty"].tag == 10 and back["text"] == root["text"]
    for wrong in ({"a": 1}, {"a": Byte(128)}, {"a": List([Int(1), "b"])}, {"a": "x" * 70_000}):
        with pytest.raises(NbtError):
            nbt.dump(wrong)
