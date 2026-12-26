"""What one change to a design was: as data for the page and the AIs, and in words for the history."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from .actors import who
from .compare import BlockDiff

MAX_LABEL = 200
LISTED = 40
"""Changes a commit message tells one by one, and the steps of each."""
UNTITLED = "Untitled change"


@dataclass(frozen=True)
class Change:
    """What one change did. When it did nothing, `version` is simply the current one."""

    version: int
    actor: str
    """Whose change it is: `james` or `ai:<client>-<4 hex>`."""
    by: str
    """Who made it happen: James, when he accepts a proposal."""
    labels: tuple[str, ...]
    """What it is, or was that it takes back: several for a proposal that grew."""
    time: float
    blocks: BlockDiff
    """The final blocks that differ."""
    entries: tuple[str, ...]
    """What else was written, like `parts tower` or `settings palette`."""
    hand_cells: int
    """Hand edits written, changed or removed."""
    hand: int
    """How many of those were James's while the change is an AI's."""
    kept: np.ndarray
    """Cells left alone because somebody changed them later: int32[N,3]."""
    kept_entries: tuple[str, ...]
    verb: str = ""
    """`Undo` or `Redo`, when this takes back an earlier change or brings it back…"""
    whose: str = ""
    """…and whose change that was."""

    @property
    def title(self) -> str:
        return titled(self.labels)

    @property
    def label(self) -> str:
        return f"{self.verb}: {self.title}" if self.verb else self.title


def one_line(text: str, most: int = MAX_LABEL) -> str:
    """Text for people, without what can't be shown or saved: control characters, half an emoji."""
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())[:most]


def titled(labels: tuple[str, ...]) -> str:
    return f"{labels[0]}, and {len(labels) - 1} more" if len(labels) > 1 else labels[0]


def commit_message(changes: list[Change], title: str = "") -> str:
    lines = [one_line(title) or _title(changes), "", *_listed(changes, _summary)]
    return "\n".join(lines).strip() + "\n"


def _title(changes: list[Change]) -> str:
    labels = list(dict.fromkeys(c.label for c in changes))
    if not labels:
        return "Edits left from an earlier session"
    more = f"{len(changes)} edits: {', '.join(labels[:3])}{', …' * (len(labels) > 3)}"
    return one_line(labels[0] if len(labels) == 1 else more)


def _summary(change: Change) -> str:
    b = change.blocks
    parts = [f"+{b.added:,} -{b.removed:,} ~{b.changed:,} blocks", *change.entries]
    if len(change.kept) or change.kept_entries:
        parts.append(f"left alone: {', '.join([f'{len(change.kept):,} cells', *change.kept_entries])}")
    by = f" (accepted by {who(change.by)})" if change.by != change.actor else ""
    line = one_line(f"- {change.label}{by}: {'; '.join(parts)}", 2 * MAX_LABEL)
    steps = change.labels if len(change.labels) > 1 else ()
    return "\n".join([line, *_listed(steps, lambda label: f"  - {label}", "  ")])


def _listed[T](things: Sequence[T], tell: Callable[[T], str], indent: str = "") -> list[str]:
    more = [f"{indent}- and {len(things) - LISTED:,} more"] if len(things) > LISTED else []
    return [*map(tell, things[:LISTED]), *more]
