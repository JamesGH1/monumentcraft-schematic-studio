"""Exact numbers about a build, for a model that can't count blocks in a picture.

Everything works on one array of ids over the tightest box, so 1.4 million blocks take a fraction of a second.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from .grid import Box, SectionMap, Table
from .states import SIDES, Registry, fmt, split
from .transform import turn

AXES = "xyz"
MAX_CELLS = 100_000_000
"""Cells of the box, air too, at 2 bytes each. The rest of the work goes level by level."""
TOP_PIECES = 8
EXAMPLES = 5
NOWHERE = -(2**60)


def measure(blocks: SectionMap, states: Table, box: Box | None = None) -> dict:
    """Size, blocks by level, symmetry, and pieces that touch nothing else.

    `box` measures only that part. Coordinates in the answer are the design's own."""
    found = _dense(blocks, box)
    if found is None:
        return {"blocks": 0}
    ids, low = found
    size = [ids.shape[2], ids.shape[0], ids.shape[1]]
    per_level = np.array([np.count_nonzero(level) for level in ids])
    counts = sum(np.bincount(level.ravel(), minlength=len(states)) for level in ids)
    counts[0] = 0
    return {
        "blocks": int(per_level.sum()),
        "box": [*low, *(n + s - 1 for n, s in zip(low, size, strict=True))],
        "levels": _levels(per_level, low[1]),
        "symmetry": {axis: _symmetry(ids, states, low, axis, np.flatnonzero(counts)) for axis in "xz"},
        "pieces": _pieces(ids, states, low),
    }


def profile(blocks: SectionMap, axis: str, box: Box | None = None) -> list[list[int]]:
    """The outline slice by slice along `axis` ("x", "y" or "z"): first and last slice, then the lowest and
    highest block in each of the two other directions. Slices in a row with the same outline share a line."""
    if axis not in AXES:
        raise ValueError(f"axis must be x, y or z, not {axis!r}")
    found = _dense(blocks, box)
    others = [a for a in AXES if a != axis]
    rows: list[list[int]] = []
    if found is not None:
        ids, low = found
        used = ids != 0
        spans = []
        for other in others:
            gone = next(a for a in others if a != other)
            shadow = used.any(axis=_dim(gone))  # what is left: `axis` and `other`, in the order y z x
            if _dim(axis) > _dim(other):
                shadow = shadow.T
            start = low[AXES.index(other)]
            spans += [
                start + shadow.argmax(axis=1),
                start + shadow.shape[1] - 1 - shadow[:, ::-1].argmax(axis=1),
            ]
        table = np.stack(spans, axis=1)
        table[~used.any(axis=tuple(_dim(a) for a in others))] = NOWHERE
        first = low[AXES.index(axis)]
        for a, b in _runs(table):
            if table[a, 0] != NOWHERE:
                rows.append([first + a, first + b, *table[a].tolist()])
    return rows


def find(blocks: SectionMap, states: Table, what: str, limit: int = 50) -> dict:
    """Where a block is, lowest first. `what` is an id (`lantern`) or an id with the properties that matter
    (`oak_stairs[facing=north]`)."""
    block = split(Registry.load().canonical(what))[0]
    props = split(what)[1].items()
    wanted = np.array([found == block and props <= has.items() for found, has in map(split, states.names)])
    wanted[0] = False
    hits = SectionMap({key: s for key, s in blocks.sections.items() if wanted[s].any()})
    positions, ids = hits.cells()
    positions = positions[wanted[ids]]
    order = np.lexsort((positions[:, 0], positions[:, 2], positions[:, 1]))
    answer: dict = {"count": len(positions), "positions": positions[order[:limit]].tolist()}
    if len(positions):
        answer["box"] = [*positions.min(axis=0).tolist(), *positions.max(axis=0).tolist()]
    return answer


def _dim(axis: str) -> int:
    """Where x, y or z is in an array of [y, z, x]."""
    return "yzx".index(axis)


def _dense(blocks: SectionMap, box: Box | None) -> tuple[np.ndarray, list[int]] | None:
    """Ids [y, z, x] over the tightest box, and its lowest corner x y z. None when there is nothing."""
    whole = blocks.box()
    if whole is None:
        return None
    if box is not None:
        ends = [(max if a < 3 else min)(whole[a], box[a]) for a in range(6)]
        whole = tuple(ends)  # type: ignore[assignment]
    size = [whole[a + 3] - whole[a] + 1 for a in range(3)]
    if min(size) <= 0:
        return None
    if size[0] * size[1] * size[2] > MAX_CELLS:
        raise ValueError(
            f"{size[0]} x {size[1]} x {size[2]} is too much to measure at once; give a smaller box"
        )
    ids = blocks.dense(whole[:3], whole[3:])
    if box is None:
        return ids, list(whole[:3])
    used = ids != 0
    if not used.any():
        return None
    spans = [np.flatnonzero(used.any(axis=other)) for other in ((1, 2), (0, 2), (0, 1))]
    ids = ids[tuple(slice(s[0], s[-1] + 1) for s in spans)]
    y, z, x = (int(s[0]) for s in spans)
    return ids, [whole[0] + x, whole[1] + y, whole[2] + z]


def _runs(rows: np.ndarray) -> list[tuple[int, int]]:
    """First and last index of every stretch of equal rows."""
    changes = np.flatnonzero((rows[1:] != rows[:-1]).any(axis=1)) + 1
    return list(zip([0, *changes.tolist()], [*(changes - 1).tolist(), len(rows) - 1], strict=True))


def _levels(per_level: np.ndarray, low: int) -> dict[str, int]:
    """Blocks per y; neighbouring levels with the same number share an entry like `4..9`."""
    return {
        str(low + a) if a == b else f"{low + a}..{low + b}": int(per_level[a])
        for a, b in _runs(per_level[:, None])
    }


def _symmetry(ids: np.ndarray, states: Table, low: Sequence[int], axis: str, used: np.ndarray) -> dict:
    """How much of the build is its own mirror image across the middle of the box. Stairs, doors and fences
    count as equal when they are mirrored too."""
    numbers = {"": 0}
    look, mirrored = np.zeros((2, len(states)), np.int32)
    for i in used.tolist():
        look[i] = numbers.setdefault(_look(states[i]), len(numbers))
        mirrored[i] = numbers.setdefault(_look(turn(states[i], 0, axis)), len(numbers))
    either = wrong = 0
    examples, corners = [], []
    for y, level in enumerate(ids):  # one at a time: a copy of everything would be as big as the build
        image = np.flip(level, axis=_dim(axis) - 1)
        different = look[level] != mirrored[image]
        either += np.count_nonzero((level != 0) | (image != 0))
        wrong += np.count_nonzero(different)
        spots = np.argwhere(different)
        if len(spots):
            corners += [_at((y, *spots.min(axis=0)), low), _at((y, *spots.max(axis=0)), low)]
        for z, x in spots[: EXAMPLES - len(examples)].tolist():
            image_of = turn(states[image[z, x]], 0, axis)
            examples.append({"at": _at((y, z, x), low), "is": states[level[z, x]], "should_be": image_of})
    middle = low[AXES.index(axis)] + (ids.shape[_dim(axis)] - 1) / 2
    answer: dict = {"middle": middle, "matching": round(1 - wrong / either, 4)}
    if wrong:
        box = [*np.min(corners, axis=0).tolist(), *np.max(corners, axis=0).tolist()]
        answer |= {"different": int(wrong), "box": box, "mismatches": examples}
    return answer


def _look(state: str) -> str:
    """One name for states of the same shape: a corner made by stairs has two, one from either side of it."""
    block, props = split(state)
    corner, _, hand = props.get("shape", "").partition("_")
    if hand == "right" and corner in ("outer", "inner") and props.get("facing") in SIDES:
        props["shape"] = f"{corner}_left"
        props["facing"] = SIDES[(SIDES.index(props["facing"]) + 1) % 4]
    return fmt(block, props)


def _at(cell: Sequence[int], low: Sequence[int]) -> list[int]:
    y, z, x = map(int, cell)
    return [low[0] + x, low[1] + y, low[2] + z]


def _pieces(ids: np.ndarray, states: Table, low: Sequence[int]) -> dict:
    """Groups of blocks joined side to side. More than one means something floats free of the biggest."""
    # An empty border keeps the end of one line apart from the start of the next.
    shape = high, depth, width = ids.shape[0], ids.shape[1] + 1, ids.shape[2] + 1
    edges = np.concatenate(
        [
            y * depth * width + np.flatnonzero(np.diff(np.pad(ids[y] != 0, (0, 1)).ravel(), prepend=False))
            for y in range(high)
        ]
    )
    starts, ends = edges[::2], edges[1::2] - 1  # stretches of blocks along x
    joined = [_overlaps(starts, ends, step) for step in (width, width * depth)]
    piece = _components(len(starts), *(np.concatenate(side) for side in zip(*joined, strict=True)))
    names, piece = np.unique(piece, return_inverse=True)
    sizes = np.bincount(piece, weights=ends - starts + 1).astype(int)
    order = np.argsort(-sizes, kind="stable")
    answer: dict = {"count": len(names), "biggest": int(sizes[order[0]])}
    if len(names) > 1:
        answer["others"] = []
        for number in order[1 : TOP_PIECES + 1]:
            mine = piece == number
            corner = np.stack(np.unravel_index(starts[mine], shape))
            far = np.stack(np.unravel_index(ends[mine], shape))
            first = tuple(corner[:, 0])
            answer["others"].append(
                {
                    "blocks": int(sizes[number]),
                    "box": [*_at(corner.min(axis=1), low), *_at(far.max(axis=1), low)],
                    "one_block": states[ids[first]],
                }
            )
    return answer


def _overlaps(starts: np.ndarray, ends: np.ndarray, step: int) -> tuple[np.ndarray, np.ndarray]:
    """Pairs of stretches that touch when one of them is moved on by `step` cells."""
    first = np.searchsorted(ends, starts + step)
    count = np.searchsorted(starts, ends + step, side="right") - first
    count = np.maximum(count, 0)
    one = np.repeat(np.arange(len(starts)), count)
    within = np.arange(len(one)) - np.repeat(np.cumsum(count) - count, count)
    return one, first[one] + within


def _components(count: int, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """For `count` things and pairs that belong together: the lowest member of each one's group."""
    label = np.arange(count)
    while True:
        la, lb = label[a], label[b]
        apart = la != lb
        if not apart.any():
            return label
        a, b, la, lb = a[apart], b[apart], la[apart], lb[apart]
        np.minimum.at(label, np.maximum(la, lb), np.minimum(la, lb))
        while (label[label] != label).any():
            label = label[label]
