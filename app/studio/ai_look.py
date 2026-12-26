"""The tools that look: they change nothing, and never wait for somebody else's change."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from . import connect, probe, sandbox
from .actors import HUMAN, PERSON, who
from .ai_call import Answer, Call, Refused, shown
from .ai_texts import (
    headline,
    in_a_row,
    in_a_table,
    merged,
    number,
    place,
    proposal_line,
    ranges,
    short,
    size,
    spot,
    summary_of,
    what_changes,
    when,
)
from .changes import Change
from .compose import Model
from .content import library, library_palettes
from .decisions import told
from .design import Part, box_mask, check_box, integers, part_to_json
from .grid import Box, SectionMap, Table
from .render import MAX_PIXELS, diff_sheet, sheet
from .session import Session

MAX_LAYER = 64
KEEP_PICTURES = 60
WAIT_SECONDS = 45
SYMBOLS = "#=+*%@&$OXHMWBDGKNPQRSUVZACEFIJLTYabcdefghijkmnopqrstuvwxyz0123456789~^!?;:<>/|"


async def designs_list(call: Call) -> str:
    found = await asyncio.to_thread(call.hub.listing)
    if not found:
        return "There are no designs yet; design_create makes one."
    return "\n".join(f"{d['slug']}: {d['name']} (last changed {when(d['changed'])})" for d in found)


# the design in words


async def design_info(call: Call) -> str:
    news = told(await call.news())
    session = await call.room.session()
    link = await call.link()
    return "\n".join([*news, await asyncio.to_thread(_info, session, call, link)])


def _info(session: Session, call: Call, link: str) -> str:
    model, version, proposal = session.model, session.version, session.proposal
    design, blocks, settings = model.design, model.blocks, model.design.settings
    lines = [
        f"{settings.name} (design {call.room.slug}), Minecraft {settings.minecraft}, version {version}",
        f"Link for {PERSON}: {link}",
        f"{size(blocks.box())}, {blocks.count():,} blocks",
    ]
    if proposal:
        entries = f". It writes {', '.join(proposal.entries)}" if proposal.entries else ""
        lines.append(
            f"WAITING FOR {PERSON.upper()}, not in what follows: {proposal_line(proposal, call.actor)}{entries}"
        )
    lines += [f"PROBLEM: {problem}" for problem in model.problems]
    lines += ["", "Parts, bottom to top (* a default):" if design.parts else "No parts yet."]
    for name in settings.order:
        lines.append(f"- {name}: {_part(design.parts[name], design.generators)}")
        if marks := model.placed[name].marks:
            shown_marks = [f"{mark} {place(box)}" for mark, box in list(marks.items())[:20]]
            lines.append(f"  marks: {'; '.join(shown_marks)}{'; …' if len(marks) > 20 else ''}")
    for name, roles in sorted(design.palettes.items()):
        used = " (in use)" if name == settings.palette else ""
        listed = [
            f"{role}: {', '.join(f'{k} {short(b)}' for k, b in kinds.items())}"
            for role, kinds in roles.items()
        ]
        lines.append(f"Palette {name}{used}: {'; '.join(listed) or 'empty'}")
    lines.append(f"Palettes in the library: {', '.join(library_palettes())}")
    used = in_a_row(merged(_named(blocks.counts(), session.states)), 15)
    lines += ["", *([f"Most used: {used}", ""] if used else [])]
    lines += _hand_edits(session)
    lines.append(
        f"You may change up to {settings.ai_limit:,} blocks at a time on your own, and none of {PERSON}'s hand "
        "edits; anything more has to wait for an answer."
        + (f" You may only write inside {list(settings.area)}." if settings.area else "")
    )
    return "\n".join(lines)


def _hand_edits(session: Session) -> list[str]:
    his, others = session.hand_edits(HUMAN, 10), session.hand_edits("ai", 0)
    lines = [f"Hand edits on top of the parts: {his.count:,} by {PERSON}, {others.count:,} by AIs"]
    if his.count:
        cells = [f"{spot(cell[:3])} {short(cell[3])}" for cell in his.cells]
        lines.append(
            f"  {PERSON}'s lie within {place(his.box or ())}: {'; '.join(cells)}{'; …' if his.count > 10 else ''}"
        )
    stale, first = session.stale(10)
    if stale.count:
        lines.append(
            f"  {stale.count:,} sit on a part that changed since they were made; check these with {PERSON}:"
        )
        lines += [
            f"    {c.x} {c.y} {c.z}: {short(c.value)}, made over {short(c.made_over)}, now over {short(c.now_over)}"
            for c in first
        ]
    return lines


def _part(part: Part, generators: dict[str, str]) -> str:
    where = f"at {spot(part.at)}, rotate {part.rotate}"
    where += f", mirror {part.mirror}" if part.mirror else ""
    where += f", palette {part.palette}" if part.palette else ""
    if part.source:
        return f"{part_to_json(part)['import']}, {where}"
    code = generators.get(part.generator or "") or library().get(part.generator or "", "")
    try:
        defaults = {name: about["default"] for name, about in _described(code).items()}
    except sandbox.GeneratorError:
        defaults = {}  # it is broken, and `problems` says how
    params = [
        f"{k}={json.dumps(part.params.get(k, v))}{'' if k in part.params else '*'}"
        for k, v in defaults.items()
    ]
    params += [f"{k}={json.dumps(v)}" for k, v in part.params.items() if k not in defaults]
    return f"generator {part.generator}, {where}, {' '.join(params) or 'no parameters'}"


_described = lru_cache(64)(sandbox.describe)


async def changes_since(call: Call, version: int) -> str:
    news = told(await call.news())
    session = await call.room.session()
    since = session.changes_since(version, not_by=call.actor)
    if not since.complete:
        lines = [
            f"Version {version} is not one the studio still remembers (now: {since.version}), most likely because it "
            "was restarted. Anything may have changed: start again with design_info."
        ]
    elif not since.changes:
        lines = [f"Nobody else changed anything since version {version}. Now: {since.version}."]
    else:
        lines = [
            f"{number(len(since.changes), 'change')} by others since version {version}; now {since.version}."
        ]
        if len(since.changes) > 20:
            lines.append("The last 20:")
        for change in since.changes[-20:]:
            lines += _change(change, call.actor)
    return "\n".join([*news, *lines])


def _change(change: Change, reader: str) -> list[str]:
    lines = [f"\nVersion {change.version}, {when(change.time)}, {headline(change, reader)}"]
    lines += what_changes(change.blocks, change.entries, "Written")
    cells = change.blocks.sample[:25]
    lines += [f"  {x} {y} {z}: {short(before)} -> {short(after)}" for x, y, z, before, after in cells]
    if change.blocks.total > len(cells):
        lines.append(f"  … {change.blocks.total - len(cells):,} more")
    return lines


# blocks


async def blocks_query(
    call: Call,
    box: list[int] | None = None,
    form: str = "layers",
    points: list[list[int]] | None = None,
    show: str | None = None,
) -> str:
    session = await call.room.session()
    model, says = shown(call, session, show)
    if points is not None:
        return "\n".join([*says, *_points(model, session.states, points)])
    within = check_box(box) if box is not None else None
    if form == "counts":
        text = await asyncio.to_thread(_counted, model.blocks, session.states, within)
    elif within is None:
        raise Refused("layers need a box [x1,y1,z1,x2,y2,z2]; for the whole design use form=counts")
    else:
        text = await asyncio.to_thread(_layers, model.blocks, session.states, within)
    return "\n".join([*says, *text])


def _points(model: Model, states: Table, points: list[list[int]]) -> list[str]:
    if len(points) > 100:
        raise Refused("at most 100 points at once; use a box")
    lines = []
    for point in points:
        x, y, z = integers(point, 3, "a point")
        owners = [layer.name or "hand edit" for layer in model.layers if layer.cells.get(x, y, z)]
        whose = f" ({owners[-1]}{', over ' + owners[-2] if len(owners) > 1 else ''})" if owners else ""
        lines.append(f"{x} {y} {z}: {short(states[model.blocks.get(x, y, z)])}{whose}")
    return lines


def _counted(blocks: SectionMap, states: Table, box: Box | None) -> list[str]:
    counts = _named(_counts(blocks, box), states)
    listed = in_a_table([(short(state), count) for state, count in counts], 60)
    return [f"{size(box or blocks.box())}: {sum(n for _, n in counts):,} blocks", *listed]


def _counts(blocks: SectionMap, box: Box | None) -> dict[int, int]:
    if box is None:
        return blocks.counts()
    inside = SectionMap()
    for key, section in blocks.sections.items():
        if all(key[a] * 16 <= box[a + 3] and key[a] * 16 + 15 >= box[a] for a in range(3)):
            inside.put(key, section * box_mask(box, key))
    return inside.counts()


def _layers(blocks: SectionMap, states: Table, box: Box) -> list[str]:
    x1, y1, z1, x2, y2, z2 = box
    wide, high, deep = x2 - x1 + 1, y2 - y1 + 1, z2 - z1 + 1
    if wide > MAX_LAYER or deep > MAX_LAYER or wide * high * deep > 200_000:
        raise Refused(
            f"{wide} x {high} x {deep} is too much to print: at most {MAX_LAYER} by {MAX_LAYER} and a few layers. "
            "Take a smaller box, form=counts, or render"
        )
    dense = blocks.dense((x1, y1, z1), (x2, y2, z2))
    ids, counts = np.unique(dense, return_counts=True)
    order = [int(i) for i in ids[np.argsort(-counts)] if i]
    symbols = {0: "."} | {i: SYMBOLS[n] if n < len(SYMBOLS) else "?" for n, i in enumerate(order)}
    layers: dict[str, list[int]] = {}
    for y in range(high):
        rows = [f"{z1 + z:>6} {''.join(symbols[int(i)] for i in row)}" for z, row in enumerate(dense[y])]
        layers.setdefault("\n".join(rows), []).append(y1 + y)
    text = [f"x {x1}..{x2} left to right; each row starts with its z, north on top; . is air"]
    text += [f"{symbols[i]} {short(states[i])}" for i in order[: len(SYMBOLS)]]
    for picture, ys in layers.items():
        text += ["", f"y {ranges(ys)}", "(all air)" if not re.search(r" .*[^. ]", picture) else picture]
    return text


def _named(counts: dict[int, int], states: Table) -> list[tuple[str, int]]:
    return [(states[i], count) for i, count in sorted(counts.items(), key=lambda pair: -pair[1])]


def _alone(session: Session, model: Model, names: Sequence[str]) -> tuple[SectionMap, Table]:
    """Some parts as they would look if there were nothing else: whole, and joined to nothing outside them."""
    if unknown := [name for name in names if name not in model.placed]:
        known = ", ".join(model.design.settings.order) or "none yet"
        raise Refused(f"there is no part {unknown[0][:64]!r}; the parts are: {known}")
    raw: dict[tuple[int, int, int], np.ndarray] = {}
    for layer in model.layers[:-1]:
        if layer.name in names:
            for key, section in layer.cells.sections.items():
                ids = layer.materials.ids[section]
                raw[key] = np.where(section != 0, ids, raw[key]) if key in raw else ids
    # Tables of our own, because this doesn't run in the design's thread.
    values, states = Table(names=list(session.composer.values.names)), Table()
    blocks = SectionMap()
    for key, section in connect.settle(SectionMap(raw), values, states).items():
        blocks.put(key, section)
    return blocks, states


# numbers


async def measure(
    call: Call,
    what: str = "summary",
    axis: str | None = None,
    block: str | None = None,
    box: list[int] | None = None,
    part: list[str] | None = None,
    show: str | None = None,
) -> str:
    session = await call.room.session()
    model, says = shown(call, session, show)
    within = check_box(box) if box is not None else None
    if what == "profile" and axis is None:
        raise Refused("profile needs an axis: x, y or z")
    if what == "find" and block is None:
        raise Refused("find needs a block, like lantern")
    if what == "find" and box is not None:
        raise Refused("find looks through the whole design; leave the box out")

    def look() -> list[str]:
        blocks, states = _alone(session, model, part) if part else (model.blocks, session.states)
        if what == "profile":
            return _profile(probe.profile(blocks, axis or "", within), axis or "")
        if what == "find":
            return _found(probe.find(blocks, states, block or ""))
        found = probe.measure(blocks, states, within)
        if not found["blocks"]:
            return ["There are no blocks here."]
        if what == "levels":
            return ["Blocks per level:", *(f"y {y}: {n:,}" for y, n in found["levels"].items())]
        return _summary(found, merged(_named(_counts(blocks, within), states)))

    alone = [f"Only {', '.join(part)}, as if nothing else were there."] if part else []
    return "\n".join([*says, *alone, *await call.hub.heavy(look)])


def _summary(found: dict[str, Any], counts: list[tuple[str, int]]) -> list[str]:
    lines = [
        f"{size(tuple(found['box']))}: {found['blocks']:,} blocks",
        f"Most used: {in_a_row(counts, 12)} (all states: blocks_query form=counts)",
    ]
    for axis, sides in (("x", "East and west"), ("z", "North and south")):
        mirror = found["symmetry"][axis]
        line = f"{sides} mirror each other across {axis}={mirror['middle']:g}: "
        if "mismatches" not in mirror:
            lines.append(line + "exactly")
            continue
        lines.append(
            f"{line}{mirror['matching']:.2%}; {mirror['different']:,} cells differ, within {place(mirror['box'])}"
        )
        lines += [
            f"  {spot(cell['at'])} is {short(cell['is'])}; like the other side it would be {short(cell['should_be'])}"
            for cell in mirror["mismatches"][:3]
        ]
    pieces = found["pieces"]
    if pieces["count"] == 1:
        return [*lines, "All in one piece."]
    lines.append(
        f"{pieces['count']:,} pieces that touch nowhere (corner to corner is no touch); the biggest has "
        f"{pieces['biggest']:,} blocks, the next:"
    )
    return lines + [
        f"  {number(piece['blocks'], 'block')} with {short(piece['one_block'])} at {place(piece['box'])}"
        for piece in pieces["others"][:5]
    ]


def _profile(rows: list[list[int]], axis: str) -> list[str]:
    a, b = (other for other in "xyz" if other != axis)
    lines = [f"How far the blocks reach in {a} and {b}, slice by slice along {axis}:"]
    for first, last, a1, a2, b1, b2 in rows:
        lines.append(
            f"{axis} {first if first == last else f'{first}..{last}'}: {a} {a1}..{a2}, {b} {b1}..{b2}"
        )
    return lines if rows else ["There are no blocks here."]


def _found(found: dict[str, Any]) -> list[str]:
    if not found["count"]:
        return ["None."]
    shown_all = found["count"] == len(found["positions"])
    return [
        f"{found['count']:,} within {place(found['box'])}{'' if shown_all else ', the lowest ones:'}",
        "; ".join(map(spot, found["positions"])),
    ]


# pictures


async def render(
    call: Call,
    views: list[str] | None = None,
    show: str | None = None,
    box: list[int] | None = None,
    part: list[str] | None = None,
    size: int = MAX_PIXELS,
) -> Answer:
    session = await call.room.session()
    within = check_box(box) if box is not None else None
    diff = show == "diff"
    if diff and part:
        raise Refused("show=diff is about the whole design; give a box instead of a part")
    before = session.model
    model, says = shown(call, session, "proposal" if diff else show)
    if diff:
        if model is before:
            raise Refused(says[0])
        says = [
            f"What the waiting proposal changes, in the colours {PERSON} sees: green added, red removed, violet changed, "
            f"yellow {PERSON}'s own hand edits that it would replace or remove."
        ]
        his = session.proposal.hand_cells if session.proposal else None
    views = views or (["iso", "top", "south"] if diff else ["iso", "iso nw", "south", "east", "top"])

    def draw() -> bytes:
        if diff:
            return diff_sheet(before.blocks, model.blocks, views, size, within, his)
        blocks, states = _alone(session, model, part) if part else (model.blocks, session.states)
        return sheet(blocks, states, views, size, within)

    picture = await call.hub.heavy(draw)
    file = await asyncio.to_thread(_keep_picture, call.room.path, picture)
    says += [f"Only {', '.join(part)}, as if nothing else were there."] if part else []
    says += [f"{MAX_PIXELS} pixels is the most, so it is that and not {size}."] if size > MAX_PIXELS else []
    return Answer("\n".join([*says, f"Views: {', '.join(views)}. Saved as {file}"]), [picture])


def _keep_picture(design: Path, picture: bytes) -> Path:
    folder = design / ".studio" / "renders"
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() // 1000 % 1_000_000:06}.png"
    file.write_bytes(picture)
    for old in sorted(folder.glob("*.png"))[:-KEEP_PICTURES]:
        old.unlink(missing_ok=True)
    return file


# generators


async def generator_guide(_call: Call) -> str:
    return (Path(sandbox.LIBRARY) / "GUIDE.md").read_text()


async def generator_read(call: Call, name: str | None = None) -> str:
    own = (await call.room.session()).design.generators
    if name is None:
        listed = [f"{n} (this design's): {summary_of(code)}" for n, code in sorted(own.items())]
        listed += [f"{n} (library): {summary_of(code)}" for n, code in library().items() if n not in own]
        return "\n".join(listed)
    code = own.get(name) or library().get(name)
    if code is None:
        raise Refused(f"there is no generator {name[:64]!r}; without a name this tool lists them all")
    source = (
        f"this design's own ({call.room.path / 'generators' / name}.py)"
        if name in own
        else "from the library; generator_write under this name makes a copy"
    )
    return f"{name}, {source}\n\n{await asyncio.to_thread(_parameters, code)}\n\n{code}"


def _parameters(code: str) -> str:
    try:
        described = _described(code)
    except sandbox.GeneratorError as error:
        return f"Its parameters can't be read: {error}"
    lines = []
    for name, about in described.items():
        allowed = f"{about['low']} to {about['high']}" if about.get("low") is not None else ""
        allowed = ", ".join(about.get("options") or ()) or allowed or "true or false"
        lines.append(f"{name} = {json.dumps(about['default'])} ({allowed}): {about['help']}")
    return "\n".join(lines) or "It takes no parameters."


# waiting


async def proposal_wait(call: Call, seconds: int = WAIT_SECONDS) -> str:
    session = await call.room.session()
    waited_for = session.proposal
    if waited_for and not session.untold(call.actor):
        await call.room.decision(waited_for.id, max(1, min(seconds, WAIT_SECONDS)))
    if news := told(await call.news()):
        return "\n".join(news)
    session = await call.room.session()  # another one, when the design was opened again meanwhile
    if still := session.proposal:
        line = proposal_line(still, call.actor)
        if still.actor == call.actor:
            return (
                f"Still waiting for {PERSON}: {line}\nThe place to decide: {await call.link()}. "
                f"Call proposal_wait again if {PERSON} is here, or end your turn and say it is waiting."
            )
        return (
            f"None of yours is waiting, but another AI's: {line}. {PERSON} decides about it, and there can be only "
            "one: work on another design, or call this again."
        )
    if waited_for and waited_for.actor != call.actor:
        return f"The proposal by {who(waited_for.actor)} is decided. None waits now, so yours can come."
    last = next((d for d in reversed(tuple(session.decisions)) if d.actor == call.actor), None)
    return f"No proposal is waiting. {f'Your last one, {last.label!r}: {last.text}' if last else ''}".strip()
