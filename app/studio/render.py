"""Pictures of a build for the AI: one sheet with several labelled views, all at the same scale.

The GPU draws them. When that fails, or the build is too big for it, every block becomes a flat colour instead,
and the caption says so.
"""

from __future__ import annotations

import io
import math
from collections.abc import Callable, Iterable, Sequence

import numpy as np
from PIL import Image, ImageDraw

from .actors import PERSON
from .assets import Assets
from .design import NO_CELLS
from .drawing import Scene, flat_picture, gpu_pictures, scene_of, stand_in
from .grid import SIZE, Box, SectionMap, Table
from .states import split
from .tool_specs import VIEWS
from .views import FONT, GAP, LINE, Cut, Tile, View, best_layout, parse_view

MIN_PIXELS, MAX_PIXELS = 384, 1024
MAX_FACES = 1_000_000
"""The GPU gets no more open block sides than this: about 1 GB in the drawing process. The Olympic at 4:1, 11
million blocks, has half as many."""
MIN_GLASS_SCALE = 4
"""Pixels per block. Any smaller, and what didn't change is a tangle of glass edges in a picture of changes."""
INK = (25, 30, 38)

ADDED, REMOVED, CHANGED, HIS, SAME = 1, 2, 3, 4, 5
DIFF_BLOCKS = (
    "minecraft:air",
    "minecraft:lime_concrete",
    "minecraft:red_concrete",
    "minecraft:purple_concrete",
    "minecraft:yellow_concrete",
    "minecraft:glass",
)
"""The blocks nearest to the colours of the page (web/src/review.ts), so that James and the AI speak of the same
picture."""


def sheet(
    blocks: SectionMap, states: Table, views: Sequence[str], size: int = MAX_PIXELS, box: Box | None = None
) -> bytes:
    """A PNG at most `size` pixels wide and high. `box` draws only that part of the build."""
    whole = blocks.box()
    if whole is None:
        raise ValueError("there are no blocks to draw")
    parsed = _parsed(views)
    solid = np.array([Assets.load().model(name)["solid"] == 63 for name in states.names])
    for view in parsed:
        if view.eye and solid[there := blocks.get(*view.eye)]:
            spot = " ".join(map(str, view.eye))
            raise ValueError(f"the eye at {spot} is inside a block ({states[there]}); move it into the open")
    box = box or whole
    return _drawn(
        _cropped(blocks, box), lambda part: scene_of(part, solid), states.names, parsed, size, box, _size(box)
    )


def diff_sheet(
    before: SectionMap,
    after: SectionMap,
    views: Sequence[str],
    size: int = MAX_PIXELS,
    box: Box | None = None,
    his: np.ndarray | None = None,
) -> bytes:
    """What changed: added blocks green, removed red, changed violet, the cells `his` yellow (James's hand edits
    that would go), the rest as glass. Both maps must use the same table of states. Without a `box` it shows the
    changes and a little around them."""
    parsed = _parsed(views)
    kinds, counts = _changes(before, after, NO_CELLS if his is None else his)
    if not any(counts):
        raise ValueError("no block looks different, so there is nothing to draw")
    box = box or _around(kinds)
    names = "added (green)", "removed (red)", "changed (violet)", f"of {PERSON}'s hand edits (yellow)"
    header = ", ".join(
        f"{n:,} {name}" for n, name in zip(counts, names, strict=True) if n or name != names[3]
    )
    header += "; "
    return _drawn(
        _cropped(kinds, box), _diff_scene, DIFF_BLOCKS, parsed, size, box, header + _size(box), SAME
    )


def _changes(before: SectionMap, after: SectionMap, his: np.ndarray) -> tuple[SectionMap, list[int]]:
    """Every block as ADDED, REMOVED, CHANGED, HIS or SAME; and how many of the first four."""
    marked = SectionMap()
    marked.set_many(his, 1)
    out, empty = SectionMap(), np.zeros(SIZE**3, np.uint16)
    counts = np.zeros(SAME + 1, np.int64)
    for key in before.sections.keys() | after.sections.keys():
        old, new = before.sections.get(key, empty), after.sections.get(key, empty)
        kind = np.select(
            [old == new, marked.sections.get(key, empty) != 0, old == 0, new == 0],
            [np.where(old == 0, 0, SAME), HIS, ADDED, REMOVED],
            CHANGED,
        )
        counts += np.bincount(kind, minlength=SAME + 1)
        out.put(key, kind.astype(np.uint16))
    return out, counts[ADDED:SAME].tolist()


def _changed_only(kinds: SectionMap) -> SectionMap:
    out = SectionMap()
    for key, section in kinds.sections.items():
        out.put(key, np.where(section == SAME, 0, section).astype(np.uint16))
    return out


def _around(kinds: SectionMap) -> Box:
    near, whole = _changed_only(kinds).box(), kinds.box()
    assert near and whole
    margin = max(4, max(near[a + 3] - near[a] for a in range(3)) // 4)
    low = [max(near[a] - margin, whole[a]) for a in range(3)]
    return (*low, *(min(near[a] + margin, whole[a]) for a in range(3, 6)))  # type: ignore[return-value]


def _diff_scene(kinds: SectionMap) -> Scene:
    """All that changed, however deep inside. Of the rest only the outside: it is drawn as glass, and glass with
    nothing but blocks around it would cost millions of invisible sides."""
    anything = np.arange(SAME + 1) > 0
    changed, everything = scene_of(_changed_only(kinds), anything), scene_of(kinds, anything)
    same = everything.ids == SAME
    return Scene(
        np.concatenate([changed.positions, everything.positions[same]]),
        np.concatenate([changed.ids, everything.ids[same]]),
        np.concatenate([changed.covered, everything.covered[same]]),
    )


def _parsed(views: Sequence[str]) -> list[View]:
    if not views:
        raise ValueError(f"name at least one view: {VIEWS}")
    return [parse_view(view) for view in views]


def _size(box: Box) -> str:
    size = " x ".join(str(box[a + 3] - box[a] + 1) for a in range(3))
    spans = ", ".join(f"{'xyz'[a]} {box[a]}..{box[a + 3]}" for a in range(3))
    return f"{size} blocks (x y z): {spans}"


# cutting


def _cropped(blocks: SectionMap, box: Box) -> SectionMap:
    out = {}
    for key, section in blocks.sections.items():
        low = [max(box[a] - key[a] * SIZE, 0) for a in range(3)]
        high = [min(box[a + 3] - key[a] * SIZE, SIZE - 1) + 1 for a in range(3)]
        if any(a >= b for a, b in zip(low, high, strict=True)):
            continue
        if low != [0, 0, 0] or high != [SIZE] * 3:
            part = tuple(slice(low[a], high[a]) for a in (1, 2, 0))
            whole, section = section.reshape(SIZE, SIZE, SIZE), np.zeros((SIZE, SIZE, SIZE), np.uint16)
            section[part] = whole[part]
            section = section.reshape(-1)
        out[key] = section
    return SectionMap(out)


def _kept(blocks: SectionMap, box: Box, cut: Cut) -> SectionMap:
    if cut is None:
        return blocks
    axis, last = cut
    if not box[axis] <= last <= box[axis + 3]:
        raise ValueError(
            f"slice {'xyz'[axis]}={last} is outside the picture, which goes from {box[axis]} to {box[axis + 3]}"
        )
    return _cropped(blocks, (*box[: axis + 3], last, *box[axis + 4 :]))  # type: ignore[arg-type]


# putting it together


def _drawn(
    blocks: SectionMap,
    visible: Callable[[SectionMap], Scene],
    states: Sequence[str],
    views: Sequence[View],
    size: int,
    box: Box,
    header: str,
    context: int = 0,
) -> bytes:
    if not any(section.any() for section in blocks.sections.values()):
        raise ValueError("there are no blocks in that box")
    tiles = best_layout(views, box, max(MIN_PIXELS, min(size, MAX_PIXELS)))
    scenes = {cut: visible(_kept(blocks, box, cut)) for cut in dict.fromkeys(view.cut for view in views)}
    notes = [header] if all(view.eye for view in views) else [header, f"{tiles[0].scale:.3g} px per block"]
    looks_around = any(view.eye for view in views)
    problem = ""
    if sum(scene.faces for scene in scenes.values()) > MAX_FACES:
        problem = "too much for the GPU"
    elif context and tiles[0].scale < MIN_GLASS_SCALE and not looks_around:
        problem = "it is small, and so nothing hides a change"
    if not problem:
        try:
            pictures = gpu_pictures(tiles, scenes, states)
            notes += _stand_ins(scenes.values(), states)
        except OSError as error:
            problem = f"no GPU picture: {error}"
    if problem:
        if looks_around:
            raise ValueError(
                f"an eye view can't be drawn ({problem}); give a smaller box, or use other views"
            )
        pictures = [flat_picture(tile, scenes[tile.view.cut], states, context) for tile in tiles]
        notes.append(f"flat colours ({problem})")
    return _put_together(tiles, pictures, "; ".join(notes))


def _stand_ins(scenes: Iterable[Scene], states: Sequence[str]) -> list[str]:
    used = sorted({int(i) for scene in scenes for i in np.unique(scene.ids)})
    plain = sorted({split(states[i])[0].removeprefix("minecraft:") for i in used if stand_in(states[i])})
    if not plain:
        return []
    more = f" and {len(plain) - 5} more" if len(plain) > 5 else ""
    return [f"drawn as plain cubes: {', '.join(plain[:5])}{more}"]


def _put_together(tiles: Sequence[Tile], pictures: Sequence[np.ndarray], footer: str) -> bytes:
    width = max(
        max(tile.left + max(tile.width, FONT.getlength(tile.view.caption)) for tile in tiles) + GAP, 400
    )
    lines = _wrapped(footer, width - 2 * GAP)
    bottom = max(tile.top + tile.height for tile in tiles) + GAP
    page = Image.new("RGB", (math.ceil(width), bottom + len(lines) * LINE + GAP), "white")
    draw = ImageDraw.Draw(page)
    for tile, picture in zip(tiles, pictures, strict=True):
        page.paste(Image.fromarray(picture), (tile.left, tile.top))
        draw.text((tile.left, tile.top - LINE + 1), tile.view.caption, INK, FONT)
    for i, line in enumerate(lines):
        draw.text((GAP, bottom + i * LINE), line, INK, FONT)
    out = io.BytesIO()
    page.quantize(256, dither=Image.Dither.NONE).save(out, "PNG", optimize=True)
    return out.getvalue()


def _wrapped(text: str, width: float) -> list[str]:
    lines = [""]
    for word in text.split(" "):
        longer = f"{lines[-1]} {word}".strip()
        if FONT.getlength(longer) > width:
            lines.append(word)
        else:
            lines[-1] = longer
    return lines
