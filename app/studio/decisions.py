"""What became of a suggestion. Its author is told before anything else it writes counts, also when that is days
later: until then the decision is kept beside the design."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Any

from .actors import PERSON
from .design import DesignError

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Decision:
    id: str
    outcome: str
    """accepted or rejected (by James), withdrawn (by the AI that made it), or lost (when the studio stopped)."""
    actor: str
    """Whose suggestion it was."""
    label: str
    note: str
    """James's, or why it was lost."""
    version: int
    """The design's version once it was decided."""
    kept: int = 0
    """Blocks that stayed as they were, because James had edited them meanwhile."""

    @property
    def text(self) -> str:
        """In words for its author."""
        if self.outcome == "accepted":
            kept = f" {self.kept:,} blocks {PERSON} edited meanwhile stayed that way." if self.kept else ""
            return f"ACCEPTED by {PERSON}, now version {self.version}.{kept}"
        if self.outcome == "withdrawn":
            return "withdrawn by you; nothing changed."
        if self.outcome == "lost":
            return f"LOST when the studio stopped, and not in the design ({self.note}). Look, then send it again."
        note = f'The note: "{self.note}"' if self.note else "There is no note: ask why."
        return f"REJECTED by {PERSON}; nothing changed. {note}"


def told(decisions: Iterable[Decision]) -> list[str]:
    return [f"Your proposal {d.label!r}: {d.text}" for d in decisions]


class Unheard(DesignError):
    """An AI writes, and doesn't know yet what became of its suggestion. Nothing was changed; now it knows."""

    def __init__(self, decisions: list[Decision]):
        news = "\n".join(told(decisions))
        super().__init__(
            f"Nothing was written, because there is news first.\n{news}\nIf it still makes sense, send it again"
        )


def to_json(waiting: dict[str, Any] | None, untold: Iterable[Decision]) -> bytes:
    return json.dumps({"waiting": waiting, "untold": [asdict(d) for d in untold]}).encode()


def from_json(data: bytes | None) -> tuple[dict[str, Any] | None, list[Decision]]:
    """The suggestion that waits, still unchecked, and the decisions nobody was told of."""
    if data is None:
        return None, []
    try:
        saved = json.loads(data)
        return saved["waiting"], [Decision(**fields) for fields in saved["untold"]]
    except (ValueError, KeyError, TypeError) as e:
        _log.warning("what waited for an answer can't be read any more: %r", e)
        return None, []
