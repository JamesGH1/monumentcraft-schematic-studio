"""One call of a tool: which AI asks, about which design, and which state of it the answer is about."""

from __future__ import annotations

from dataclasses import dataclass, field

from .actors import who
from .compose import Model
from .decisions import Decision
from .hub import Hub
from .room import Room
from .session import Session


class Refused(ValueError):
    """The call can't be done as asked; the message says what to do instead."""


@dataclass
class Answer:
    text: str
    pictures: list[bytes] = field(default_factory=list)


@dataclass
class Call:
    hub: Hub
    actor: str
    _room: Room | None

    @property
    def room(self) -> Room:
        assert self._room is not None
        return self._room

    async def link(self) -> str:
        return f"{await self.hub.address()}/d/{self.room.slug}"

    async def news(self) -> list[Decision]:
        """What became of its suggestions, unless it was told before."""
        if not (await self.room.session()).untold(self.actor):
            return []
        return await self.room.run(lambda session: session.tell(self.actor))


def shown(call: Call, session: Session, show: str | None) -> tuple[Model, list[str]]:
    """The design an AI wants to look at, and the line that tells it which one that is, if there are two.

    The author of a waiting proposal looks at the proposal unless it says otherwise: that is what it works on."""
    proposal = session.proposal
    if proposal is None:
        if show in (None, "current"):
            return session.model, []
        raise Refused("no proposal is waiting, so there is only the design as it is; leave show out")
    mine = proposal.actor == call.actor
    whose = "your waiting proposal" if mine else f"the waiting proposal by {who(proposal.actor)}"
    if show == "current" or (show is None and not mine):
        return session.model, [f"The design as it is, without {whose}."]
    if proposal.problem:
        return session.model, [
            f"The design as it is: {whose} can't be built on it any more ({proposal.problem})."
        ]
    return proposal.after, [f"With {whose}, which is not in the design yet (show=current leaves it out)."]
