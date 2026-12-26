"""Read and write Litematica's `.litematic` files: format 7.1, as Litematica 0.27.15 for Minecraft 26.1.2 has it.

A region stores every cell of its box as an index into its palette, `max(2, bits needed)` bits each, one
after the other from the lowest bit up, across the borders of the 64-bit numbers that hold them. So 64 cells
always fill exactly `bits` numbers, which is how they are packed and unpacked here.
"""

from __future__ import annotations

import os
import tempfile
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from . import nbt
from .config import DATA_VERSION, MINECRAFT
from .grid import MAX_IDS, SectionMap, Table
from .nbt import Compound, Double, Int, List, Long, NbtError
from .states import Registry, StateError, fmt, parse

VERSION, SUB_VERSION = 7, 1
MAX_CELLS = 1 << 29
MAX_BLOCKS = 40_000_000
MAX_SECTIONS = 40_000
"""What a file may unpack to: blocks, and 16x16x16 sections with anything in them (8 kB each)."""
MAX_LAYER = 1 << 22
"""Cells in one horizontal layer: the work goes 16 layers at a time, so this bounds the memory it takes."""
MAX_SPAN = 100_000
MAX_WARNINGS = 20

XYZ = tuple[int, int, int]


class LitematicError(ValueError):
    """The file is damaged, too big or no litematic; or the build cannot be written as one."""


@dataclass(frozen=True)
class Written:
    path: Path
    blocks: int
    size: XYZ
    origin: XYZ
    """Where the file's lowest corner is in the design."""
    states: int
    bytes: int


@dataclass
class Loaded:
    blocks: SectionMap
    """The lowest corner of the file is at 0 0 0."""
    states: Table
    name: str
    author: str
    description: str
    size: XYZ
    data_version: int
    block_entities: list[Compound]
    """As in the file, with `x y z` in the coordinates of `blocks`."""
    entities: list[Compound]
    """As in the file, with `Pos` in the coordinates of `blocks`."""
    warnings: list[str]


def write(
    path: Path,
    blocks: SectionMap,
    states: Table,
    *,
    name: str,
    author: str,
    description: str = "",
    block_entities: Sequence[Compound] = (),
    entities: Sequence[Compound] = (),
    time_ms: int | None = None,
) -> Written:
    """Write the build as one region that fits it tightly, read the file back, compare every cell, and only
    then move it into place. Block entities and entities use the coordinates of `blocks`.

    Two writes of the same build differ in the time only."""
    box = blocks.box()
    if box is None:
        raise LitematicError("there is nothing to write: the build is empty")
    if not name.strip():
        raise LitematicError("a litematic needs a name")
    origin = box[:3]
    size = (box[3] - box[0] + 1, box[4] - box[1] + 1, box[5] - box[2] + 1)
    _check_size(size, _volume(size))
    counts = blocks.counts()
    if sum(counts.values()) > MAX_BLOCKS:
        raise LitematicError(f"{sum(counts.values()):,} blocks are too many: this handles {MAX_BLOCKS:,}")
    used = sorted(counts, key=states.names.__getitem__)
    index = np.zeros(len(states), np.uint16)
    index[used] = np.arange(1, len(used) + 1)

    now = Long(time.time() * 1000 if time_ms is None else time_ms)
    down = (-origin[0], -origin[1], -origin[2])
    region = {
        "Position": _xyz((0, 0, 0)),
        "Size": _xyz(size),
        "BlockStatePalette": List(_palette_entry(states[i]) for i in [0, *used]),
        "BlockStates": _pack_all(blocks, origin, size, index, _bits(len(used) + 1)),
        "TileEntities": List((_moved_block_entity(e, down) for e in block_entities), 10),
        "Entities": List((_moved_entity(e, down) for e in entities), 10),
        "PendingBlockTicks": List(tag=10),
        "PendingFluidTicks": List(tag=10),
    }
    total = sum(counts.values())
    root = {
        "MinecraftDataVersion": Int(DATA_VERSION),
        "Version": Int(VERSION),
        "SubVersion": Int(SUB_VERSION),
        "Metadata": {
            "Name": name,
            "Author": author,
            "Description": description,
            "RegionCount": Int(1),
            "TotalVolume": Int(_volume(size)),
            "TotalBlocks": Int(total),
            "TimeCreated": now,
            "TimeModified": now,
            "EnclosingSize": _xyz(size),
        },
        "Regions": {name: region},
    }
    data = nbt.dump(root)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
        _check_same(read(Path(temporary)), blocks, origin, size, index, states, used, region)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise
    return Written(path, total, size, origin, len(used), len(data))


def read(path: Path) -> Loaded:
    """Read a file. Its regions become one build (where they overlap, the later one's blocks win); what
    could not be taken over as it was is told in `warnings`. Raises LitematicError."""
    if path.stat().st_size > nbt.MAX_BYTES:
        raise LitematicError(f"{path.name} is bigger than {nbt.MAX_BYTES >> 20} MB")
    try:
        root = nbt.load(path.read_bytes())
    except NbtError as error:
        raise LitematicError(f"{path.name}: {error}") from None
    try:
        return _loaded(root)
    except LitematicError as error:
        raise LitematicError(f"{path.name}: {error}") from None


# ---------------------------------------------------------------- reading


def _loaded(root: Compound) -> Loaded:
    regions = _get(root, "Regions", dict)
    version = _get(root, "Version", Int)
    if not 1 <= version <= VERSION:
        raise LitematicError(f"litematic version {version}; this reads 1 to {VERSION}")
    if not regions:
        raise LitematicError("it has no regions")
    boxes = {name: _region_box(_get(regions, name, dict)) for name in regions}
    low = tuple(min(corner[a] for corner, _ in boxes.values()) for a in range(3))
    high = tuple(max(corner[a] + size[a] for corner, size in boxes.values()) for a in range(3))
    size = (high[0] - low[0], high[1] - low[1], high[2] - low[2])
    if max(size) > MAX_SPAN:
        raise LitematicError(f"its regions span {_by(size)} blocks; the limit is {MAX_SPAN:,} each way")
    _check_size(
        max((s for _, s in boxes.values()), key=lambda s: s[0] * s[2]),
        sum(_volume(s) for _, s in boxes.values()),
    )

    metadata = root.get("Metadata")
    texts = metadata if isinstance(metadata, dict) else {}
    out = Loaded(
        blocks=SectionMap(),
        states=Table(),
        name=str(texts.get("Name") or next(iter(regions))),
        author=str(texts.get("Author", "")),
        description=str(texts.get("Description", "")),
        size=size,
        data_version=int(_get(root, "MinecraftDataVersion", Int)),
        block_entities=[],
        entities=[],
        warnings=[],
    )
    if out.data_version != DATA_VERSION:
        age = "an older" if out.data_version < DATA_VERSION else "a newer"
        out.warnings.append(
            f"made with {age} Minecraft (data version {out.data_version}; {MINECRAFT} is {DATA_VERSION}): "
            "blocks that were renamed or changed since are not translated"
        )
    trouble: dict[str, int] = {}
    for name, (corner, region_size) in boxes.items():
        at = (corner[0] - low[0], corner[1] - low[1], corner[2] - low[2])
        _read_region(regions[name], at, region_size, out, trouble)
    told = [f"{count:,} block{'s' * (count > 1)} {what}" for what, count in trouble.items() if count]
    out.warnings += told[:MAX_WARNINGS]
    if len(told) > MAX_WARNINGS:
        out.warnings.append(f"and {len(told) - MAX_WARNINGS} more kinds of block like these")
    return out


def _region_box(region: Compound) -> tuple[XYZ, XYZ]:
    """Lowest corner and size. A negative size counts back from the position."""
    corner, size = [], []
    position, extent = _get(region, "Position", dict), _get(region, "Size", dict)
    for axis in "xyz":
        at, length = int(_get(position, axis, Int)), int(_get(extent, axis, Int))
        if length == 0:
            raise LitematicError("a region has no size")
        corner.append(at if length > 0 else at + length + 1)
        size.append(abs(length))
    return tuple(corner), tuple(size)  # type: ignore[return-value]


def _read_region(region: Compound, at: XYZ, size: XYZ, out: Loaded, trouble: dict[str, int]) -> None:
    palette = _get(region, "BlockStatePalette", List)
    if not 1 <= len(palette) <= MAX_IDS:
        raise LitematicError(f"a palette of {len(palette)} states")
    packed = _get(region, "BlockStates", np.ndarray)
    bits = _bits(len(palette))
    if packed.dtype != np.int64 or len(packed) != -(-_volume(size) * bits // 64):
        raise LitematicError(f"its block data does not fit a region of {_by(size)} blocks")
    ids = np.zeros(len(palette), np.uint16)
    notes: dict[int, str] = {}
    for i, entry in enumerate(palette):
        state, note = _known_state(_entry_text(entry))
        ids[i] = out.states.id(state)
        if note:
            notes[i] = note

    layer, blocks = size[0] * size[2], 0
    for start, layers in _slabs(at[1], size[1]):
        index = _unpack(packed, bits, start * layer, layers * layer)
        if index.max() >= len(palette):
            raise LitematicError("its block data points outside its palette")
        if notes:
            counts = np.bincount(index, minlength=len(palette))
            for i, note in notes.items():
                trouble[note] = trouble.get(note, 0) + int(counts[i])
        slab = ids[index].reshape(layers, size[2], size[0])
        blocks += int(np.count_nonzero(slab))
        if blocks > MAX_BLOCKS or len(out.blocks) > MAX_SECTIONS:
            raise LitematicError(f"it unpacks to more than {MAX_BLOCKS:,} blocks, or they lie too far apart")
        for key, section in SectionMap.from_dense(slab, (at[0], at[1] + start, at[2])).sections.items():
            under = out.blocks.sections.get(key)
            out.blocks.put(key, section if under is None else np.where(section, section, under))

    try:
        out.block_entities += [_moved_block_entity(e, at) for e in region.get("TileEntities", ())]
        out.entities += [_moved_entity(e, at) for e in region.get("Entities", ())]
    except KeyError, TypeError, IndexError, NbtError:
        raise LitematicError("a block entity or entity in it has no proper position") from None


def _known_state(text: str) -> tuple[str, str]:
    """The canonical state, and what had to be changed about it."""
    registry = Registry.load()
    try:
        return registry.canonical(text), ""
    except StateError as error:
        block, props = parse(text)
        if not registry.known(block):
            return "minecraft:air", f"left out: {error}"
        allowed = registry.props(block)
        kept = {k: v for k, v in props.items() if v in allowed.get(k, ())}
        state = registry.canonical(fmt(block, kept))
        return state, f"changed from {text} to {state}: {error.message}"


def _entry_text(entry: Any) -> str:
    if not isinstance(entry, dict):
        raise LitematicError("a palette entry is not a block state")
    props = entry.get("Properties", {})
    if not isinstance(props, dict) or not all(isinstance(v, str) for v in props.values()):
        raise LitematicError("a palette entry has properties that are not text")
    try:
        return fmt(*parse(fmt(_get(entry, "Name", str), props)))
    except StateError as error:
        raise LitematicError(f"its palette is damaged: {error.message}") from None


def _get(compound: Compound, key: str, kind: type) -> Any:
    value = compound.get(key)
    if not isinstance(value, kind):
        raise LitematicError(
            f"no {key} where a litematic has one" if value is None else f"{key} is of a wrong type"
        )
    return value


# ---------------------------------------------------------------- writing


def _check_same(
    back: Loaded,
    blocks: SectionMap,
    origin: XYZ,
    size: XYZ,
    index: np.ndarray,
    states: Table,
    used: list[int],
    region: Compound,
) -> None:
    """Raise unless the file that was just written holds this build, cell for cell."""
    place = {states[i]: int(index[i]) for i in used} | {states[0]: 0}
    if back.size != size or set(back.states.names) != set(place):
        raise LitematicError(
            "the written file came back with another size or other blocks; nothing was saved"
        )
    back_index = np.array([place[name] for name in back.states.names], np.uint16)
    for start, layers in _slabs(0, size[1]):
        top = start + layers - 1
        ours = blocks.dense(
            (origin[0], origin[1] + start, origin[2]),
            (origin[0] + size[0] - 1, origin[1] + top, origin[2] + size[2] - 1),
        )
        theirs = back.blocks.dense((0, start, 0), (size[0] - 1, top, size[2] - 1))
        if not np.array_equal(index[ours], back_index[theirs]):
            raise LitematicError("the written file came back with different blocks; nothing was saved")
    extras = {"tiles": List(back.block_entities, 10), "entities": List(back.entities, 10)}
    if nbt.encode(extras) != nbt.encode({"tiles": region["TileEntities"], "entities": region["Entities"]}):
        raise LitematicError("the written file came back with different block entities; nothing was saved")


def _palette_entry(state: str) -> Compound:
    block, props = parse(state)
    return {"Name": block, "Properties": props} if props else {"Name": block}


def _xyz(v: XYZ) -> Compound:
    return {axis: Int(n) for axis, n in zip("xyz", v, strict=True)}


# ---------------------------------------------------------------- shared


def _by(size: XYZ) -> str:
    return " x ".join(f"{n:,}" for n in size)


def _volume(size: XYZ) -> int:
    return size[0] * size[1] * size[2]


def _check_size(size: XYZ, cells: int) -> None:
    if size[0] * size[2] > MAX_LAYER or cells > MAX_CELLS:
        raise LitematicError(
            f"{_by(size)} is too big: a litematic stores every cell of its box, air too, and this handles "
            f"{MAX_CELLS:,} cells, {MAX_LAYER:,} in a layer"
        )


def _bits(palette_size: int) -> int:
    return max(2, (palette_size - 1).bit_length())


def _slabs(y: int, height: int) -> Iterator[tuple[int, int]]:
    """(first layer, layers) pieces of at most 16 layers that end where sections end, for a box that starts
    at height `y`."""
    start = 0
    while start < height:
        layers = min(16 - (y + start) % 16, height - start)
        yield start, layers
        start += layers


def _pack_all(blocks: SectionMap, origin: XYZ, size: XYZ, index: np.ndarray, bits: int) -> np.ndarray:
    layer = size[0] * size[2]
    out = np.zeros(-(-_volume(size) // 64) * bits, np.uint64)
    for start, layers in _slabs(origin[1], size[1]):
        slab = blocks.dense(
            (origin[0], origin[1] + start, origin[2]),
            (origin[0] + size[0] - 1, origin[1] + start + layers - 1, origin[2] + size[2] - 1),
        )
        _pack_into(out, index[slab].ravel(), bits, start * layer)
    return out[: -(-_volume(size) * bits // 64)].view(np.int64)


def _pack_into(out: np.ndarray, cells: np.ndarray, bits: int, start: int) -> None:
    """Put cells into the packed numbers, the first at cell number `start`."""
    before = start % 64
    groups = np.pad(cells, (before, -(before + len(cells)) % 64)).reshape(-1, 64).astype(np.uint64)
    words = out[start // 64 * bits :][: len(groups) * bits].reshape(-1, bits)
    for i in range(64):
        word, shift = divmod(i * bits, 64)
        words[:, word] |= groups[:, i] << np.uint64(shift)
        if shift + bits > 64:
            words[:, word + 1] |= groups[:, i] >> np.uint64(64 - shift)


def _unpack(packed: np.ndarray, bits: int, start: int, count: int) -> np.ndarray:
    """`count` cells from cell number `start` on."""
    first, last = start // 64, -(-(start + count) // 64)
    words = packed[first * bits : last * bits].view(np.uint64)
    words = np.pad(words, (0, (last - first) * bits - len(words))).reshape(-1, bits)
    out = np.empty((len(words), 64), np.uint16)
    mask = np.uint64((1 << bits) - 1)
    for i in range(64):
        word, shift = divmod(i * bits, 64)
        cell = words[:, word] >> np.uint64(shift)
        if shift + bits > 64:
            cell |= words[:, word + 1] << np.uint64(64 - shift)
        out[:, i] = cell & mask
    return out.reshape(-1)[start - first * 64 :][:count]


def _moved_block_entity(entity: Compound, by: XYZ) -> Compound:
    return entity | {axis: Int(entity[axis] + d) for axis, d in zip("xyz", by, strict=True)}


def _moved_entity(entity: Compound, by: XYZ) -> Compound:
    """Paintings and item frames also carry the block they hang at."""
    moved = entity | {"Pos": List(Double(entity["Pos"][a] + by[a]) for a in range(3))}
    if "block_pos" in entity:
        moved["block_pos"] = (entity["block_pos"] + np.array(by)).astype(np.int32)
    return moved
