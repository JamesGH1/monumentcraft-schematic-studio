"""An open design. The session is the only writer: every change, by James or an AI, goes through here.

Call it from one thread at a time; only `check_import` may run beside the rest. Models, changes and proposals
it hands out never change afterwards, so they can be read from anywhere.

Whatever needs a generator's output that isn't there yet either runs it or, with `composer.runs_here` off,
raises Missing before anything was changed: then make what is missing, and call again.
"""

from __future__ import annotations

import logging
import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np

from . import decisions, hand_edits, sandbox
from .actors import HUMAN, PERSON, who
from .changes import UNTITLED, Change, commit_message, one_line
from .compose import Composer, Model, Runner
from .decisions import Decision, Unheard
from .design import NONE, Design, DesignError, diff, revert
from .grid import Box, Key, SectionMap, Table
from .hand_edits import HandEdits, StaleCell
from .history import Commit
from .litematic import LitematicError
from .ops import Edit
from .proposal import NOTHING_CHANGES, Proposal, ProposalChanged, Result, Work, news
from .states import Registry
from .steps import Step, Steps
from .store import Store
from .textfiles import design_from_files, files_of

LOG_LENGTH = 500
VERSIONS_PER_RUN = 100_000
MAX_NOTE = 1000

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Since:
    """The changes after a version. When `complete` is false that version is unknown: look at everything again."""

    version: int
    complete: bool
    changes: list[Change]


class ImportCheck(NamedTuple):
    source: str
    """What a part's `import` field must say to show the file."""
    box: Box | None
    """Where its blocks are, from the part's own 0 0 0."""
    warnings: list[str]
    """What of the file can't be taken over as it is."""


class Session:
    def __init__(self, store: Store, model: Model, composer: Composer, version: int):
        self.store = store
        self.composer = composer
        self.model = model
        self.version = version
        self.steps = Steps()
        self.proposal: Proposal | None = None
        self.decisions: deque[Decision] = deque(maxlen=50)
        self._untold: deque[Decision] = deque(maxlen=50)
        self._oldest = version
        self._changes: deque[Change] = deque(maxlen=LOG_LENGTH)
        self._proposals = 0
        self._by_james: dict[Key, np.ndarray] = {}
        """Hand cells he touched since the pending proposal began."""
        self._uncommitted: list[Change] = []
        self._listeners: list[Callable[[str, Any], None]] = []

    @classmethod
    def open(cls, path: Path, run: Runner = sandbox.run) -> Session:
        """Open a design folder. A part that can't be built is left out and named in `problems`; until that is
        repaired, only changes that repair it are accepted."""
        store = Store(path)
        composer = Composer(Registry.load(), run, store.cache, store.import_path)
        design = design_from_files(store.load(), composer.value_id)
        session = cls(store, composer.compose(design), composer, store.next_run() * VERSIONS_PER_RUN)
        session._resume()
        return session

    def close(self) -> None:
        """Commit what isn't committed yet, and tidy the history."""
        self.save_point()
        self.store.git.tidy()

    # reading

    @property
    def design(self) -> Design:
        return self.model.design

    @property
    def blocks(self) -> SectionMap:
        """The final blocks, as ids into `states`."""
        return self.model.blocks

    @property
    def states(self) -> Table:
        return self.composer.states

    @property
    def problems(self) -> tuple[str, ...]:
        return self.model.problems

    def seen_by(self, actor: str) -> Model:
        """What somebody works on: his proposal while it waits, else the design."""
        waiting = self.proposal
        return waiting.after if waiting and waiting.actor == actor else self.model

    def changes_since(self, version: int, not_by: str | None = None) -> Since:
        """An undo is a change by whoever asked for it, whatever it takes back."""
        known = self._oldest <= version <= self.version
        changes = [c for c in self._changes if known and c.version > version and c.actor != not_by]
        return Since(self.version, known, changes)

    def stale(self, limit: int = 200) -> tuple[HandEdits, list[StaleCell]]:
        """Hand edits whose underneath has changed since they were made."""
        return hand_edits.stale(self.model, self.composer.source, limit)

    def hand_edits(self, by: str = HUMAN, limit: int = 10) -> HandEdits:
        """James's hand edits, or with `by="ai"` those the AIs made."""
        return hand_edits.made_by(self.model, self.composer.source, by, limit)

    @property
    def unsaved(self) -> bool:
        """Is there anything the history doesn't have yet?"""
        return bool(self._uncommitted)

    def history(self, limit: int = 50) -> list[Commit]:
        return self.store.git.history(limit)

    def listen(self, listener: Callable[[str, Any], None]) -> None:
        """Call `listener(kind, payload)` after each event: `change` (Change), `proposal` (Proposal: a new one,
        a new revision, or the same revision whose sections must be drawn again), `closed` (Decision),
        `history` (a new commit's id, or None when only what can be taken back is different)."""
        self._listeners.append(listener)

    # changing

    def submit(self, actor: str, label: str, ops: list[dict[str, Any]]) -> Change | Proposal:
        """Do all of it or, when anything is wrong, nothing. An AI's change that needs James becomes a proposal,
        and while that waits everything its author submits is added to it."""
        self._check(actor)
        label = one_line(label) or UNTITLED
        if self.proposal and self.proposal.actor == actor:
            self.refresh()  # first, so that what differs afterwards comes from these operations
            return self._add(self.proposal, label, ops)
        model = Edit(self.composer, self.model, actor).run(ops).model
        result = Result.of(self.model, model, actor, self.states)
        if actor != HUMAN and result.needs_james:
            return self._propose(result, actor, label, ops)
        return self._land_new(result, actor, actor, (label,))

    def undo(self, by: str, version: int | None = None) -> Change | Proposal:
        """Take back the latest change James made or accepted, or the one he names; an AI's own latest, which
        becomes a proposal when it needs James. Only where the design still holds what that change wrote."""
        self._check_free(by, "undo")
        return self._turn(self.steps.to_undo(by, version), by, "Undo")

    def redo(self, by: str) -> Change | Proposal:
        """Bring back the latest change that `by` took back, unless he did something new since."""
        self._check_free(by, "redo")
        return self._turn(self.steps.to_redo(by), by, "Redo")

    def restore(self, commit: str) -> Change:
        """Bring back an old version of the whole design, as a new change by James."""
        old = self.store.git.about(commit)
        self.save_point()
        files = self.store.git.files_at(commit)
        design = design_from_files(files, self.composer.value_id)
        today = self.design.settings
        settings = replace(design.settings, ai_limit=today.ai_limit, area=today.area)
        for part in design.parts.values():
            if (file := f"imports/{part.source}.litematic") in files:
                self.store.add_import(part.source or "", files[file])
        model = self.composer.built(replace(design, settings=settings), self.model)
        when = time.strftime("%-d %b, %H:%M", time.localtime(old.time))
        label = one_line(f"Restore the version of {when}: {old.message.partition('\n')[0]}")
        change = self._land_new(Result.of(self.model, model, HUMAN, self.states), HUMAN, HUMAN, (label,))
        self._commit()
        return change

    def check_import(self, name: str, data: bytes) -> ImportCheck:
        """Read a `.litematic` that a `part_put` is about to bring in. The file joins the design when that part
        lands, and only then. May be called from any thread. Raises DesignError when it can't be used."""
        self.store.add_import(name, data)
        try:
            content = self.composer.read_import(name)
        except LitematicError as e:
            raise DesignError(str(e)) from None
        return ImportCheck(f"imports/{name}.litematic", content.cells.box(), content.log.splitlines())

    def save_point(self, message: str = "") -> str | None:
        """Commit everything done since the last commit. Returns its id, or None when there was nothing."""
        changes = self._uncommitted
        actor = changes[-1].actor if changes else HUMAN
        author = who(actor) if actor == HUMAN else f"AI ({who(actor)})"
        commit = self.store.commit(commit_message(changes, message), author)
        self._uncommitted = []
        if commit:
            self._tell("history", commit)
        return commit

    # how a change lands

    def _land_new(self, result: Result, actor: str, by: str, labels: tuple[str, ...]) -> Change:
        change = self._land(result, actor, by, labels)
        if result.written:
            self.steps.land(Step(change.version, actor, by, change.label, result.written))
            if actor != HUMAN:
                self._commit()
        return change

    def _turn(self, step: Step, by: str, verb: str) -> Change | Proposal:
        """Undo a step, or do it again: put back what it replaced."""
        design, skipped = revert(self.design, step.change)
        try:
            model = self.composer.built(design, self.model)
        except DesignError as e:
            self.steps.drop(step)
            raise DesignError(
                f"{step.label!r} can't be {verb.lower()}ne any more, so that step is gone: {e}. "
                f"{verb} again for the one before it"
            ) from e
        result = Result.of(self.model, model, by, self.states, skipped)
        accepted = step.by == HUMAN  # and so it is his to give up
        if result.written and by != HUMAN and (accepted or result.needs_james):
            return self._propose(result, by, f"{verb}: {step.label}", step.change)
        change = self._land(result, by, by, (step.label,), verb, step.actor)
        back = Step(change.version, step.actor, by, step.label, result.written)
        self.steps.turn(step, back if result.written else None)
        if step.actor != HUMAN:
            self._commit()
        return change

    def _land(
        self, result: Result, actor: str, by: str, labels: tuple[str, ...], verb: str = "", whose: str = ""
    ) -> Change:
        """Put a computed model in place: write the files, then switch over and tell everybody."""
        written = result.written
        change = Change(
            version=self.version + bool(written),
            actor=actor,
            by=by,
            labels=labels,
            time=time.time(),
            blocks=result.blocks,
            entries=result.entries,
            hand_cells=written.hand_cells,
            hand=result.hand,
            kept=result.kept.cells,
            kept_entries=result.kept.entries,
            verb=verb,
            whose=whose,
        )
        if not written:
            return change
        if {actor, whose or actor} != {HUMAN}:
            self.save_point()  # so that an AI's work has a commit of its own
        design = result.after.design
        sources = (part.source for part in design.parts.values() if part.source)
        files = files_of(design, written, self.composer.source)
        self.store.write(files | self.store.arriving(sources))
        self.model, self.version = result.after, change.version
        if len(self._changes) == LOG_LENGTH:
            self._oldest = self._changes[0].version
        self._changes.append(change)
        self._uncommitted.append(change)
        if by == HUMAN and self.proposal:
            for key, cells in written.hand.items():
                touched = self._by_james.setdefault(key, NONE.copy())
                touched[cells.index] = True
        self._tell("change", change)
        return change

    def _commit(self) -> None:
        """Put a landed change in the history at once. It stays made even when the history can't take it in just
        now."""
        try:
            if not self.save_point():
                self._tell("history", None)
        except Exception:
            _log.exception("a change is on disk but not in the history yet; the next commit takes it along")

    # what waits for James

    def refresh(self) -> bool:
        """Compute the pending proposal again if the design changed since. True when it became a new revision;
        the listeners hear of that, and of sections that must be drawn again."""
        old = self.proposal
        if old is None or old.on is self.model:
            return False
        try:
            new = old.on_top_of(self.model, self.composer, self._by_james)
        except DesignError as e:
            new = old.stuck(self.model, str(e))
        same = new.looks_like(old)
        if same and new.stale == old.stale and not any(news(new.sections, old.sections)):
            self.proposal = new
        else:
            self._show(replace(new, revision=old.revision + (not same)))
        return not same

    def accept(self, proposal_id: str, revision: int, by: str) -> Change:
        """Make the proposed change: exactly what this revision showed, or nothing when it isn't the current
        one any more. Hand edits James made since it began stay as he made them, and are listed in `kept`."""
        if by != HUMAN:
            raise DesignError(f"only {PERSON} can accept a suggestion")
        self._pending(proposal_id)
        self.refresh()
        proposal = self._pending(proposal_id)
        if proposal.revision != revision:
            raise ProposalChanged
        if proposal.problem:
            raise DesignError(f"this suggestion can't be built any more: {proposal.problem}")
        change = self._land_new(proposal, proposal.actor, by, proposal.labels)
        self._close(proposal, "accepted", kept=len(change.kept))
        return change

    def reject(self, proposal_id: str, by: str, note: str = "") -> None:
        """James turns it down, or the AI that made it takes it back."""
        proposal = self._pending(proposal_id)
        if by not in (HUMAN, proposal.actor):
            raise DesignError(f"only {PERSON} or {who(proposal.actor)} can decide about this suggestion")
        self._close(proposal, "rejected" if by == HUMAN else "withdrawn", one_line(note, MAX_NOTE))

    def untold(self, actor: str) -> list[Decision]:
        """The decisions about its suggestions that an AI hasn't heard of."""
        return [decision for decision in tuple(self._untold) if decision.actor == actor]

    def tell(self, actor: str) -> list[Decision]:
        """The same, and from now on it has heard of them."""
        if found := self.untold(actor):
            self._untold = deque((d for d in self._untold if d.actor != actor), self._untold.maxlen)
            self._keep_waiting()
        return found

    def _check(self, actor: str) -> None:
        if actor != HUMAN and not re.fullmatch(r"ai:[A-Za-z0-9][A-Za-z0-9 ._-]{0,39}", actor):
            raise DesignError(f'an actor is "james" or "ai:<name>", not {actor!r}')
        if found := self.tell(actor):
            raise Unheard(found)

    def _check_free(self, actor: str, verb: str) -> None:
        self._check(actor)
        if self.proposal and self.proposal.actor == actor:
            raise DesignError(
                f"your suggestion still waits, and {verb} is for what is in the design: proposal_withdraw takes it back"
            )

    def _propose(self, result: Result, actor: str, label: str, work: Work) -> Proposal:
        if waiting := self.proposal:
            raise DesignError(
                f"this needs {PERSON}, and a suggestion by {who(waiting.actor)} waits already ({waiting.label}); "
                "there can be only one. Nothing was changed. Work on another design, or call proposal_wait until "
                "that one is decided, look again, and send this once more"
            )
        self._by_james = {}
        proposal = self._show(self._new_proposal(result, actor, (label,), (work,)))
        self._keep_waiting()
        return proposal

    def _add(self, old: Proposal, label: str, ops: list[dict[str, Any]]) -> Proposal:
        labels = old.labels if label in old.labels else (*old.labels, label)
        new = replace(old, labels=labels, work=(*old.work, ops), revision=old.revision + 1)
        try:
            new = new.on_top_of(self.model, self.composer, self._by_james)
        except DesignError as e:
            if not old.problem:
                raise
            raise DesignError(
                f"your suggestion that waits can't be built any more ({old.problem}), and this would only join it. "
                "Withdraw it, and send again what still makes sense"
            ) from e
        if not old.problem and not diff(old.after.design, new.after.design):
            raise DesignError(f"{NOTHING_CHANGES} in the suggestion that waits")
        self._show(new)
        self._keep_waiting()
        return new

    def _new_proposal(
        self, result: Result, actor: str, labels: tuple[str, ...], work: tuple[Work, ...]
    ) -> Proposal:
        self._proposals += 1
        number = f"p{self._oldest // VERSIONS_PER_RUN}-{self._proposals}"
        begun = {"id": number, "actor": actor, "hand_then": self.design.hand}
        return Proposal(**vars(result), **begun, labels=labels, work=work)

    def _show(self, proposal: Proposal) -> Proposal:
        self.proposal = proposal
        self._tell("proposal", proposal)
        return proposal

    def _pending(self, proposal_id: str) -> Proposal:
        if self.proposal is None or self.proposal.id != proposal_id:
            raise DesignError(f"suggestion {proposal_id} does not wait any more")
        return self.proposal

    def _close(self, proposal: Proposal, outcome: str, note: str = "", kept: int = 0) -> None:
        decision = Decision(proposal.id, outcome, proposal.actor, proposal.label, note, self.version, kept)
        self.proposal, self._by_james = None, {}
        self.decisions.append(decision)
        if outcome != "withdrawn":
            self._untold.append(decision)
        self._keep_waiting()
        self._tell("closed", decision)

    def _keep_waiting(self) -> None:
        """What waits, for James or for an AI to hear of it, survives a restart."""
        waiting = self.proposal.saved() if self.proposal else None
        try:
            self.store.keep_waiting(decisions.to_json(waiting, self._untold))
        except OSError:
            _log.exception("what waits is not saved, and a restart would lose it")

    def _resume(self) -> None:
        """Take up what waited when the design was closed.

        The hand edits James made between the suggestion and now are not told apart from older ones any more, so
        they don't stay by themselves. That is safe: those it would replace are counted in `hand` and shown, and
        nothing happens to them unless he accepts just that."""
        waiting, untold = decisions.from_json(self.store.kept_waiting())
        self._untold.extend(untold)
        work = waiting and waiting["work"]
        if waiting:
            actor, labels = waiting["actor"], tuple(waiting["labels"])
            old = self._new_proposal(Result.nothing(self.model), actor, labels, tuple(work or ()))
            if work is None:
                self._close(old, "lost", "it took back an earlier change, which nobody remembers now")
            else:
                try:
                    self.proposal = old.on_top_of(self.model, self.composer, {})
                except DesignError as e:
                    self.proposal = old.stuck(self.model, str(e))
        self.store.forget_incoming(but={op.get("import") for ops in work or () for op in ops})

    def _tell(self, kind: str, payload: Any) -> None:
        for listener in self._listeners:
            try:
                listener(kind, payload)
            except Exception:
                _log.exception("a listener failed on %r", kind)
