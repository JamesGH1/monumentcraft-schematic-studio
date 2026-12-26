"""The session's things as the browser gets them: JSON for what they are, binary frames for the blocks."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import numpy as np

from .actors import who
from .changes import Change
from .decisions import Decision
from .design import part_to_json
from .grid import CELLS, Key
from .proposal import Proposal, news
from .session import Session

_SECTION = np.dtype([("key", "<i4", (3,)), ("blocks", "<u2", (CELLS,))])
_HEADER = np.dtype([("magic", "S4"), ("version", "<u4"), ("count", "<u4")])

MARKED_STALE = 1000
"""The page can mark this many of the hand edits whose underneath has changed."""

RESYNC = json.dumps({"type": "resync"})
NO_PROPOSAL = json.dumps({"type": "proposal", "proposal": None})


def frame(magic: bytes, version: int, sections: Mapping[Key, np.ndarray]) -> bytes:
    """Whole sections as the browser reads them; an all-zero one means "empty now"."""
    body = np.empty(len(sections), _SECTION)
    if sections:
        body["key"] = list(sections)
        body["blocks"] = list(sections.values())
    return np.array((magic, version, len(sections)), _HEADER).tobytes() + body.tobytes()


def change_json(change: Change) -> dict[str, Any]:
    return {
        "version": change.version,
        "actor": change.actor,
        "who": who(change.actor),
        "by": change.by,
        "label": change.label,
        "time": change.time,
        **counts_json(change),
        "hand": change.hand,
        "entries": change.entries,
        "kept": len(change.kept),
        "kept_entries": change.kept_entries,
    }


def done_json(change: Change) -> dict[str, Any]:
    """The answer to whoever asked for a change."""
    answer = {"version": change.version, "kept": len(change.kept), "kept_entries": change.kept_entries}
    return answer | ({"took_back": change.title} if change.verb else {})


def counts_json(what: Change | Proposal) -> dict[str, Any]:
    blocks = what.blocks
    counts = {"added": blocks.added, "removed": blocks.removed, "changed": blocks.changed}
    return {name: int(count) for name, count in counts.items()} | {"box": blocks.box}


def proposal_json(proposal: Proposal | None) -> dict[str, Any] | None:
    if proposal is None:
        return None
    return {
        "id": proposal.id,
        "revision": proposal.revision,
        "actor": proposal.actor,
        "who": who(proposal.actor),
        "label": proposal.label,
        "labels": proposal.labels,
        **counts_json(proposal),
        "hand": proposal.hand,
        "hand_cells": proposal.hand_cells.tolist(),
        "entries": proposal.entries,
        "stale": proposal.stale,
        "problem": proposal.problem,
    }


def proposal_news(
    proposal: Proposal, version: int, told: Mapping[Key, np.ndarray], states: dict[str, Any]
) -> list[str | bytes]:
    """A proposal for somebody who was `told` these sections of it already, or none: only what differs from
    those is sent, and `gone` names the ones it doesn't touch any more."""
    sections, gone = news(proposal.sections, told)
    about = {"type": "proposal", "proposal": {**(proposal_json(proposal) or {}), "gone": gone}, **states}
    return [json.dumps(about), frame(b"SSP1", version, sections)]


def decision_json(decision: Decision) -> dict[str, Any]:
    """`who` is whose suggestion it was."""
    about = {"id": decision.id, "outcome": decision.outcome, "who": who(decision.actor)}
    return about | {"label": decision.label, "note": decision.note}


def source_json(session: Session) -> dict[str, Any]:
    """The parts (bottom to top) and where their blocks are, palettes, and what needs attention."""
    design, placed = session.design, session.model.placed
    stale, cells = session.stale(MARKED_STALE)
    return {
        "parts": [
            {"id": name, **part_to_json(design.parts[name]), "box": placed[name].box}
            for name in design.settings.order
        ],
        "palettes": design.palettes,
        "palette": design.settings.palette,
        "generators": sorted(design.generators),
        "stale": {
            "count": stale.count,
            "box": stale.box,
            "cells": [[c.x, c.y, c.z] for c in cells],
        },
        "problems": session.problems,
    }


def history_json(session: Session) -> list[dict[str, Any]]:
    return [
        {"id": commit.id, "author": commit.author, "time": commit.time, "message": commit.message}
        for commit in session.history()
    ]


def past_json(session: Session) -> dict[str, Any]:
    """The history, whether the design has moved on since, and the latest change an AI landed by itself, which
    James can still take back."""
    step = session.steps.undoable
    undoable = {"version": step.version, "who": who(step.actor), "label": step.label} if step else None
    return {"history": history_json(session), "undoable": undoable, "unsaved": session.unsaved}


def design_json(session: Session) -> dict[str, Any]:
    settings = session.design.settings
    return {
        "version": session.version,
        "name": settings.name,
        "minecraft": settings.minecraft,
        "ai_limit": settings.ai_limit,
        "area": settings.area,
        "states": session.states.names,
        **source_json(session),
        "proposal": proposal_json(session.proposal),
        **past_json(session),
        "box": session.blocks.box(),
        "blocks": session.blocks.count(),
    }
