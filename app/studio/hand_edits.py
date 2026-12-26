"""Hand edits as lists, for people and models: how many, where, and the first ones."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import NamedTuple

import numpy as np

from .actors import HUMAN
from .compose import Model
from .grid import Box, Key, SectionMap, Table, positions


class HandEdits(NamedTuple):
    count: int
    box: Box | None
    cells: list[tuple[int, int, int, str]]
    """The first ones: x, y, z, value."""


@dataclass(frozen=True)
class StaleCell:
    x: int
    y: int
    z: int
    value: str
    made_over: str
    now_over: str
    by: str
    """`james` or `ai`."""


def made_by(model: Model, source: Table, by: str, limit: int) -> HandEdits:
    """James's hand edits, or with `by="ai"` those the AIs made."""
    return _listed(model, source, model.design.hand.of(ai=by != HUMAN), limit)


def stale(model: Model, source: Table, limit: int) -> tuple[HandEdits, list[StaleCell]]:
    """Hand edits whose underneath has changed since they were made; what the first ones were made over, too."""
    found = _listed(model, source, sorted(model.stale.items()), limit)
    names, hand, cells = source.names, model.design.hand, []
    sections = {(x >> 4, y >> 4, z >> 4) for x, y, z, _ in found.cells}
    under = SectionMap({key: model.given(key)[0] for key in sections})
    for x, y, z, value in found.cells:
        texts = value, names[hand.expect.get(x, y, z)], names[under.get(x, y, z)]
        cells.append(StaleCell(x, y, z, *texts, "ai" if hand.by_ai.get(x, y, z) else HUMAN))
    return found, cells


def _listed(model: Model, source: Table, edits: Iterable[tuple[Key, np.ndarray]], limit: int) -> HandEdits:
    values = model.design.hand.values.sections
    count, corners, cells = 0, [], []
    for key, index in edits:
        spots = positions(key, index)
        corners += [spots.min(axis=0), spots.max(axis=0)]
        for spot, value in zip(spots[: max(limit - count, 0)].tolist(), values[key][index], strict=False):
            cells.append((*spot, source.names[value]))
        count += len(index)
    box = (*np.min(corners, axis=0).tolist(), *np.max(corners, axis=0).tolist()) if count else None
    return HandEdits(count, box, cells)
