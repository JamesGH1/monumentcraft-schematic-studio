"""What can be taken back: one list of changes, everybody's, in the order they landed."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from .actors import HUMAN, who
from .design import DesignDiff, DesignError

MOST = 200
MOST_CELLS = 10_000_000
"""Hand edits in all of them together, at 12 bytes each."""


@dataclass(frozen=True, eq=False)
class Step:
    version: int
    actor: str
    """Whose change it is."""
    by: str
    """Who made it happen; once it is undone, who did that."""
    label: str
    change: DesignDiff


class Steps:
    def __init__(self) -> None:
        self._done: deque[Step] = deque()
        self._undone: deque[Step] = deque()

    @property
    def undoable(self) -> Step | None:
        """The latest change that an AI landed by itself: James may want to take it back."""
        return next((s for s in reversed(self._done) if s.by != HUMAN), None)

    def to_undo(self, by: str, version: int | None = None) -> Step:
        """James's is the latest he made or accepted, or any that he names; an AI's its own latest."""
        if version is not None:
            mine = (s for s in self._done if s.version == version and by in (HUMAN, s.actor))
        else:
            mine = (s for s in reversed(self._done) if by == (s.by if by == HUMAN else s.actor))
        if step := next(mine, None):
            return step
        if version is None:
            raise DesignError(f"there is nothing to undo for {who(by)}")
        raise DesignError("that change can't be taken back any more; perhaps it was already")

    def to_redo(self, by: str) -> Step:
        """The latest that `by` undid."""
        if step := next((s for s in reversed(self._undone) if s.by == by), None):
            return step
        raise DesignError(f"there is nothing to redo for {who(by)}")

    def land(self, step: Step) -> None:
        """Something new. What its maker had undone can't be brought back any more."""
        self._undone = deque(s for s in self._undone if s.by != step.by)
        self._add(self._done, step)

    def turn(self, step: Step, back: Step | None) -> None:
        """`step` was undone, or done again; `back` is what that wrote, if anything."""
        other = self._undone if step in self._done else self._done
        self.drop(step)
        if back:
            self._add(other, back)

    def drop(self, step: Step) -> None:
        (self._done if step in self._done else self._undone).remove(step)

    def _add(self, steps: deque[Step], step: Step) -> None:
        steps.append(step)
        while len(steps) > MOST or (len(steps) > 1 and sum(s.change.hand_cells for s in steps) > MOST_CELLS):
            steps.popleft()
