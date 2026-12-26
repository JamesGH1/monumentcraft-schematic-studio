"""How the tools say things: short, true, and useful for the next step."""

from __future__ import annotations

import re
import time
from collections.abc import Iterable

import numpy as np

from .actors import who
from .changes import Change
from .compare import BlockDiff
from .grid import Box
from .proposal import Proposal


def size(box: Box | None) -> str:
    if box is None:
        return "Empty"
    x1, y1, z1, x2, y2, z2 = box
    return f"{x2 - x1 + 1} x {y2 - y1 + 1} x {z2 - z1 + 1} (x {x1}..{x2}, y {y1}..{y2}, z {z1}..{z2})"


def spot(cell: Iterable[int]) -> str:
    return " ".join(map(str, cell))


def place(box: Iterable[int]) -> str:
    """Where something is, when its size doesn't matter."""
    low, high = spot(tuple(box)[:3]), spot(tuple(box)[3:])
    return low if low == high else f"{low} to {high}"


def short(text: str) -> str:
    """Block states without what goes without saying."""
    text = text.replace("minecraft:", "").replace("waterlogged=false,", "")
    return text.replace(",waterlogged=false", "").replace("[waterlogged=false]", "")


def number(count: int, thing: str) -> str:
    """`1 block`, `2 blocks`."""
    return f"{count:,} {thing}{'s' * (count != 1)}"


def when(moment: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(moment))


def ranges(numbers: Iterable[int]) -> str:
    """`[1, 2, 3, 7]` -> `1..3, 7`."""
    runs: list[list[int]] = []
    for number in numbers:
        if runs and number == runs[-1][1] + 1:
            runs[-1][1] = number
        else:
            runs.append([number, number])
    return ", ".join(str(a) if a == b else f"{a}..{b}" for a, b in runs)


def summary_of(code: str) -> str:
    """The first line of a generator's description."""
    found = re.match(r'\s*(?:"""|\'\'\')\s*(.+)', code)
    return found[1].strip("\"' ")[:150] if found else "no description"


# counts


def merged(counts: Iterable[tuple[str, int]]) -> list[tuple[str, int]]:
    """Counts by block, whichever way it faces, most first."""
    totals: dict[str, int] = {}
    for state, count in counts:
        block = short(state).partition("[")[0]
        totals[block] = totals.get(block, 0) + int(count)
    return sorted(totals.items(), key=lambda pair: -pair[1])


def in_a_row(counts: list[tuple[str, int]], limit: int) -> str:
    rest = counts[limit:]
    more = [f"{number(len(rest), 'more kind')} {sum(n for _, n in rest):,}"] if rest else []
    return ", ".join([f"{name} {count:,}" for name, count in counts[:limit]] + more)


def in_a_table(counts: list[tuple[str, int]], limit: int) -> list[str]:
    rest = counts[limit:]
    lines = [f"{count:>9,}  {name}" for name, count in counts[:limit]]
    return lines + ([f"{sum(n for _, n in rest):>9,}  in {len(rest)} more states"] if rest else [])


# changes


def tally(blocks: BlockDiff) -> str:
    return f"+{blocks.added:,} -{blocks.removed:,} ~{blocks.changed:,} blocks"


def what_changes(
    blocks: BlockDiff, entries: tuple[str, ...], written: str, counted: bool = False
) -> list[str]:
    """`written` says of the entries that they are, or would be; `counted`, that the tally was told already."""
    lines = []
    if blocks.total:
        lines.append(
            f"{'' if counted else f'{tally(blocks)} (added, removed, changed) '}in {size(blocks.box)}"
        )
        for title, counts in (("now", blocks.gained), ("before", blocks.lost)):
            if counts:
                lines.append(f"  {title}: {in_a_row(merged(counts.items()), 6)}")
    elif entries:
        lines.append("No block looks different.")
    return [*lines, f"{written}: {', '.join(entries)}"] if entries else lines


def headline(change: Change, reader: str) -> str:
    """`James: Gold rail`, or `James took back your change: Stone floor`."""
    maker = who(change.actor)
    if not change.verb:
        return f"{maker}: {change.title}"
    known = {reader: "your change", change.actor: "an earlier change"}
    whose = known.get(change.whose, f"a change by {who(change.whose)}")
    return f"{maker} {'took' if change.verb == 'Undo' else 'brought'} back {whose}: {change.title}"


def loosened_line(cells: np.ndarray) -> list[str]:
    """`cells` are hand edits that lose what they were made for."""
    if not len(cells):
        return []
    places = "; ".join(map(spot, cells[:5].tolist())) + ("; …" if len(cells) > 5 else "")
    return [
        f"CHECK: hand edits stay where the blocks under them change, {len(cells):,} in all: {places}. "
        "Do they still make sense?"
    ]


def proposal_line(proposal: Proposal, reader: str) -> str:
    steps, mine = len(proposal.labels), proposal.actor == reader
    line = f"{proposal.label}, by {'you' if mine else who(proposal.actor)}: {tally(proposal.blocks)}"
    if steps > 1:
        line += f" in {steps} steps"
    if proposal.problem:
        line += f". It can't be built on the design any more: {proposal.problem}"
        line += ". proposal_withdraw, then send again what still makes sense" if mine else ""
    return line
