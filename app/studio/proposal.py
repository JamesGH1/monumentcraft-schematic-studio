"""An AI's proposal: a change that waits for James, always computed on the design as it is now.

What James sees is what lands. A proposal carries the whole model it would give (`after`), and accepting it
puts exactly that in place. When something else changes the design it is computed again; a result that looks
different gets a new `revision`, and James accepts a revision, not a proposal.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import Any

import numpy as np

from .actors import HUMAN, PERSON
from .changes import titled
from .compare import BlockDiff, compare, loosened
from .compose import Composer, Model
from .design import (
    EMPTY,
    NO_CELLS,
    Design,
    DesignDiff,
    DesignError,
    Hand,
    Skipped,
    box_mask,
    diff,
    differing,
    picked,
    unlike,
)
from .grid import Key, Table, positions
from .ops import Edit

NOTHING_CHANGES = "this would change nothing"
MARKED_CELLS = 4096
"""The page marks this many of the hand edits a proposal would replace."""

Work = list[dict[str, Any]] | DesignDiff
"""Operations, or an earlier change to take back."""


class ProposalChanged(DesignError):
    """James decided about a revision that is no longer the current one. Nothing was changed."""

    def __init__(self) -> None:
        super().__init__("The suggestion changed since you looked at it; look again, then accept")


@dataclass(frozen=True, eq=False)
class Result:
    """What a change does to a design. Worked out once, whether it then lands or waits for James."""

    on: Model
    """The model it was computed on."""
    after: Model
    """The model it gives."""
    written: DesignDiff
    blocks: BlockDiff
    entries: tuple[str, ...] = ()
    """What it writes besides blocks, like `parts tower` or `settings palette`."""
    hand: int = 0
    """How many of James's hand edits it replaces or removes, when it is an AI's."""
    hand_cells: np.ndarray = field(default_factory=lambda: NO_CELLS)
    """Where those are, up to MARKED_CELLS of them."""
    stale: int = 0
    """Hand edits that sit on what they were made for, and then no longer would."""
    kept: Skipped = field(default_factory=Skipped)
    """What it leaves alone, because somebody changed it later."""

    @classmethod
    def of(cls, on: Model, after: Model, actor: str, states: Table, kept: Skipped | None = None) -> Result:
        """Raises DesignError when it is an AI's and reaches outside the area James opened."""
        if actor != HUMAN:
            _check_area(on, after)
        written = diff(on.design, after.design)
        hand, where = (0, NO_CELLS) if actor == HUMAN else written.of_james(MARKED_CELLS)
        return cls(
            on=on,
            after=after,
            written=written,
            blocks=compare(on.blocks, after.blocks, states),
            entries=_entries_of(written),
            hand=hand,
            hand_cells=where,
            stale=len(loosened(on, after)),
            kept=kept or Skipped(),
        )

    @classmethod
    def nothing(cls, on: Model) -> Result:
        return cls(on, on, diff(on.design, on.design), BlockDiff())

    @property
    def size(self) -> int:
        """What counts against the limit of an AI."""
        return max(self.blocks.total, self.written.hand_cells)

    @property
    def needs_james(self) -> bool:
        return self.hand > 0 or self.size > self.on.design.settings.ai_limit


@dataclass(frozen=True, eq=False, kw_only=True)
class Proposal(Result):
    """While there is a `problem`, `after` is the design as it is."""

    id: str
    actor: str
    hand_then: Hand
    """The hand edits when it began: what James does to them meanwhile is his."""
    labels: tuple[str, ...]
    work: tuple[Work, ...]
    """What it does, in order."""
    revision: int = 1
    problem: str | None = None
    """Why it can't be built any more on the design as it is now."""

    @property
    def label(self) -> str:
        return titled(self.labels)

    @cached_property
    def sections(self) -> dict[Key, np.ndarray]:
        """The final sections that would differ, as ids into the session's states."""
        return {key: self.after.blocks.sections.get(key, EMPTY) for key in self.blocks.sections}

    def saved(self) -> dict[str, Any]:
        """What is needed to compute it again after a restart. Taking back a change can't be: that needs what the
        change replaced, which only the running session remembers. Its `work` is then None."""
        plain = not any(isinstance(work, DesignDiff) for work in self.work)
        return {"actor": self.actor, "labels": self.labels, "work": self.work if plain else None}

    def on_top_of(self, now: Model, composer: Composer, by_james: Mapping[Key, np.ndarray]) -> Proposal:
        """The same work done on the design as it is now. `by_james` marks the hand cells he touched since it
        began. Raises DesignError when it can't be built or would change nothing."""
        edit, kept = Edit(composer, now, self.actor, near=self.after), Skipped()
        for work in self.work:
            if isinstance(work, DesignDiff):
                kept = edit.take_back(work)
            else:
                edit.run(work)
        edit.design, his = self._leaving_his(edit.design, now.design.hand, by_james)
        kept = Skipped(np.concatenate([kept.cells, his]), kept.entries)
        new = self.with_result(Result.of(now, edit.model, self.actor, composer.states, kept))
        if not new.written:
            raise DesignError(NOTHING_CHANGES)
        return new

    def with_result(self, result: Result) -> Proposal:
        return replace(self, **vars(result), problem=None)

    def stuck(self, now: Model, problem: str) -> Proposal:
        """The same proposal when it can't be built on the design as it is now."""
        problem = "the design is already like this" if problem == NOTHING_CHANGES else problem
        return replace(self.with_result(Result.nothing(now)), problem=problem)

    def looks_like(self, old: Proposal) -> bool:
        """Is this what `old` showed, but for what happened to the design around it?"""
        if any(getattr(self, f) != getattr(old, f) for f in ("entries", "hand", "problem")):
            return False
        a, b = self.blocks, old.blocks
        if (a.added, a.removed, a.changed) != (b.added, b.removed, b.changed):
            return False
        for key in differing(old.after.blocks, self.after.blocks):
            was, now, base_was, base_now = (
                model.blocks.sections.get(key, EMPTY) for model in (old.after, self.after, old.on, self.on)
            )
            not_ours = (was == base_was) & (now == base_now)
            if ((was != now) & ~not_ours).any():
                return False
        return True

    def _leaving_his(
        self, design: Design, hand: Hand, by_james: Mapping[Key, np.ndarray]
    ) -> tuple[Design, np.ndarray]:
        """`design` with the hand edits James made since the proposal began as they are now; and where they
        would have become something else."""
        sections, kept = {}, [NO_CELLS]
        for key, touched in by_james.items():
            now, ours = hand.section(key), design.hand.section(key)
            his = touched & unlike(now, self.hand_then.section(key)) & unlike(now, ours)
            if his.any():
                sections[key] = picked(his, now, ours)
                kept.append(positions(key, np.flatnonzero(his)))
        if sections:
            design = replace(design, hand=design.hand.with_sections(sections))
        return design, np.concatenate(kept)


def news(
    now: Mapping[Key, np.ndarray], told: Mapping[Key, np.ndarray]
) -> tuple[dict[Key, np.ndarray], list[Key]]:
    """Which sections somebody must be sent who has those he was `told`, and which he must forget."""
    changed = {
        key: section
        for key, section in now.items()
        if (known := told.get(key)) is not section and (known is None or not np.array_equal(known, section))
    }
    return changed, [key for key in told if key not in now]


def _entries_of(change: DesignDiff) -> tuple[str, ...]:
    moved = change.order[0] != change.order[1] and set(change.order[0]) == set(change.order[1])
    return (
        *(f"{group} {name}" for group, name in change.entries),
        *(["order of the parts"] if moved else []),
    )


def _check_area(old: Model, new: Model) -> None:
    """An AI may only write inside the design's area; blocks that merely connect across its edge are fine."""
    area = old.design.settings.area
    if area is None:
        return
    for a, b in ((old.raw, new.raw), (old.design.hand.values, new.design.hand.values)):
        for key in differing(a, b):
            changed = a.sections.get(key, EMPTY) != b.sections.get(key, EMPTY)
            outside = np.flatnonzero(changed & ~box_mask(area, key))
            if len(outside):
                spot = " ".join(map(str, positions(key, outside[:1])[0]))
                raise DesignError(
                    f"this would change {spot}, outside the area {list(area)} {PERSON} opened to AIs"
                )
