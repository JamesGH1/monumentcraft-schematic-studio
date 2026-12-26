"""The tools that change a design. All go the same way: the change is made, or it waits for James.

There is no tool to accept a proposal and none may be added: that is James's."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from . import sandbox
from .actors import PERSON
from .ai_call import Call, Refused
from .ai_texts import (
    in_a_row,
    loosened_line,
    merged,
    number,
    place,
    proposal_line,
    size,
    spot,
    tally,
    what_changes,
)
from .changes import Change
from .compare import loosened
from .compose import Model
from .content import library_palettes
from .decisions import Unheard
from .design import MAIN, Design, DesignDiff, DesignError, Skipped
from .proposal import Proposal
from .sandbox import GenResult
from .session import Session
from .states import Registry, StateError

MAX_IMPORT = 64 * 1024 * 1024
EDIT_OPS = ("set", "fill", "replace", "copy", "clear_edits", "keep_edits")

Ops = list[dict[str, Any]]


async def write(call: Call, label: str, ops: Ops, before: list[str] | None = None) -> str:
    """Do it, or let it wait for James when it needs him; either way, say exactly which."""
    done = await _done(call, lambda session: session.submit(call.actor, label, ops))
    return "\n".join([*(before or []), *done])


async def _done(call: Call, do: Callable[[Session], Change | Proposal]) -> list[str]:
    link = await call.link()

    def tell(session: Session) -> list[str]:
        design, seen = session.model, session.seen_by(call.actor)
        done = do(session)
        if isinstance(done, Change):
            return _applied(done, design, session.model)
        if len(done.work) > 1:
            return _added(done, seen)
        return _waits(done, link)

    return await call.room.run(tell)


def _applied(change: Change, before: Model, now: Model) -> list[str]:
    title = [f"{change.label}."] if change.verb else []
    left_alone = _left_alone(Skipped(change.kept, change.kept_entries))
    if not change.blocks.total and not change.entries and not change.hand_cells:
        why = "all it wrote was changed since" if change.verb else "the design is like that already"
        return [*title, f"Nothing to change: {why} (version {change.version}).", *left_alone]
    lines = [*title, f"APPLIED, now version {change.version}."]
    lines += what_changes(change.blocks, change.entries, "Written") or ["No block looks different."]
    lines += left_alone
    return lines + loosened_line(loosened(before, now)) + _empty_parts(change.entries, now)


def _waits(proposal: Proposal, link: str) -> list[str]:
    why, limit = [], proposal.on.design.settings.ai_limit
    if proposal.size > limit:
        why.append(f"changes {proposal.size:,} blocks, and on your own you may change {limit:,}")
    if proposal.hand:
        first = spot(proposal.hand_cells[0].tolist())
        why.append(f"replaces or removes {proposal.hand:,} of {PERSON}'s hand edits, the first at {first}")
    return [
        *([f"{proposal.label}."] if isinstance(proposal.work[0], DesignDiff) else []),
        f"WAITING FOR {PERSON.upper()}: nothing is in the design yet. This "
        f"{'; it '.join(why) or f'takes back what {PERSON} accepted'}.",
        *what_changes(proposal.blocks, proposal.entries, "Would write"),
        *_worries(proposal, proposal.on),
        "render shows it to you as it would be: look first. Then say in two lines what changes, with the "
        f"link {link}, where {PERSON} accepts or rejects it, and call proposal_wait. What you write until then is added to it.",
    ]


def _added(proposal: Proposal, before: Model) -> list[str]:
    steps = number(len(proposal.labels), "step")
    return [
        f"Added to your waiting proposal: now {steps}, {tally(proposal.blocks)}. "
        f"Nothing is in the design until {PERSON} accepts.",
        *what_changes(proposal.blocks, proposal.entries, "All of it would write", counted=True),
        *_worries(proposal, before),
        "render shows all of it; proposal_wait when it is complete, proposal_withdraw to start over.",
    ]


def _worries(proposal: Proposal, before: Model) -> list[str]:
    """What James should hear about, so that he isn't surprised."""
    lines, there = [], proposal.on.blocks.count()
    touched = proposal.blocks.removed + proposal.blocks.changed
    if there and touched > there / 2:
        lines.append(
            f"CAREFUL: this removes or replaces {touched / there:.0%} of everything there. Is that what was asked?"
        )
    if proposal.hand:
        lines.append(f"It replaces or removes {proposal.hand:,} of {PERSON}'s hand edits: say so, and why.")
    lines += _left_alone(proposal.kept)
    lines += loosened_line(loosened(before, proposal.after))
    return lines + _empty_parts(proposal.entries, proposal.after)


def _left_alone(kept: Skipped) -> list[str]:
    left = [number(len(kept.cells), "block")] if len(kept.cells) else []
    left += kept.entries
    return [f"Left alone, because it was changed since: {', '.join(left)}"] if left else []


def _empty_parts(entries: tuple[str, ...], model: Model) -> list[str]:
    written = (name for group, _, name in (entry.partition(" ") for entry in entries) if group == "parts")
    return [
        f"CAREFUL: part {name} places no blocks at all with these parameters."
        for name in written
        if name in model.placed and not model.placed[name].cells.sections
    ]


# designs and generators


async def design_create(call: Call, name: str) -> str:
    slug = await asyncio.to_thread(call.hub.create, name)
    room = Call(call.hub, call.actor, call.hub.room(slug))
    return f"Created design {slug}, empty. {PERSON} opens it at {await room.link()}. Pass design={slug!r} to the tools."


async def generator_write(
    call: Call, name: str, code: str, label: str, params: dict[str, Any] | None = None
) -> str:
    if news := await call.news():  # before a run that may take long
        raise Unheard(news)
    design = (await call.room.session()).seen_by(call.actor).design

    def try_it() -> list[str]:
        result = sandbox.run(code, params or {})
        if not len(result.pos):
            printed = f" It printed: {result.log[-1500:]}" if result.log else ""
            raise Refused(f"it ran, but placed no blocks, so it was not saved.{printed}")
        return _tried(result, name, design)

    tried = await asyncio.get_running_loop().run_in_executor(call.hub.generators, try_it)
    return await write(call, label, [{"op": "generator_put", "name": name, "code": code}], tried)


def _tried(result: GenResult, name: str, design: Design) -> list[str]:
    registry = Registry.load()
    values = [registry.normal_value(value) for value in result.values]
    counts = np.bincount(result.idx, minlength=len(values)).tolist()
    box = (*result.pos.min(axis=0).tolist(), *result.pos.max(axis=0).tolist())
    lines = [
        f"Test run: {len(result.pos):,} cells in {result.seconds:.1f} s; {size(box)}",
        f"  {in_a_row(merged(zip(values, counts, strict=True)), 12)}",
    ]
    if result.marks:
        marks = [f"{mark} {place(there)}" for mark, there in list(result.marks.items())[:20]]
        lines.append(f"  marks: {'; '.join(marks)}{'; …' if len(result.marks) > 20 else ''}")
    if result.log:
        lines.append(f"  printed: {result.log[-1500:]}")
    used = {part: about.palette for part, about in design.parts.items() if about.generator == name}
    for part, palette in (used or {"": None}).items():
        if missing := _without_a_block(values, design, palette):
            where = f"For part {part}, no" if part else "No"
            library = f", or part_put it with palette={name}" if name in library_palettes() else ""
            lines.append(
                f"{where} palette has a block for {', '.join(missing[:12])}{', …' if len(missing) > 12 else ''}: "
                f"palette_put them first{library}."
            )
    if not used:
        lines.append("No part uses it yet: part_put shows it in the design.")
    return lines


def _without_a_block(values: list[str], design: Design, palette: str | None) -> list[str]:
    """Roles, with the kind of block where it isn't the plain one, that the palettes leave open."""
    roles: dict[str, dict[str, str]] = {}
    for name in (MAIN, design.settings.palette, palette or ""):
        roles |= design.palettes.get(name) or library_palettes().get(name) or {}
    missing = set()
    for value in values:
        if value.startswith("@"):
            try:
                Registry.load().resolve_role(value, roles)
            except StateError:
                missing.add(value.partition("[")[0])
    return sorted(missing)


# parts and palettes


async def part_put(call: Call, id: str, label: str, **fields: Any) -> str:
    fields |= {name: None for name in ("mirror", "palette") if fields.get(name) == "none"}
    ops: Ops = [{"op": "part_put", "id": id, **fields}]
    try:
        return await write(call, label, ops)
    except DesignError as error:
        generator = fields.get("generator")
        if "has no role" in str(error) and generator in library_palettes() and not fields.get("palette"):
            raise Refused(f"{error}. The library has a palette made for it: palette={generator}") from error
        raise


async def part_remove(call: Call, id: str, label: str) -> str:
    return await write(call, label, [{"op": "part_remove", "id": id}])


async def palette_put(
    call: Call, name: str, label: str, roles: dict[str, Any] | None = None, use: bool = False
) -> str:
    if not roles and not use:
        raise Refused("give roles to change, or use=true to make it the design's palette")
    ops: Ops = [{"op": "palette_put", "name": name, "roles": roles}] if roles else []
    return await write(call, label, ops + ([{"op": "use_palette", "name": name}] if use else []))


# blocks


async def blocks_edit(call: Call, ops: Ops, label: str) -> str:
    for op in ops:
        if op.get("op") not in EDIT_OPS:
            raise Refused(f"op must be one of {', '.join(EDIT_OPS)}, not {str(op.get('op'))[:40]!r}")
    return await write(call, label, ops)


async def import_litematic(
    call: Call, path: str, label: str, id: str | None = None, at: list[int] | None = None
) -> str:
    file = Path(path).expanduser()
    if not file.is_absolute() or file.suffix != ".litematic" or not file.is_file():
        raise Refused(f"{path[:200]!r} is not the absolute path of a .litematic file on this machine")
    if file.stat().st_size > MAX_IMPORT:
        raise Refused(f"the file is bigger than {MAX_IMPORT // 1024 // 1024} MB")
    data = await asyncio.to_thread(file.read_bytes)
    part, ops, warnings = await call.room.bring_in(call.actor, file.name, data, id, at)
    read = f"Read {file.name}, as part {part} at {spot(ops[0]['at'])}."
    return await write(call, label, ops, [read, *_not_taken_over(warnings)])


def _not_taken_over(warnings: list[str]) -> list[str]:
    more = [f"  … and {len(warnings) - 8} more"] if len(warnings) > 8 else []
    listed = [f"  {warning[:300]}" for warning in warnings[:8]]
    return [f"Not taken over as it was; tell {PERSON}:", *listed, *more] if warnings else []


async def export_litematic(call: Call) -> str:
    session = await call.room.session()
    without = [f"NOT IN THE FILE, tell {PERSON}: {problem}." for problem in session.problems]
    if waiting := session.proposal:
        without.append(f"Without the proposal that waits: {proposal_line(waiting, call.actor)}.")
    written = await call.hub.export(call.room)
    return "\n".join(
        [
            f"Written, read back and compared: {written.path}",
            f"{written.blocks:,} blocks, {written.states:,} states, {' x '.join(map(str, written.size))} (x y z), "
            f"{written.bytes / 1024:,.0f} kB; its lowest corner is {spot(written.origin)} in the design.",
            *without,
            f"{PERSON} can also download it from {await call.link()}.",
        ]
    )


# taking back


async def proposal_withdraw(call: Call) -> str:
    def withdraw(session: Session) -> str:
        proposal = session.proposal
        if proposal is None:
            return "No proposal is waiting."
        if proposal.actor != call.actor:
            return (
                f"The waiting proposal isn't yours: {proposal_line(proposal, call.actor)}. Only {PERSON} can turn it down. (A thread "
                "whose tools were started again counts as another AI.)"
            )
        session.reject(proposal.id, call.actor)
        return f"Withdrawn: {proposal.label}. Nothing changed."

    return await call.room.run(withdraw)


async def undo(call: Call) -> str:
    return "\n".join(await _done(call, lambda session: session.undo(call.actor)))
