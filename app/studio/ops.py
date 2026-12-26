"""The operations the browser and the AI edit with: small JSON objects, applied in order to a copy of the design.

Everything that touches single blocks ends up as hand edits, through one door: `Edit._write`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from typing import Any

import numpy as np

from .actors import HUMAN, PERSON
from .compose import MAX_VALUES, Composer, Model, library_palettes, no_palette
from .design import (
    EMPTY,
    PART_FIELDS,
    DesignDiff,
    DesignError,
    Skipped,
    arranged,
    box_keys,
    box_mask,
    box_size,
    check_box,
    check_name,
    check_turn,
    integers,
    part_from_json,
    part_to_json,
    picked,
    revert,
    unlike,
)
from .grid import CELLS, Box, Key, by_section, positions, section_index
from .states import fmt, parse
from .textfiles import check_limit, check_palette, check_title
from .transform import turn, turn_positions

MAX_CELLS = 8_000_000
"""The most cells one operation may write."""

Fields = dict[str, Any]


class Edit:
    """A design being changed by a list of operations. The model it started from stays as it was.

    `near` is a model that will look much like the result: composing from there saves work."""

    def __init__(self, composer: Composer, model: Model, actor: str, near: Model | None = None):
        self.composer = composer
        self.design = model.design
        self._before = model.design.hand
        self._model = model
        self._near = near or model
        self._by_ai = actor != HUMAN

    @property
    def model(self) -> Model:
        """Everything computed from the design as it is now. Raises when a part can't be built."""
        if self._model.design is not self.design:
            self._model = self._near = self.composer.built(self.design, self._near, self._model)
        elif self._model.problems:
            raise DesignError("; ".join(self._model.problems[:5]))
        return self._model

    def run(self, ops: Any) -> Edit:
        """Do the operations in order."""
        if not isinstance(ops, list) or not ops:
            raise DesignError("ops must be a list with at least one operation")
        for number, op in enumerate(ops, 1):
            name = op.get("op") if isinstance(op, dict) else None
            if not isinstance(name, str) or name not in OPS:
                raise DesignError(f"op {number}: {name!r} is not an operation; use one of {', '.join(OPS)}")
            do, needed, optional = OPS[name]
            fields = {k: v for k, v in op.items() if k != "op"}
            try:
                if missing := [f for f in needed if f not in fields]:
                    raise DesignError(f"{missing[0]!r} is missing")
                if unknown := [f for f in fields if f not in needed + optional]:
                    raise DesignError(
                        f"unknown field {unknown[0]!r}; it takes {', '.join(needed + optional)}"
                    )
                do(self, fields)
            except (ValueError, OverflowError) as e:
                raise DesignError(f"op {number} ({name}): {e}") from e
        return self

    def take_back(self, change: DesignDiff) -> Skipped:
        """Undo an earlier change, where the design still holds what it wrote."""
        self.design, skipped = revert(self.design, change)
        return skipped

    # blocks

    def _value(self, text: Any) -> int:
        """Id of a source value the current palette can turn into a block."""
        if not isinstance(text, str):
            raise DesignError(f"a value must be text like minecraft:stone, not {text!r}")
        value = self.composer.value_id(text)
        if problem := self.composer.materials(self.design).missing.get(value):
            raise DesignError(problem)
        return value

    def _write(self, pieces: Iterable[tuple[Key, np.ndarray, np.ndarray | int]]) -> None:
        """Hand-edit the masked cells of each section, given as (section, mask, one id or 4096 ids).

        What James paints is his, also where the block was the same already; only air where no part gives
        anything takes his edit away. An AI's edit that would only repeat what the parts give is none, and where
        it writes what James has put there already, his edit stays his."""
        model, hand = self.model, self.design.hand
        raw_ids = self.composer.materials(self.design).ids
        sections = {}
        room = MAX_CELLS
        for key, mask, value in pieces:
            room -= int(np.count_nonzero(mask))
            if room < 0:
                raise DesignError(f"that is more than {MAX_CELLS:,} blocks at once; do it in smaller steps")
            source, given = model.given(key)
            now, raw = hand.section(key), raw_ids[value]
            write = mask & ((raw != given) | (source != 0) & (not self._by_ai))
            new = np.where(write, np.uint16(value), 0), np.where(write, source, 0), write & self._by_ai
            if self._by_ai:
                his = self._before.section(key)
                new = picked((his[0] != 0) & ~his[2] & (raw_ids[his[0]] == raw), his, new)
            new = picked(mask, new, now)
            if unlike(new, now).any():
                sections[key] = new
        if sections:
            self.design = replace(self.design, hand=hand.with_sections(sections))

    def set(self, f: Fields) -> None:
        cells = f["cells"]
        if not isinstance(cells, list) or not all(isinstance(c, list) and len(c) == 4 for c in cells):
            raise DesignError("cells must be a list of [x, y, z, value]")
        if not cells:
            raise DesignError("cells is empty")
        ids: dict[str, int] = {}
        for *_, value in cells:
            if not isinstance(value, str) or value not in ids:
                ids[value] = self._value(value)
                if len(ids) > MAX_VALUES:
                    raise DesignError(f"that is more than {MAX_VALUES:,} different values at once")
        pos = np.array([integers(c[:3], 3, "a cell") for c in cells], np.int32)
        self._write(_scattered(pos, np.array([ids[c[3]] for c in cells], np.uint16)))

    def fill(self, f: Fields) -> None:
        box = _limited(check_box(f["box"]))
        value = self._value(f["value"])
        where = f.get("where", "all")
        if where not in ("all", "air", "solid", "walls", "shell"):
            raise DesignError(f"where must be all, air, solid, walls or shell, not {where!r}")
        inside = _inside(box, vertical=where == "shell") if where in ("walls", "shell") else None
        blocks = self.model.blocks.sections

        def pieces() -> Iterator[tuple[Key, np.ndarray, int]]:
            for key in box_keys(box):
                mask = box_mask(box, key)
                if inside:
                    mask &= ~box_mask(inside, key)
                elif where != "all":
                    mask &= (blocks.get(key, EMPTY) == 0) == (where == "air")
                yield key, mask, value

        self._write(pieces())

    def replace(self, f: Fields) -> None:
        box = None if f.get("box") is None else check_box(f["box"])
        model = self.model  # first: composing the operations before this one is what names their blocks
        wanted = self._matching(f["from"])
        becomes = self._replacements(f["to"], wanted)
        raw = model.raw.sections

        def pieces() -> Iterator[tuple[Key, np.ndarray, np.ndarray]]:
            for key, section in model.blocks.sections.items():
                mask = wanted[section]
                if mask.any() and (box is None or (mask := mask & box_mask(box, key)).any()):
                    yield key, mask, becomes[raw[key]]

        self._write(pieces())

    def _matching(self, patterns: Any) -> np.ndarray:
        """Which final states the patterns mean: a block id is every state of it, `id[facing=north]` those
        with that property."""
        if not isinstance(patterns, list) or not patterns or not all(isinstance(p, str) for p in patterns):
            raise DesignError('from must be a list of blocks as they look now, like ["minecraft:stone"]')
        states = [parse(name) for name in self.composer.states.names]
        wanted = np.zeros(len(states), bool)
        for pattern in patterns:
            if pattern.startswith(("@", "~")):
                raise DesignError(
                    f"from takes blocks as they look now, like minecraft:stone, not {pattern!r}"
                )
            self.composer.registry.canonical(pattern)
            block, props = parse(pattern)
            wanted |= [b == block and props.items() <= have.items() for b, have in states]
        if wanted[0]:
            raise DesignError('to put blocks where there is air, use fill with where: "air"')
        return wanted

    def _replacements(self, to: Any, wanted: np.ndarray) -> np.ndarray:
        """New source id for every raw id whose block is wanted."""
        fixed = self._value(to)
        values = list(self.composer.values.names)
        out = np.full(len(values), fixed, np.uint16)
        if "[" in to:
            return out
        blocks = {parse(self.composer.states[i])[0] for i in np.flatnonzero(wanted)}
        for i, value in enumerate(values):
            if parse(value.removeprefix("~"))[0] in blocks:
                out[i] = self._value(self._keeping(to, fixed, value))
        return out

    def _keeping(self, to: str, fixed: int, old: str) -> str:
        """`to`, a bare block or role, with the properties it shares with the old value."""
        to, registry = to.strip(), self.composer.registry
        raw = self.composer.values[int(self.composer.materials(self.design).ids[fixed])]
        block = parse(raw.removeprefix("~"))[0]
        allowed, derived = registry.props(block), registry.derived(block)
        shared = {k: v for k, v in parse(old.removeprefix("~"))[1].items() if v in allowed.get(k, ())}
        settled = {k: v for k, v in shared.items() if k not in derived}
        if to.startswith("@"):
            return to + fmt("", settled)
        if derived and (old.startswith("~") or to.startswith("~") or not derived <= shared.keys()):
            return "~" + fmt(block, settled)
        return fmt(block, shared)

    def copy(self, f: Fields) -> None:
        box = _limited(check_box(f["box"]))
        to = integers(f["to"], 3, "to")
        rotate, mirror = check_turn(f.get("rotate", 0), f.get("mirror"))
        with_air = f.get("air", False)
        if not isinstance(with_air, bool):
            raise DesignError("air must be true (air is copied too) or false")
        pos, ids = self._picked_up(box, with_air)
        if not len(pos):
            raise DesignError("there is nothing to copy in that box")
        turned = np.zeros(len(self.composer.source), np.uint16)
        for i in np.unique(ids):
            turned[i] = self._value(turn(self.composer.source[i], rotate, mirror))
        corners = turn_positions(np.array([box[:3], box[3:]], np.int32), rotate, mirror)
        shift = np.array(to) - corners.min(axis=0)
        self._write(_scattered(turn_positions(pos, rotate, mirror) + shift, turned[ids]))

    def _picked_up(self, box: Box, with_air: bool) -> tuple[np.ndarray, np.ndarray]:
        """Positions and source ids of a box as it looks now. Roles stay roles where they mean the same."""
        model, composer = self.model, self.composer
        raw_ids = composer.materials(self.design).ids
        exact = composer.source.ids(composer.values.names)
        found = [(np.zeros((0, 3), np.int32), np.zeros(0, np.uint16))]
        for key in box_keys(box):
            blocks = model.blocks.sections.get(key, EMPTY)
            if blocks is EMPTY and not with_air:
                continue
            index = np.flatnonzero(box_mask(box, key) & (with_air | (blocks != 0)))
            hand = self.design.hand.section(key)[0]
            source = np.where(hand != 0, hand, model.given(key)[0])[index]
            raw = model.raw.sections.get(key, EMPTY)[index]
            ids = np.where((source != 0) & (raw_ids[source] == raw), source, exact[raw])
            found.append((positions(key, index), ids))
        return np.concatenate([p for p, _ in found]), np.concatenate([i for _, i in found])

    def clear_edits(self, f: Fields) -> None:
        """Take hand edits away, so that the parts show again."""
        hand, sections = self.design.hand, {}
        for key, inside in _masks(f["box"], hand.values.sections):
            values, expect, by_ai = hand.section(key)
            sections[key] = values * ~inside, expect * ~inside, by_ai & ~inside
        self.design = replace(self.design, hand=hand.with_sections(sections))

    def keep_edits(self, f: Fields) -> None:
        """Hand edits whose underneath has changed are fine as they are: from now on they are made over that."""
        model, hand, sections = self.model, self.design.hand, {}
        for key, inside in _masks(f.get("box"), model.stale):
            values, expect, by_ai = hand.section(key)
            fine = inside & (values != 0)
            sections[key] = values, np.where(fine, model.given(key)[0], expect), by_ai
        self.design = replace(self.design, hand=hand.with_sections(sections))

    # parts, palettes, generators

    def part_put(self, f: Fields) -> None:
        """Fields and params left out keep their values; a param given as null goes back to its default. `below`
        puts the part right under another one."""
        name, above = check_name(f.pop("id"), "part"), f.pop("below", None)
        old = self.design.parts.get(name)
        fields = part_to_json(old) if old else {}
        if (old and f.get("generator", old.generator) != old.generator) or f.get("import"):
            fields = {k: v for k, v in fields.items() if k not in ("generator", "params", "import")}
        if isinstance(f.get("params"), dict):
            f["params"] = _merged(fields.get("params", {}), f["params"])
        part = part_from_json(fields | f)
        self._bring_palette(part.palette)
        self.design = self.design.with_entry("parts", name, part)
        self._arrange()
        if above is not None:
            order = [other for other in self._order() if other != name]
            if above not in order:
                known = f"bottom to top they are: {', '.join(order)}" if order else "it is the only one"
                raise DesignError(f"there is no other part {above!r}; {known}")
            order.insert(order.index(above), name)
            self.part_order({"ids": order})

    def part_remove(self, f: Fields) -> None:
        self._existing_part(f["id"])
        self.design = self.design.with_entry("parts", f["id"], None)
        self._arrange()

    def part_order(self, f: Fields) -> None:
        ids = f["ids"]
        if not isinstance(ids, list) or sorted(map(str, ids)) != sorted(self.design.parts):
            raise DesignError(f"ids must list every part once, bottom to top: {', '.join(self._order())}")
        self.design = self.design.with_entry("settings", "order", tuple(ids))

    def _arrange(self) -> None:
        self.design = self.design.with_entry("settings", "order", arranged(self._order(), self.design.parts))

    def _order(self) -> tuple[str, ...]:
        return self.design.settings.order

    def _existing_part(self, name: Any) -> None:
        if not isinstance(name, str) or name not in self.design.parts:
            raise DesignError(
                f"there is no part {name!r}; the parts are: {', '.join(self._order()) or 'none'}"
            )

    def palette_put(self, f: Fields) -> None:
        """Roles and kinds left out keep their blocks; one given as null is taken out. A name that only the
        library has starts from the library's palette."""
        name, roles = check_name(f["name"], "palette"), f["roles"]
        if not isinstance(roles, dict):
            raise DesignError('roles must look like {"ROOF": {"block": "minecraft:…"}}')
        self._bring_palette(name)
        old = self.design.palettes.get(name, {})
        merged = _merged(
            old,
            {r: _merged(old.get(r, {}), k) or None if isinstance(k, dict) else k for r, k in roles.items()},
        )
        check_palette(merged)
        for role, kinds in merged.items():
            for kind in kinds:
                self.composer.registry.resolve_role(f"@{role}:{kind}", merged)
        self.design = self.design.with_entry("palettes", name, merged)

    def use_palette(self, f: Fields) -> None:
        name = f["name"]
        self._bring_palette(name)
        if not isinstance(name, str) or name not in self.design.palettes:
            raise DesignError(no_palette(name, self.design))
        self.design = self.design.with_entry("settings", "palette", name)

    def _bring_palette(self, name: Any) -> None:
        """Copy a palette of the library into the design when it is first used, so that the design keeps
        looking the same whatever happens to the library."""
        if isinstance(name, str) and name not in self.design.palettes and name in library_palettes():
            self.design = self.design.with_entry("palettes", name, library_palettes()[name])

    def generator_put(self, f: Fields) -> None:
        name, code = check_name(f["name"], "generator"), f["code"]
        if not isinstance(code, str) or not code.strip():
            raise DesignError("code must be the text of a Python file")
        try:
            code.encode()
        except UnicodeEncodeError as e:
            raise DesignError(f"the code has a character that can't be saved: {e}") from None
        self.design = self.design.with_entry("generators", name, code)

    def settings(self, f: Fields) -> None:
        if self._by_ai:
            raise DesignError(f"only {PERSON} can change a design's settings")
        checks: dict[str, Callable[[Any], Any]] = {
            "name": check_title,
            "ai_limit": check_limit,
            "area": lambda v: None if v is None else check_box(v, "area"),
        }
        for name, value in f.items():
            self.design = self.design.with_entry("settings", name, checks[name](value))


OPS: dict[str, tuple[Callable[[Edit, Fields], None], tuple[str, ...], tuple[str, ...]]] = {
    "set": (Edit.set, ("cells",), ()),
    "fill": (Edit.fill, ("box", "value"), ("where",)),
    "replace": (Edit.replace, ("from", "to"), ("box",)),
    "copy": (Edit.copy, ("box", "to"), ("rotate", "mirror", "air")),
    "clear_edits": (Edit.clear_edits, ("box",), ()),
    "keep_edits": (Edit.keep_edits, (), ("box",)),
    "part_put": (Edit.part_put, ("id",), (*PART_FIELDS, "below")),
    "part_remove": (Edit.part_remove, ("id",), ()),
    "part_order": (Edit.part_order, ("ids",), ()),
    "palette_put": (Edit.palette_put, ("name", "roles"), ()),
    "use_palette": (Edit.use_palette, ("name",), ()),
    "generator_put": (Edit.generator_put, ("name", "code"), ()),
    "settings": (Edit.settings, (), ("name", "ai_limit", "area")),
}
"""Name -> what it does, the fields it needs, the fields it can take."""


def _merged(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in (old | new).items() if v is not None}


def _limited(box: Box) -> Box:
    if box_size(box) > MAX_CELLS:
        raise DesignError(f"the box holds {box_size(box):,} blocks; the most at once is {MAX_CELLS:,}")
    return box


def _masks(box: Any, keys: Iterable[Key]) -> Iterator[tuple[Key, np.ndarray]]:
    """Those of the sections that a box touches, and which of their cells are in it. No box is all of them."""
    limits = None if box is None else check_box(box)
    for key in keys:
        inside = np.ones(CELLS, bool) if limits is None else box_mask(limits, key)
        if inside.any():
            yield key, inside


def _inside(box: Box, vertical: bool) -> Box:
    """The box without its four walls, and without floor and ceiling when `vertical`."""
    x1, y1, z1, x2, y2, z2 = box
    return (x1 + 1, y1 + vertical, z1 + 1, x2 - 1, y2 - vertical, z2 - 1)


def _scattered(pos: np.ndarray, ids: np.ndarray) -> Iterator[tuple[Key, np.ndarray, np.ndarray]]:
    """Single cells as section pieces; a cell given twice keeps its last value."""
    for key, rows in by_section(pos):
        index = section_index(pos[rows])
        mask, values = np.zeros(CELLS, bool), np.zeros(CELLS, np.uint16)
        mask[index], values[index] = True, ids[rows]
        yield key, mask, values
