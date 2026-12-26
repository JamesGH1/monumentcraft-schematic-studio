"""Works out what auto values (`~id[...]`) take from their neighbours, by the rules of Minecraft 26.1.2.

- stairs `shape`: from the stairs behind and in front.
- fence gate `in_wall`: a wall at either end.
- fences, panes, bars, walls: a side joins a neighbour of its own family, a gate that lies in line, or any
  solid face. Leaves, pumpkins, melons, shulker boxes and barriers are solid but never joined.
- wall sides are `tall` where the block above rests on them, and the post stands at ends and corners, under
  another post, or under something that rests on it.

So stairs come first, then fences and panes, then walls from the top down; nothing else depends on anything.
Which faces are solid and what a block rests on is read from `data/block_facts_*.json`: Minecraft's own answer
for every state (`data/BlockFacts.java`). Two things it cannot tell: a block of a mod has no known shape, so
nothing joins it; and the game shifts bamboo and pointed dripstone a little by their place in the world, so a
wall under one of those may differ there.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable
from functools import cache, lru_cache
from itertools import product

import numpy as np

from .config import MINECRAFT
from .grid import CELLS, Key, SectionMap, Table, positions
from .states import DATA, SIDES, Registry, fmt, parse

# What decides connections, per value. Sides count 0 to 3 as in SIDES: north, east, south, west.
_FACTS = np.dtype(
    [
        ("auto", "u1"),  # one of the kinds below, or 0 when the value is exact
        ("family", "u1"),  # which bits of `joined` concern this block when it looks for neighbours
        ("facing", "u1"),
        ("stairs", "i1"),  # facing * 2 + (1 at the top half), -1 for anything but stairs
        ("wall", "?"),
        ("post", "?"),  # a wall with its post up
        ("rests", "u1"),  # what it covers of a wall below: bits 0-3 the sides, bit 4 the post
        ("joined", "u2"),  # bit family * 4 + side: a neighbour of that family at that side joins this block
    ]
)
_NO_BLOCK = (0, 0, 0, -1, False, False, 0, 0)
_STAIRS, _GATE, _SIDED, _WALL = 1, 2, 3, 4
_WOOD_FENCE, _BRICK_FENCE, _PANE, _WALLS = range(4)
_SHAPES = ("straight", "outer_left", "outer_right", "inner_left", "inner_right")
_AROUND = np.array([(0, 0, -1), (1, 0, 0), (0, 0, 1), (-1, 0, 0)], np.int32)
_UP = np.array((0, 1, 0), np.int32)


def settle(
    raw: SectionMap, values: Table, states: Table, keys: Iterable[Key] | None = None
) -> dict[Key, np.ndarray]:
    """Final sections (ids into `states`, 0 = air) for the given sections, or for all of them.

    `raw` holds ids into `values`: exact states, copied as they are, or auto values `~id[...]`.
    A section with nothing in it comes back as all zeros. The result for a section never depends on which
    other sections are asked for."""
    asked = {key: raw.sections.get(key) for key in (raw.sections if keys is None else keys)}
    present = {key: section for key, section in asked.items() if section is not None}
    facts = _facts_of(values)
    is_auto = facts["auto"] > 0
    used = np.zeros(len(values), bool)
    for section in present.values():
        used[section] = True
    used[0] = False
    final = np.zeros(len(values), np.uint16)
    for i in np.flatnonzero(used & ~is_auto):
        final[i] = states.id(values[i])

    out = {key: np.zeros(CELLS, np.uint16) if s is None else final[s] for key, s in asked.items()}
    if not (used & is_auto).any():
        return out
    cells = {key: index for key, s in present.items() if len(index := np.flatnonzero(is_auto[s]))}
    pos = np.concatenate([positions(key, index) for key, index in cells.items()])
    value = np.concatenate([present[key][index] for key, index in cells.items()])
    texts, which = _World(raw, values, facts).finished(pos, value)
    ids = states.ids(texts)[which]
    start = 0
    for key, index in cells.items():
        out[key][index] = ids[start : start + len(index)]
        start += len(index)
    return out


def affected(raw: SectionMap, values: Table, changed: set[Key]) -> set[Key]:
    """Every section whose final states can differ after the raw content of `changed` sections changed.

    `raw` is the content after the change. A side reaches two cells at most (a fence joins stairs whose shape
    comes from the stairs beyond), so the nearest edges of the sections around count; and a wall passes a
    change down its column."""
    facts = _facts_of(values)
    is_auto, is_wall = facts["auto"] > 0, facts["auto"] == _WALL
    out = set(changed)
    near = {-1: slice(14, 16), 0: slice(None), 1: slice(0, 2)}
    for x, y, z in changed:
        for dx, dz in product(near, near):
            section = raw.sections.get((x + dx, y, z + dz))
            if section is not None and is_auto[section.reshape(16, 16, 16)[:, near[dz], near[dx]]].any():
                out.add((x + dx, y, z + dz))
    for x, y, z in list(out):
        reached = np.ones(256, bool)  # the columns, seen from above, that carry the change down
        while reached.any():
            y -= 1
            section = raw.sections.get((x, y, z))
            if section is None:
                break
            walls = is_wall[section].reshape(16, 256)
            reached &= walls[15]
            if reached.any():
                out.add((x, y, z))
            reached &= walls.all(axis=0)
    return out


class _World:
    """Answers for lists of cells. A cell's `code` is a small number for the properties it takes from its
    neighbours, 0 for exact values; `_exact_text` spells it out."""

    def __init__(self, raw: SectionMap, values: Table, facts: np.ndarray):
        self.raw, self.values, self.facts = raw, values, facts

    def finished(self, pos: np.ndarray, value: np.ndarray) -> tuple[list[str], np.ndarray]:
        """The different exact states these cells end up with, and which of them each cell has."""
        pairs, which = np.unique(value.astype(np.int64) << 8 | self._codes(pos, value), return_inverse=True)
        return [_exact_text(self.values[p >> 8], p & 255) for p in pairs.tolist()], which

    def _final_facts(self, pos: np.ndarray, value: np.ndarray) -> np.ndarray:
        """Facts of the finished blocks at these cells."""
        out = self.facts[value]
        rows = np.flatnonzero(out["auto"])
        if len(rows):
            texts, which = self.finished(pos[rows], value[rows])
            out[rows] = np.array([_facts(text) for text in texts], _FACTS)[which]
        return out

    def _codes(self, pos: np.ndarray, value: np.ndarray) -> np.ndarray:
        auto = self.facts["auto"][value]
        out = np.zeros(len(pos), np.int64)
        for kind, work in (
            (_STAIRS, self._stairs),
            (_GATE, self._gates),
            (_SIDED, self._sides),
            (_WALL, self._walls),
        ):
            rows = np.flatnonzero(auto == kind)
            if len(rows):
                out[rows] = work(pos[rows], self.facts[value[rows]])
        return out

    def _neighbours(self, pos: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Positions [N*4, 3] and raw values [N*4] of the cells to the north, east, south and west."""
        around = (pos[:, None, :] + _AROUND).reshape(-1, 3)
        return around, self.raw.get_many(around)

    def _stairs(self, pos: np.ndarray, own: np.ndarray) -> np.ndarray:
        near = self.facts["stairs"][self._neighbours(pos)[1]].reshape(-1, 4).astype(np.int64)
        row = np.arange(len(pos))
        me, facing = own["stairs"].astype(np.int64), own["facing"].astype(np.int64)

        def corner(at: np.ndarray, blocker_turn: int, left: int) -> np.ndarray:
            """The corner made with the stairs at side `at`, 0 if none: `left` or `left + 1`."""
            other = near[row, at]
            crossing = (other >= 0) & ((other ^ me) & 1 == 0) & ((other // 2 - facing) % 2 == 1)
            continues = near[row, (other // 2 + blocker_turn) % 4] == me  # a row of stairs stays straight
            turns_left = other // 2 == (facing - 1) % 4
            return np.where(crossing & ~continues, np.where(turns_left, left, left + 1), 0)

        outer = corner(facing, 2, _SHAPES.index("outer_left"))
        return np.where(outer > 0, outer, corner((facing + 2) % 4, 0, _SHAPES.index("inner_left")))

    def _gates(self, pos: np.ndarray, own: np.ndarray) -> np.ndarray:
        walls = self.facts["wall"][self._neighbours(pos)[1]].reshape(-1, 4)
        row, facing = np.arange(len(pos)), own["facing"]
        return walls[row, (facing + 1) % 4] | walls[row, (facing + 3) % 4]

    def _sides(self, pos: np.ndarray, own: np.ndarray) -> np.ndarray:
        return self._joins(pos, own["family"][:, None])

    def _joins(self, pos: np.ndarray, family: np.ndarray | int) -> np.ndarray:
        """Which sides join their neighbour, as bits."""
        around, value = self._neighbours(pos)
        joined = self.facts["joined"][value]
        stairs = np.flatnonzero(self.facts["auto"][value] == _STAIRS)  # the only auto blocks with solid faces
        if len(stairs):
            joined[stairs] = self._final_facts(around[stairs], value[stairs])["joined"]
        facing_us = (np.arange(4) + 2) % 4
        joins = joined.reshape(-1, 4) >> (family * 4 + facing_us) & 1
        return joins @ (1 << np.arange(4))

    def _walls(self, pos: np.ndarray, own: np.ndarray) -> np.ndarray:
        """A wall needs the finished wall above it, so whole stacks are worked out, top first."""
        stacks, group = self._stacks(pos)
        column_goes_on = np.r_[False, (stacks[1:] + _UP == stacks[:-1]).all(axis=1)]
        row = np.arange(len(stacks))
        depth = row - np.maximum.accumulate(np.where(column_goes_on, 0, row))
        joins = self._joins(stacks, _WALLS)

        rests, post = np.zeros(len(stacks), np.int64), np.zeros(len(stacks), bool)
        tops = np.flatnonzero(depth == 0)
        above = self._final_facts(stacks[tops] + _UP, self.raw.get_many(stacks[tops] + _UP))
        rests[tops], post[tops] = above["rests"], above["post"]
        code = np.zeros(len(stacks), np.int64)
        by_depth = np.argsort(depth, kind="stable")
        for rows in np.split(by_depth, np.cumsum(np.bincount(depth))[:-1]):
            if depth[rows[0]]:
                above = _wall_facts()[code[rows - 1]]
                rests[rows], post[rows] = above["rests"], above["post"]
            code[rows] = _wall_code(joins[rows], rests[rows], post[rows])
        return code[group]

    def _stacks(self, pos: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The given wall cells and every auto wall stacked on them, columns together and top first; and for
        each given cell its row in that list."""
        found, tip = [pos], pos
        while len(tip):
            order = np.lexsort((tip[:, 1], tip[:, 2], tip[:, 0]))
            tip = tip[order]
            tip = tip[np.r_[(tip[:-1] + _UP != tip[1:]).any(axis=1), True]] + _UP
            tip = tip[self.facts["auto"][self.raw.get_many(tip)] == _WALL]
            found.append(tip)
        cells = np.concatenate(found)
        order = np.lexsort((-cells[:, 1], cells[:, 2], cells[:, 0]))
        cells = cells[order]
        new = np.r_[True, (cells[1:] != cells[:-1]).any(axis=1)]
        group = np.empty(len(cells), np.int64)
        group[order] = np.cumsum(new) - 1
        return cells[new], group[: len(pos)]


def _wall_code(joins: np.ndarray, rests: np.ndarray, post_above: np.ndarray) -> np.ndarray:
    """Sides (0 none, 1 low, 2 tall) as digits in base 3, times two, plus one with the post up."""
    north, east, south, west = (((joins >> side) & 1) * (1 + ((rests >> side) & 1)) for side in range(4))
    end_or_corner = ((north > 0) != (south > 0)) | ((east > 0) != (west > 0)) | (joins == 0)
    tall_run = (north == 2) & (south == 2) | (east == 2) & (west == 2)
    up = post_above | end_or_corner | (~tall_run & (rests >> 4 & 1 > 0))
    return (north + 3 * east + 9 * south + 27 * west) * 2 + up


@lru_cache(1 << 16)
def _exact_text(value: str, code: int) -> str:
    """The exact state of an auto value whose neighbours gave this code."""
    if not value.startswith("~"):
        return value
    block, props = parse(value[1:])
    kind = Registry.load().kind_of(block)
    if kind == "stairs":
        props["shape"] = _SHAPES[code]
    elif kind == "fence_gate":
        props["in_wall"] = str(bool(code)).lower()
    elif kind == "wall":
        props["up"] = str(code % 2 == 1).lower()
        for i, side in enumerate(SIDES):
            props[side] = ("none", "low", "tall")[code // 2 // 3**i % 3]
    else:
        for i, side in enumerate(SIDES):
            props[side] = str(code >> i & 1 == 1).lower()
    return fmt(block, props)


@cache
def _wall_facts() -> np.ndarray:
    """Facts by wall code. All walls have the same shape."""
    texts = (_exact_text("~minecraft:cobblestone_wall[waterlogged=false]", code) for code in range(3**4 * 2))
    return np.array([_facts(text) for text in texts], _FACTS)


def _facts_of(values: Table) -> np.ndarray:
    return values.column(_facts, _NO_BLOCK, _FACTS)


@lru_cache(1 << 16)
def _facts(value: str) -> tuple:
    """One row of _FACTS. For an auto value, those the neighbours cannot change are right, the others unused."""
    registry = Registry.load()
    block, props = parse(value.removeprefix("~"))
    kind = registry.kind_of(block)
    if value.startswith("~"):
        props = registry.defaults(block) | props
    auto = {"stairs": _STAIRS, "fence_gate": _GATE, "fence": _SIDED, "pane": _SIDED, "wall": _WALL}
    brick = block == "minecraft:nether_brick_fence"
    family = {"fence": _BRICK_FENCE if brick else _WOOD_FENCE, "pane": _PANE, "wall": _WALLS}.get(kind)
    facing = SIDES.index(props["facing"]) if kind in ("stairs", "fence_gate") else 0

    shape = _shape_code(block, props)
    joined = 0
    for side in range(4):
        solid = shape >> side & 1
        in_line = kind == "fence_gate" and (facing - side) % 2 == 1
        for other, joins in (
            (_WOOD_FENCE, solid or in_line or family == _WOOD_FENCE),
            (_BRICK_FENCE, solid or in_line or family == _BRICK_FENCE),
            (_PANE, solid or family in (_PANE, _WALLS)),
            (_WALLS, solid or in_line or family in (_PANE, _WALLS)),
        ):
            joined |= bool(joins) << (other * 4 + side)
    return (
        auto[kind] if value.startswith("~") else 0,
        family or 0,
        facing,
        facing * 2 + (props["half"] == "top") if kind == "stairs" else -1,
        kind == "wall",
        kind == "wall" and props["up"] == "true",
        shape >> 4,
        joined,
    )


def _shape_code(block: str, props: dict[str, str]) -> int:
    """Bits 0-3: solid sides that fences may join. Bits 4-7: what it rests on of the sides of a wall below;
    bit 8: of its post."""
    row = _shapes().get(block)
    if row is None:
        return 0
    index = 0
    for name, allowed in zip(row["by"], row["values"], strict=True):
        index = index * len(allowed) + allowed.index(props[name])
    return row["codes"][index]


@cache
def _shapes() -> dict[str, dict]:
    """Rows of the facts file by block; a block that is missing there has code 0 in every state."""
    rows = json.loads((DATA / f"block_facts_{MINECRAFT}.json").read_text())["shapes"]
    assert all(len(row["codes"]) == math.prod(map(len, row["values"])) for row in rows)
    return {f"minecraft:{name}": row for row in rows for name in row["blocks"]}
