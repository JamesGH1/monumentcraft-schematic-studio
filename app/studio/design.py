"""What a design is made of, as plain data: parts, palettes, generators, and the hand layer above them.

Nothing in here is changed in place. An edit makes a new Design that shares everything it didn't touch,
so keeping an old one costs next to nothing.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from functools import cached_property
from itertools import compress, islice
from operator import is_, is_not
from typing import Any

import numpy as np

from .grid import CELLS, Box, Key, SectionMap, positions

NOTHING = "-"
"""Name of source value 0: no value at all here, which is not the same as air."""

EMPTY = np.zeros(CELLS, np.uint16)
EMPTY.flags.writeable = False
NONE = np.zeros(CELLS, bool)
NONE.flags.writeable = False
NO_CELLS = np.zeros((0, 3), np.int32)

MAIN = "main"
"""The palette every design starts with, and the last one a role is looked up in."""

REACH = 100_000
"""How far from the origin a coordinate may be."""

_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")

Palette = dict[str, dict[str, str]]

Cells = tuple[np.ndarray, np.ndarray, np.ndarray]
"""Hand edits side by side: value, what was underneath, and whether an AI made it."""


class DesignError(ValueError):
    """Something in a design, or in a change to it, is wrong. The message is meant to be read as it is."""


def check_name(name: Any, what: str) -> str:
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise DesignError(
            f"{name!r} is not a usable {what} name: use 1 to 64 small letters, digits, - and _, "
            "starting with a letter or digit"
        )
    return name


@dataclass(frozen=True)
class Part:
    """One building block of a design: a generator with parameters, or an imported file. Exactly one of the two."""

    generator: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    source: str | None = None
    """Name of the file in `imports/`, without its ending."""
    at: tuple[int, int, int] = (0, 0, 0)
    rotate: int = 0
    mirror: str | None = None
    palette: str | None = None
    """Its own palette, asked before the design's."""


@dataclass(frozen=True)
class Settings:
    name: str
    minecraft: str
    palette: str = MAIN
    ai_limit: int = 512
    area: Box | None = None
    """When set, the AI may only write inside it."""
    order: tuple[str, ...] = ()
    """Part ids, bottom to top."""


@dataclass(frozen=True)
class Hand:
    """Hand edits, as ids of source values. `values` is 0 where there is none; `expect` is what the parts
    gave there when the edit was made; `by_ai` is True where an AI made it. The others are James's."""

    values: SectionMap = field(default_factory=SectionMap)
    expect: SectionMap = field(default_factory=SectionMap)
    by_ai: SectionMap = field(default_factory=SectionMap)
    """Sections of bool, and only where an AI made any."""

    def section(self, key: Key) -> Cells:
        return (
            self.values.sections.get(key, EMPTY),
            self.expect.sections.get(key, EMPTY),
            self.by_ai.sections.get(key, NONE),
        )

    def with_sections(self, sections: Mapping[Key, Cells]) -> Hand:
        out = Hand(self.values.copy(), self.expect.copy(), self.by_ai.copy())
        for key, (values, expect, by_ai) in sections.items():
            out.values.put(key, values)
            out.expect.put(key, expect)
            out.by_ai.put(key, by_ai)
        return out

    def of(self, ai: bool) -> Iterator[tuple[Key, np.ndarray]]:
        """The cell numbers of James's edits, or of those the AIs made, section by section."""
        for key in sorted(self.values.sections):
            values, _, by_ai = self.section(key)
            index = np.flatnonzero((values != 0) & (by_ai == ai))
            if len(index):
                yield key, index


def unlike(a: Cells, b: Cells) -> np.ndarray:
    """Where two sets of hand edits differ in anything."""
    return (a[0] != b[0]) | (a[1] != b[1]) | (a[2] != b[2])


def picked(where: np.ndarray, a: Cells, b: Cells) -> Cells:
    """`a` where the mask says so, else `b`."""
    return np.where(where, a[0], b[0]), np.where(where, a[1], b[1]), np.where(where, a[2], b[2])


@dataclass(frozen=True)
class Design:
    settings: Settings
    parts: dict[str, Part] = field(default_factory=dict)
    palettes: dict[str, Palette] = field(default_factory=dict)
    generators: dict[str, str] = field(default_factory=dict)
    hand: Hand = field(default_factory=Hand)

    def with_entry(self, group: str, name: str, value: Any) -> Design:
        """The same design with one part, palette, generator or setting put in, or taken out when it is None."""
        if group == "settings":
            return replace(self, settings=replace(self.settings, **{name: value}))
        entries = {k: v for k, v in getattr(self, group).items() if k != name}
        if value is not None:
            entries[name] = value
        return replace(self, **{group: entries})

    def entry(self, group: str, name: str) -> Any:
        return getattr(self.settings, name) if group == "settings" else getattr(self, group).get(name)

    def uses(self, group: str, name: str) -> bool:
        """Does anything in the design still need this palette or generator?"""
        if group == "palettes":
            used = {MAIN, self.settings.palette, *(p.palette for p in self.parts.values())}
            return name in used
        return group == "generators" and any(p.generator == name for p in self.parts.values())


def integers(value: Any, count: int, what: str) -> tuple[int, ...]:
    """`count` whole numbers within reach of the origin, from JSON."""
    if (
        not isinstance(value, list | tuple)
        or len(value) != count
        or any(type(v) is not int or abs(v) > REACH for v in value)
    ):
        raise DesignError(f"{what} must be {count} whole numbers between -{REACH} and {REACH}, not {value!r}")
    return tuple(value)


def check_box(value: Any, what: str = "box") -> Box:
    x1, y1, z1, x2, y2, z2 = integers(value, 6, f"{what} [x1, y1, z1, x2, y2, z2]")
    return (min(x1, x2), min(y1, y2), min(z1, z2), max(x1, x2), max(y1, y2), max(z1, z2))


def check_turn(rotate: Any, mirror: Any) -> tuple[int, str | None]:
    if type(rotate) is not int or rotate not in (0, 90, 180, 270):
        raise DesignError(f"rotate must be 0, 90, 180 or 270, not {rotate!r}")
    if mirror not in (None, "x", "z"):
        raise DesignError(f'mirror must be null, "x" or "z", not {mirror!r}')
    return rotate, mirror


PART_FIELDS = ("generator", "params", "import", "at", "rotate", "mirror", "palette")


def part_from_json(fields: Any) -> Part:
    """Check the fields of a part file (or of a `part_put`) and make the part."""
    if not isinstance(fields, dict):
        raise DesignError("a part must be a JSON object")
    if unknown := fields.keys() - set(PART_FIELDS):
        raise DesignError(
            f"a part has no field {sorted(unknown)[0]!r}; it can have: {', '.join(PART_FIELDS)}"
        )
    generator, source = fields.get("generator"), fields.get("import")
    if (generator is None) == (source is None):
        raise DesignError('a part needs either "generator" or "import", and not both')
    params = fields.get("params") or {}
    if not isinstance(params, dict):
        raise DesignError('params must be a JSON object, like {"radius": 100}')
    try:
        json.dumps(params, allow_nan=False, ensure_ascii=False).encode()
    except (TypeError, ValueError) as e:
        raise DesignError(f"params can't be saved as JSON: {e}") from None
    if generator is not None:
        check_name(generator, "generator")
    else:
        found = re.fullmatch(r"imports/(.+)\.litematic", source) if isinstance(source, str) else None
        if not found:
            raise DesignError(f'import must look like "imports/<file>.litematic", not {source!r}')
        if params:
            raise DesignError("an imported part has no params")
        source = check_name(found[1], "import")
    palette = fields.get("palette")
    if palette is not None:
        check_name(palette, "palette")
    rotate, mirror = check_turn(fields.get("rotate", 0), fields.get("mirror"))
    at = integers(fields.get("at", (0, 0, 0)), 3, "at")
    return Part(generator, params, source, at, rotate, mirror, palette)


def part_to_json(part: Part) -> dict[str, Any]:
    what = (
        {"import": f"imports/{part.source}.litematic"}
        if part.source
        else {"generator": part.generator, "params": part.params}
    )
    place = {"at": list(part.at), "rotate": part.rotate, "mirror": part.mirror, "palette": part.palette}
    return what | place


GROUPS = ("generators", "palettes", "parts")
_SETTINGS = tuple(f for f in Settings.__dataclass_fields__ if f != "order")


@dataclass(frozen=True)
class CellDiff:
    """Hand cells of one section that differ: their index there, and what they held before and after."""

    index: np.ndarray
    old: Cells
    new: Cells


@dataclass(frozen=True)
class DesignDiff:
    """What one change wrote; enough to put it back."""

    entries: dict[tuple[str, str], tuple[Any, Any]]
    """(group, name) -> before, after. None means "didn't exist"."""
    order: tuple[tuple[str, ...], tuple[str, ...]]
    hand: dict[Key, CellDiff]

    def __bool__(self) -> bool:
        return bool(self.entries or self.hand or self.order[0] != self.order[1])

    @cached_property
    def hand_cells(self) -> int:
        return sum(len(d.index) for d in self.hand.values())

    def of_james(self, limit: int = 1) -> tuple[int, np.ndarray]:
        """How many hand edits of James's this replaced or removed, and where the first ones are: int32[N,3]."""
        count, where = 0, [NO_CELLS]
        for key in sorted(self.hand):
            cells = self.hand[key]
            index = cells.index[(cells.old[0] != 0) & ~cells.old[2]]
            if len(index) and count < limit:
                where.append(positions(key, index[: limit - count]))
            count += len(index)
        return count, np.concatenate(where)


def differing(a: SectionMap, b: SectionMap) -> set[Key]:
    """Sections that are not the very same array in both maps (so they may differ)."""
    if a is b:
        return set()
    old, new = a.sections, b.sections
    both = min(len(old), len(new))
    if all(map(is_, islice(old, both), new, strict=False)):
        # One came from the other by changing and adding sections, which keeps their order: then all of this
        # runs inside the interpreter, four times as fast. It is what every single edit waits for.
        changed = set(compress(new, map(is_not, new.values(), old.values(), strict=False)))
        return changed.union(islice(new, both, None), islice(old, both, None))
    return {k for k, s in new.items() if old.get(k) is not s} | (old.keys() - new.keys())


def differing_edits(a: Hand, b: Hand) -> set[Key]:
    if a is b:
        return set()
    return differing(a.values, b.values) | differing(a.expect, b.expect) | differing(a.by_ai, b.by_ai)


def _at(cells: Cells, index: np.ndarray) -> Cells:
    return cells[0][index], cells[1][index], cells[2][index]


def diff(old: Design, new: Design) -> DesignDiff:
    entries: dict[tuple[str, str], tuple[Any, Any]] = {}
    for group in GROUPS:
        before, after = getattr(old, group), getattr(new, group)
        if before is not after:
            for name in sorted(before.keys() | after.keys()):
                if before.get(name) != after.get(name):
                    entries[group, name] = before.get(name), after.get(name)
    for name in _SETTINGS:
        pair = getattr(old.settings, name), getattr(new.settings, name)
        if pair[0] != pair[1]:
            entries["settings", name] = pair

    hand = {}
    for key in differing_edits(old.hand, new.hand):
        before, after = old.hand.section(key), new.hand.section(key)
        index = np.flatnonzero(unlike(before, after)).astype(np.uint16)
        if len(index):
            hand[key] = CellDiff(index, _at(before, index), _at(after, index))
    return DesignDiff(entries, (old.settings.order, new.settings.order), hand)


@dataclass(frozen=True)
class Skipped:
    """What an undo left alone, because somebody changed it afterwards or still needs it."""

    cells: np.ndarray = field(default_factory=lambda: NO_CELLS)
    entries: tuple[str, ...] = ()


def revert(design: Design, change: DesignDiff) -> tuple[Design, Skipped]:
    """Put back what `change` replaced, only where the design still holds what it wrote."""
    left: list[str] = []
    removed: list[tuple[str, str]] = []
    out = design
    for (group, name), (old, new) in change.entries.items():
        if design.entry(group, name) != new:
            left.append(f"{group} {name}")
        elif old is None and group != "parts" and group != "settings":
            removed.append((group, name))
        else:
            out = out.with_entry(group, name, old)
    for group, name in removed:
        if out.uses(group, name):
            left.append(f"{group} {name}")
        else:
            out = out.with_entry(group, name, None)

    before, after = change.order
    reordered = [p for p in before if p in after] != [p for p in after if p in before]
    if design.settings.order == after:
        order = before
    else:
        order = design.settings.order
        if reordered:
            left.append("order of the parts")
    out = out.with_entry("settings", "order", arranged(order, out.parts, before))

    sections, kept = {}, []
    for key, cells in change.hand.items():
        now = design.hand.section(key)
        theirs = unlike(_at(now, cells.index), cells.new)
        back = now[0].copy(), now[1].copy(), now[2].copy()
        for section, old in zip(back, cells.old, strict=True):
            section[cells.index[~theirs]] = old[~theirs]
        sections[key] = back
        if theirs.any():
            kept.append(positions(key, cells.index[theirs]))
    out = replace(out, hand=out.hand.with_sections(sections))
    return out, Skipped(np.concatenate(kept) if kept else NO_CELLS, tuple(left))


def arranged(
    order: tuple[str, ...], parts: Mapping[str, Part], hint: tuple[str, ...] = ()
) -> tuple[str, ...]:
    """`order` made to hold exactly `parts`: missing ones go where `hint` had them, else on top."""
    out = [p for p in order if p in parts]
    for i, part in enumerate(hint):
        if part in parts and part not in out:
            below = [out.index(p) for p in hint[:i] if p in out]
            out.insert(max(below) + 1 if below else 0, part)
    return (*out, *sorted(parts.keys() - set(out)))


def box_keys(box: Box) -> Iterator[Key]:
    """Every section an inclusive box touches."""
    x1, y1, z1, x2, y2, z2 = (v >> 4 for v in box)
    return ((x, y, z) for y in range(y1, y2 + 1) for z in range(z1, z2 + 1) for x in range(x1, x2 + 1))


def box_mask(box: Box, key: Key) -> np.ndarray:
    """Which cells of a section are inside the box, as bool[4096]."""
    x, y, z = (
        (np.arange(k * 16, k * 16 + 16) >= lo) & (np.arange(k * 16, k * 16 + 16) <= hi)
        for k, lo, hi in zip(key, box[:3], box[3:], strict=True)
    )
    return (y[:, None, None] & z[None, :, None] & x).ravel()


def box_size(box: Box) -> int:
    return (box[3] - box[0] + 1) * (box[4] - box[1] + 1) * (box[5] - box[2] + 1)
