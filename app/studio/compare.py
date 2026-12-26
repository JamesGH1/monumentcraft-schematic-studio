"""What differs between two models of a design."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

import numpy as np

from .compose import NO_INDEX, Model
from .design import EMPTY, NO_CELLS, differing
from .grid import Box, Key, SectionMap, Table, positions

SAMPLE = 200


@dataclass(frozen=True)
class BlockDiff:
    """How the final blocks differ between two models."""

    added: int = 0
    """Empty before."""
    removed: int = 0
    """Empty now."""
    changed: int = 0
    """One block became another."""
    gained: dict[str, int] = field(default_factory=dict)
    """State -> how many of the differing cells hold it now."""
    lost: dict[str, int] = field(default_factory=dict)
    """State -> how many of the differing cells held it before."""
    box: Box | None = None
    sections: frozenset[Key] = frozenset()
    sample: list[tuple[int, int, int, str, str]] = field(default_factory=list)
    """The first cells: x, y, z, before, after."""

    @property
    def total(self) -> int:
        return self.added + self.removed + self.changed


def compare(old: SectionMap, new: SectionMap, states: Table) -> BlockDiff:
    lost, gained = np.zeros(len(states), np.int64), np.zeros(len(states), np.int64)
    added = removed = changed = 0
    sections = set()
    low, high = [], []
    sample: list[tuple[int, int, int, str, str]] = []
    for key in sorted(differing(old, new)):
        a, b = old.sections.get(key, EMPTY), new.sections.get(key, EMPTY)
        index = np.flatnonzero(a != b)
        if not len(index):
            continue
        sections.add(key)
        before, after = a[index], b[index]
        lost += np.bincount(before, minlength=len(states))
        gained += np.bincount(after, minlength=len(states))
        fresh, gone = np.count_nonzero(before == 0), np.count_nonzero(after == 0)
        added, removed, changed = added + fresh, removed + gone, changed + len(index) - fresh - gone
        pos = positions(key, index)
        low.append(pos.min(axis=0))
        high.append(pos.max(axis=0))
        room = SAMPLE - len(sample)
        for p, u, v in zip(pos[:room].tolist(), before[:room].tolist(), after[:room].tolist(), strict=True):
            sample.append((*p, states[u], states[v]))
    box = (*np.min(low, axis=0).tolist(), *np.max(high, axis=0).tolist()) if sections else None
    return BlockDiff(
        added,
        removed,
        changed,
        _named(gained, states),
        _named(lost, states),
        box,
        frozenset(sections),
        sample,
    )


def _named(counts: np.ndarray, names: Iterable[str]) -> dict[str, int]:
    """Counts by state, largest first, air left out."""
    names = list(names)
    order = [int(i) for i in np.argsort(-counts, kind="stable") if counts[i] and i]
    return {names[i]: int(counts[i]) for i in order}


def loosened(old: Model, new: Model) -> np.ndarray:
    """Hand edits that are stale in the new model and were not in the old one: int32[N,3]."""
    cells = [NO_CELLS]
    if new.stale is not old.stale:
        for key, index in sorted(new.stale.items()):
            cells.append(positions(key, np.setdiff1d(index, old.stale.get(key, NO_INDEX))))
    return np.concatenate(cells)
