"""From a design to its final blocks: parts bottom to top, the hand layer, palettes, then neighbours.

Blocks pass through three tables. *Source* values are what parts and hand edits say (roles included), *raw*
values have the roles resolved through the palette, *states* are the final blocks the viewer sees. Composing
again after a change only recomputes sections whose content can differ.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field, replace
from functools import cached_property, lru_cache, partial
from pathlib import Path
from typing import Any

import numpy as np

from . import config, connect, litematic
from .content import Content, from_file, library, library_palettes, load, reader_hash, save
from .design import (
    EMPTY,
    MAIN,
    NOTHING,
    Design,
    DesignError,
    Hand,
    Palette,
    Part,
    differing,
)
from .grid import CELLS, MAX_IDS, Box, Key, SectionMap, Table, by_section, positions, section_index
from .sandbox import GeneratorError, GenResult, library_hash
from .states import Registry, StateError
from .transform import turn, turn_positions

PALETTES_KEPT = 32
NO_INDEX = np.zeros(0, np.int64)
MAX_VALUES = 4096
"""Different values one generator, or one edit, may bring in: the tables that hold them never shrink."""

UNBUILDABLE = (GeneratorError, DesignError, StateError, litematic.LitematicError, OverflowError)
"""What goes wrong when a part can't be made."""
TRY_AGAIN_SECONDS = 60
"""When a sandbox did not even start, that says nothing about the generator."""

Runner = Callable[[str, dict[str, Any]], GenResult]


class Missing(Exception):
    """Composing needs what takes long to make. Call each of `needs`, from any thread, then compose again."""

    def __init__(self, needs: dict[str, Callable[[], Any]]):
        super().__init__(f"{len(needs)} parts must be generated first")
        self.needs = needs


@dataclass(frozen=True)
class Placed:
    """A part's content moved to its place in the design, as source values."""

    origin: tuple[Part, str | None] | None
    """What it was made from; None when it could not be made."""
    cells: SectionMap = field(default_factory=SectionMap)
    used: frozenset[int] = frozenset()
    marks: dict[str, list[int]] = field(default_factory=dict)
    log: str = ""

    @cached_property
    def box(self) -> Box | None:
        return self.cells.box()


class Materials:
    """One palette as a lookup table from source ids to raw ids."""

    def __init__(self, palette: Palette, registry: Registry, source: Table, values: Table):
        self._palette, self._registry, self._source, self._values = palette, registry, source, values
        self.ids = np.zeros(MAX_IDS + 1, np.uint16)
        self.missing: dict[int, str] = {}
        self._known = 1

    def update(self) -> Materials:
        """Take in the source values added since the last time."""
        for i in range(self._known, len(self._source)):
            value = self._source[i]
            try:
                if value.startswith("@"):
                    value = self._registry.resolve_role(value, self._palette)
                self.ids[i] = self._values.id(value)
            except StateError as e:
                self.missing[i] = str(e)
        self._known = len(self._source)
        return self


@dataclass(frozen=True)
class Layer:
    name: str
    cells: SectionMap
    materials: Materials


@dataclass(frozen=True)
class Model:
    """A design with everything computed from it. Never changes; unchanged sections are shared between models."""

    design: Design
    placed: dict[str, Placed]
    layers: tuple[Layer, ...]
    """The parts bottom to top, then the hand layer."""
    raw: SectionMap
    blocks: SectionMap
    problems: tuple[str, ...]
    stale: dict[Key, np.ndarray]
    """Hand edits whose underneath is no longer what it was when they were made: cell numbers by section. The
    very same dict as in the model before when none came or went."""

    def given(self, key: Key) -> tuple[np.ndarray, np.ndarray]:
        """What the parts alone give in a section: source values, and the same as raw values."""
        return _source(self.layers[:-1], key), _stack(self.layers[:-1], key)


class Composer:
    """Holds the value tables of one open design and does the work. Tables only grow, so ids stay valid."""

    def __init__(self, registry: Registry, run: Runner, folder: Path, import_path: Callable[[str], Path]):
        self.registry = registry
        self.source = Table(NOTHING)
        self.values = Table()
        self.states = Table()
        self._run = run
        self._cache = folder
        self._import_path = import_path
        self.runs_here = True
        """Off, composing never runs a generator or reads a file itself: it raises Missing."""
        self._failed: dict[str, tuple[Exception, float]] = {}
        """What could not be made, and until when there is no point in trying again."""
        self._materials: dict[str, Materials] = {}
        for unfinished in folder.glob("*.new"):
            unfinished.unlink()
        self.value_id = lru_cache(MAX_IDS)(self._value_id)

    def _value_id(self, text: str) -> int:
        """Id of a value given as text. Raises StateError when the game has no such thing."""
        return self.source.id(self.registry.normal_value(text))

    def materials(self, design: Design, palette: str | None = None) -> Materials:
        """What each role means: by the part's own palette, else the design's current one, else `main`."""
        roles: Palette = {}
        for name in (MAIN, design.settings.palette, palette):
            roles |= _palette(design, name) or {}
        key = json.dumps(roles, sort_keys=True)
        found = self._materials.pop(key, None) or Materials(roles, self.registry, self.source, self.values)
        self._materials[key] = found  # last again: the first is the one not used for longest
        if len(self._materials) > PALETTES_KEPT:
            del self._materials[next(iter(self._materials))]
        return found.update()

    def read_import(self, source: str) -> Content:
        """An imported file. Its log has a line for everything that can't be taken over as it was. May be called
        from any thread."""
        return self._content(Part(source=source), None, here=True)

    # composing

    def compose(self, design: Design, before: Model | None = None, also: Model | None = None) -> Model:
        """Compute a design, reusing `before`, and the placed parts of `also`. What can't be built is left
        out and listed in `problems`. Raises Missing instead of doing what takes long, unless `runs_here`."""
        problems: list[str] = []
        needs: dict[str, Callable[[], Any]] = {}
        placed = {}
        for name in design.settings.order:
            part = design.parts[name]
            known = [model.placed[name] for model in (before, also) if model and name in model.placed]
            try:
                origin = replace(part, palette=None), self._code(design, part)
                same = next((old for old in known if old.origin == origin), None)
                placed[name] = same or self._place(*origin)
            except Missing as e:
                needs |= e.needs
            except UNBUILDABLE as e:
                generator = f"generator {part.generator!r}: " if isinstance(e, GeneratorError) else ""
                problems.append(f"part {name!r}: {generator}{e}")
            placed.setdefault(name, Placed(None))
        if needs:
            raise Missing(needs)

        layers = self._layers(design, placed, problems)
        if before is None or before.problems:
            before = None
            keys = set().union(*(layer.cells.sections for layer in layers))
            raw, blocks = SectionMap(), SectionMap()
        else:
            keys = _candidates(before.layers, layers)
            raw, blocks = before.raw.copy(), before.blocks.copy()

        changed = set()
        for key in keys:
            section = _stack(layers, key)
            if not np.array_equal(section, raw.sections.get(key, EMPTY)):
                raw.put(key, section)
                changed.add(key)
        if changed:
            affected = connect.affected(raw, self.values, changed) if before else None
            for key, section in connect.settle(raw, self.values, self.states, affected).items():
                if not np.array_equal(section, blocks.sections.get(key, EMPTY)):
                    blocks.put(key, section)
        stale = _stale(design.hand, layers, keys, before)
        return Model(design, placed, layers, raw, blocks, tuple(problems), stale)

    def built(self, design: Design, before: Model, also: Model | None = None) -> Model:
        """Like `compose`, but raises DesignError when something can't be built."""
        try:
            model = self.compose(design, before, also)
        except OverflowError as e:
            raise DesignError(str(e)) from None
        if model.problems:
            raise DesignError("; ".join(model.problems[:5]))
        return model

    def _layers(self, design: Design, placed: dict[str, Placed], problems: list[str]) -> tuple[Layer, ...]:
        used = {design.settings.palette, *(p.palette for p in design.parts.values() if p.palette)}
        problems += [no_palette(name, design) for name in sorted(used) if _palette(design, name) is None]
        main = self.materials(design)
        layers = []
        for name in design.settings.order:
            materials = self.materials(design, design.parts[name].palette)
            missing = (materials.missing[v] for v in sorted(placed[name].used & materials.missing.keys()))
            problems.extend(f"part {name!r}: {message}" for message in dict.fromkeys(missing))
            layers.append(Layer(name, placed[name].cells, materials))
        if main.missing:
            missing = (
                main.missing[v] for v in sorted(design.hand.values.counts().keys() & main.missing.keys())
            )
            problems.extend(f"hand edits: {message}" for message in dict.fromkeys(missing))
        return (*layers, Layer("", design.hand.values, main))

    # parts

    def _code(self, design: Design, part: Part) -> str | None:
        """The generator's code: the design's own one wins over the library's."""
        if part.generator is None:
            return None
        code = design.generators.get(part.generator) or library().get(part.generator)
        if code is None:
            known = ", ".join(sorted(design.generators.keys() | library().keys())) or "none yet"
            raise DesignError(f"there is no generator {part.generator!r}; known are: {known}")
        return code

    def _place(self, part: Part, code: str | None) -> Placed:
        content = self._content(part, code, self.runs_here)
        ids = np.zeros(len(content.names), np.uint16)
        for i, name in enumerate(content.names[1:], 1):
            ids[i] = self.value_id(turn(self.registry.normal_value(name), part.rotate, part.mirror))
        cells = moved(content.cells, ids, part)
        marks = {name: _moved_mark(spot, part) for name, spot in content.marks.items()}
        return Placed((part, code), cells, frozenset(ids[1:].tolist()), marks, content.log)

    def _content(self, part: Part, code: str | None, here: bool) -> Content:
        """A part's content in its own coordinates, from the cache when it was made before, or else made `here`."""
        if code is None:
            file = self._import_path(part.source or "").read_bytes()
            recipe = ["import", hashlib.sha256(file).hexdigest(), reader_hash()]
        else:
            recipe = [code, part.params, config.MINECRAFT, library_hash()]
        key = hashlib.sha256(json.dumps(recipe, sort_keys=True).encode()).hexdigest()[:32]
        failure, until = self._failed.get(key, (None, 0.0))
        if failure and time.monotonic() < until:
            raise failure.with_traceback(None)
        content = load(self._cache / f"{key}.npz")
        if content is None:
            make = partial(self._make, key, part, code)
            if not here:
                raise Missing({key: partial(_quietly, make)})
            content = make()
        return content

    def _make(self, key: str, part: Part, code: str | None) -> Content:
        """The slow step. A failure is remembered like a result: the same thing would only fail again."""
        try:
            if code is None:
                content = from_file(self._import_path(part.source or ""))
            else:
                content = self._looked_up(self._run(code, part.params))
        except UNBUILDABLE as e:
            passing = isinstance(e, GeneratorError) and e.kind == "sandbox"
            self._failed[key] = e, time.monotonic() + (TRY_AGAIN_SECONDS if passing else math.inf)
            raise
        save(self._cache / f"{key}.npz", content)
        return content

    def _looked_up(self, result: GenResult) -> Content:
        """A generator's output with every value looked up; the sandbox has checked the rest."""
        if len(result.values) > MAX_VALUES:
            raise GeneratorError(
                "output",
                f"it uses {len(result.values):,} different values; {MAX_VALUES:,} is the most",
                log=result.log,
            )
        names = Table(NOTHING)
        ids = names.ids(self.registry.normal_value(v) for v in result.values)
        cells = SectionMap()
        cells.set_many(result.pos, ids[result.idx])
        return Content(cells, names.names, result.marks, result.log)


def _quietly(make: Callable[[], Any]) -> None:
    """For somebody who composes again afterwards, and hears then what went wrong."""
    with suppress(*UNBUILDABLE):
        make()


def _stale(
    hand: Hand, layers: tuple[Layer, ...], keys: set[Key], before: Model | None
) -> dict[Key, np.ndarray]:
    """See Model.stale. Only `keys` can differ from the model before, but for what the edits were made over."""
    known, now = before.stale if before else {}, {}
    for key in keys | (differing(before.design.hand.expect, hand.expect) if before else set()):
        values, expect, _ = hand.section(key)
        index = NO_INDEX
        if values is not EMPTY:
            index = np.flatnonzero((values != 0) & (_source(layers[:-1], key) != expect))
        if not np.array_equal(index, known.get(key, NO_INDEX)):
            now[key] = index
    return {key: index for key, index in (known | now).items() if len(index)} if now else known


def _stack(layers: tuple[Layer, ...], key: Key) -> np.ndarray:
    """One section of raw values: every layer's cells over the ones below."""
    out = EMPTY
    for layer in layers:
        section = layer.cells.sections.get(key)
        if section is None:
            continue
        ids = layer.materials.ids[section]
        out = ids if out is EMPTY else np.where(section != 0, ids, out)
    return out


def _source(layers: tuple[Layer, ...], key: Key) -> np.ndarray:
    """The same in source values."""
    out = EMPTY
    for layer in layers:
        if (section := layer.cells.sections.get(key)) is not None:
            out = section if out is EMPTY else np.where(section != 0, section, out)
    return out


def _candidates(old: tuple[Layer, ...], new: tuple[Layer, ...]) -> set[Key]:
    """Sections that can differ between two stacks of layers."""
    before, after = {a.name: a for a in old}, {a.name: a for a in new}
    reordered = [a.name for a in old if a.name in after] != [a.name for a in new if a.name in before]
    keys: set[Key] = set()
    for name in before.keys() | after.keys():
        a, b = before.get(name), after.get(name)
        if a and b and a.materials is b.materials and not reordered:
            keys |= differing(a.cells, b.cells)
        else:
            keys.update(*(layer.cells.sections for layer in (a, b) if layer))
    return keys


def moved(cells: SectionMap, ids: np.ndarray, part: Part) -> SectionMap:
    """Cells mirrored, turned and shifted like the part, with their values looked up in `ids`.

    Every section moves the same way, so it is worked out once: which cells of a section land in which of
    the (up to eight) sections it then overlaps."""
    turned = turn_positions(positions((0, 0, 0), np.arange(CELLS)), part.rotate, part.mirror)
    pieces = [
        (key, rows, section_index(turned[rows] + np.array(part.at)))
        for key, rows in by_section(turned + np.array(part.at))
    ]
    corners = np.array(list(cells.sections), np.int32).reshape(-1, 3) * 16
    shifts = turn_positions(corners, part.rotate, part.mirror) >> 4
    out: dict[Key, np.ndarray] = {}
    for (sx, sy, sz), section in zip(shifts.tolist(), cells.sections.values(), strict=True):
        looked_up = ids[section]
        for (kx, ky, kz), rows, index in pieces:
            here = looked_up[rows]
            if here.any():
                key = sx + kx, sy + ky, sz + kz
                if key not in out:
                    out[key] = np.zeros(CELLS, np.uint16)
                out[key][index] = here
    for section in out.values():
        section.flags.writeable = False
    return SectionMap(out)


def _moved_mark(spot: list[int], part: Part) -> list[int]:
    corners = turn_positions(np.array(spot, np.int32).reshape(2, 3), part.rotate, part.mirror) + part.at
    return [*corners.min(axis=0).tolist(), *corners.max(axis=0).tolist()]


def _palette(design: Design, name: str | None) -> Palette | None:
    """A palette by its name: the design's own one wins over the library's."""
    return design.palettes.get(name or "", library_palettes().get(name or ""))


def no_palette(name: Any, design: Design) -> str:
    known = ", ".join(sorted(design.palettes)) or "none"
    return f"there is no palette {name!r}; this design has: {known}; the library has: {', '.join(library_palettes())}"
