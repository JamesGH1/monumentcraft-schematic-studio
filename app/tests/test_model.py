"""Long random stories, with every answer of the session compared with `reference.py`: the blocks, whose hand
edits they are, what is stale, the files, what lands and what waits for James, what an undo takes back, and that
what was accepted is what was shown; also across restarts."""

import copy
import json
import re
from collections import Counter

import numpy as np
import pytest
from engine import DIRT, STONE, files, new_design, reopened
from reference import AIR, FENCE, Plain, Reference, Unheard, Wrong, changed, his_lost

from studio import decisions, history, store
from studio.design import DesignError
from studio.grid import SectionMap
from studio.proposal import Proposal, ProposalChanged

LIMIT = 40
AIS = ("ai:claude-code-1f3c", "ai:codex-77aa")
SPACE = np.array([[10, 0, 12], [21, 3, 19]])
"""A corner where four sections meet."""
BLOCKS = [f"minecraft:{name}" for name in ("gold_block", "oak_planks", "bricks", "quartz_block")]
VALUES = [STONE, DIRT, AIR, FENCE, "@FLOOR", "@WALL"]
HAND = re.compile(r"^(-?\d+)(?:\.\.(-?\d+))? (-?\d+) (-?\d+) (\S+) \| (\S+?)( \| ai)?$", re.MULTILINE)


class Story:
    def __init__(self, seed: int, folder):
        self.rng = np.random.default_rng(seed)
        self.tally: Counter[str] = Counter()
        self.session = new_design(folder, f"story{seed}")
        self.plain = Reference(LIMIT)
        roles = {role: {"block": BLOCKS[i]} for i, role in enumerate(("FLOOR", "WALL"))}
        self.plain.version = self.session.version
        self.do("james", [{"op": "palette_put", "name": "main", "roles": roles}])
        for name, block in (("wood", BLOCKS[1]), ("clay", BLOCKS[2])):
            self.do("james", [{"op": "palette_put", "name": name, "roles": {"FLOOR": {"block": block}}}])
        self.session.submit("james", "limit", [{"op": "settings", "ai_limit": LIMIT}])
        self.shown = None
        self.reopen()
        self.saved: dict[bytes, Plain] = {}
        """What the design was in each version of its history."""

    def hear(self, kind, payload):
        if kind == "proposal":
            self.shown = payload

    def pick(self, options):
        return options[self.rng.integers(len(options))]

    def spot(self):
        return self.rng.integers(SPACE[0], SPACE[1] + 1).tolist()

    def box(self):
        return [*self.spot(), *self.spot()]

    def op(self, actor):
        kinds = ["set"] * 5 + ["fill"] * 3 + ["part_put"] * 3
        kinds += ["replace", "copy", "clear_edits", "part_remove", "part_order", "palette_put", "use_palette"]
        kinds += ["keep_edits"]
        kind = self.pick(kinds + ["settings"] * (actor == "james"))
        parts = self.plain.now.order
        palette = self.pick(["main", "wood", "clay"])
        match kind:
            case "set":
                return {
                    "op": kind,
                    "cells": [[*self.spot(), self.pick(VALUES)] for _ in range(self.rng.integers(1, 9))],
                }
            case "fill":
                where = self.pick(["all", "air", "solid"])
                return {"op": kind, "box": self.box(), "value": self.pick(VALUES), "where": where}
            case "replace":
                return {
                    "op": kind,
                    "from": [self.pick([STONE, DIRT, *BLOCKS, "minecraft:oak_fence"])],
                    "to": self.pick(VALUES),
                }
            case "copy":
                return {"op": kind, "box": self.box(), "to": self.spot()}
            case "clear_edits" | "keep_edits":
                return {"op": kind, "box": self.box()}
            case "part_put":
                size = {k: int(self.rng.integers(1, 6)) for k in ("width", "height", "depth")}
                params = size | {"value": self.pick(VALUES[:3] + VALUES[4:] * 2)}
                own = self.pick([None, None, "wood", "clay"])
                name = self.pick(["a", "b", "c"])
                return {
                    "op": kind,
                    "id": name,
                    "generator": "box",
                    "params": params,
                    "at": self.spot(),
                    "palette": own,
                    "below": self.pick([None, None, None, *parts]),
                }
            case "part_remove":
                return {"op": kind, "id": self.pick(["a", "b", "c"])}
            case "part_order":
                return {"op": kind, "ids": self.rng.permutation(parts).tolist() if parts else []}
            case "palette_put":
                role = self.pick(["FLOOR", "FLOOR", "WALL"])
                return {
                    "op": kind,
                    "name": palette,
                    "roles": {role: self.pick([{"block": self.pick(BLOCKS)}] * 5 + [None])},
                }
            case "use_palette":
                return {"op": kind, "name": palette}
        return {"op": kind, "area": self.pick([None, None, self.box()])}

    def ops(self, actor):
        return [self.op(actor) for _ in range(self.pick([1, 1, 1, 2, 3]))]

    # steps: do it here and there; both must land, ask James, or fail alike

    def both(self, name, plain, real):
        before = self.plain.now
        try:
            outcome, expected = plain()
        except (Wrong, Unheard) as failure:
            outcome = "wrong" if isinstance(failure, Wrong) else "unheard"
            with pytest.raises(DesignError) as raised:
                real()
            assert isinstance(raised.value, decisions.Unheard) == (outcome == "unheard"), raised.value
        else:
            done = real()
            assert (outcome == "asked") == isinstance(done, Proposal)
            assert done.blocks.total == len(changed(before.blocks(), expected.blocks()))
            if outcome == "asked":
                assert blocks_of(self.session, done.after.blocks) == expected.blocks()
                assert done.hand == his_lost(before, expected) and self.shown is done
                loose = {row[:3] for row in expected.stale()} - {row[:3] for row in before.stale()}
                assert done.stale == len(loose)
        assert self.session.version == self.plain.version
        self.tally[f"{name} {outcome}"] += 1

    def do(self, actor, ops):
        self.both(
            "submit", lambda: self.plain.submit(actor, ops), lambda: self.session.submit(actor, "step", ops)
        )

    def reopen(self):
        self.session = reopened(self.session)
        self.session.listen(self.hear)
        self.plain.reopen(self.session.version)
        self.shown = self.session.proposal

    def step(self):
        plain, session = self.plain, self.session
        kind = self.pick(["edit"] * 9 + ["undo", "undo", "undo", "redo", "save", "reopen", "restore", "hear"])
        if plain.waiting and self.rng.random() < 0.3:
            kind = self.pick(["accept", "accept", "refresh", "refresh", "reject"])
        actor = self.pick(["james", "james", *AIS])
        match kind:
            case "edit":
                self.do(actor, self.ops(actor))
            case "undo":
                known = [step.version for step in plain.done] if self.rng.random() < 0.3 else []
                version = self.pick([*known, 5]) if known else None
                self.both(
                    kind, lambda: plain.turn(actor, False, version), lambda: session.undo(actor, version)
                )
            case "redo":
                self.both(kind, lambda: plain.turn(actor, True), lambda: session.redo(actor))
            case "hear":
                for ai in AIS:
                    assert bool(session.tell(ai)) == (ai in plain.untold)
                plain.untold.clear()
            case "refresh":
                was = session.proposal
                raised = session.refresh()
                assert raised == (session.proposal.revision == was.revision + 1)
            case "accept":
                self.accept()
            case "reject":
                by = self.pick(["james", plain.waiting.actor])
                session.reject(session.proposal.id, by)
                plain.reject(by)
            case "save":
                session.save_point()
            case "reopen":
                self.tally[f"reopen {'with a proposal' if plain.waiting else 'without'}"] += 1
                self.reopen()
            case "restore":
                commit = self.pick(session.history(6))
                old = copy.deepcopy(self.saved.get(tree_of(session, commit.id)))
                if old is None:  # from before the story began
                    return
                session.restore(commit.id)
                old.area = plain.now.area
                plain.land_new(old, "james", "james")

    def accept(self):
        """James accepts the revision he heard of last. Nothing may land then that he has not seen: it is what
        that revision showed, but for cells where the design itself changed since."""
        session, plain, shown = self.session, self.plain, self.shown
        page = session.blocks.copy()
        was, base, seen = (blocks_of(session, b) for b in (shown.on.blocks, page, shown.after.blocks))
        try:
            session.accept(shown.id, shown.revision, "james")
        except ProposalChanged:
            assert self.shown is session.proposal and self.shown.revision > shown.revision
            self.tally["accept changed"] += 1
            return
        except DesignError as e:
            assert "can't be built any more" in str(e) and shown.problem
            with pytest.raises(Wrong):
                plain.proposed()
            self.tally["accept stuck"] += 1
            return
        assert self.shown.revision == shown.revision
        for key, section in self.shown.sections.items():
            page.put(key, section.copy())
        assert session.blocks == page
        landed = blocks_of(session, session.blocks)
        assert set(changed(landed, seen)) <= set(changed(was, base))
        plain.accept()
        self.tally["accept done"] += 1

    def check(self):
        session, now = self.session, self.plain.now
        assert (session.proposal is None) == (self.plain.waiting is None)
        latest = [step.version for step in self.plain.done if step.by != "james"][-1:]
        assert [step.version for step in filter(None, [session.steps.undoable])] == latest
        assert blocks_of(session, session.blocks) == now.blocks()
        hand = session.design.hand
        spots, ids = hand.values.cells()
        names = session.composer.source.names
        edits = {
            tuple(spot): (names[i], names[hand.expect.get(*spot)], "ai" if hand.by_ai.get(*spot) else "james")
            for spot, i in zip(spots.tolist(), ids, strict=True)
        }
        assert edits == now.hand
        assert hand.by_ai.count() == sum(by == "ai" for *_, by in edits.values())
        found, cells = session.stale(10**6)
        assert found.count == len(cells) and sorted(
            (c.x, c.y, c.z, c.value, c.made_over, c.now_over, c.by) for c in cells
        ) == sorted(now.stale())
        for by in ("james", "ai"):
            assert session.hand_edits(by=by).count == sum(edit[2] == by for edit in now.hand.values())
        self.check_files()

    def check_files(self):
        now, on_disk = self.plain.now, files(self.session)
        found = {}
        for name, text in on_disk.items():
            if name.startswith("hand/"):
                for x, x2, y, z, value, under, ai in HAND.findall(text.decode()):
                    for i in range(int(x), int(x2 or x) + 1):
                        found[i, int(y), int(z)] = value, under, "ai" if ai else "james"
        assert found == now.hand
        settings = json.loads(on_disk["design.json"])
        assert (settings["parts"], settings["palette"]) == (now.order, now.palette)
        parts = {name for name in on_disk if name.startswith("parts/")}
        assert parts == {f"parts/{name}.json" for name in now.parts}


def blocks_of(session, blocks: SectionMap) -> dict:
    spots, ids = blocks.cells()
    names = session.states.names
    return {tuple(spot): names[i] for spot, i in zip(spots.tolist(), ids, strict=True)}


def tree_of(session, commit: str) -> bytes:
    return session.store.git._run("rev-parse", f"{commit}^{{tree}}")


def tell(seed, folder, steps):
    story = Story(seed, folder)
    for number in range(steps):
        try:
            story.step()
            story.check()
        except BaseException as e:
            e.add_note(f"story {seed}, step {number}")
            raise
        remember(story)
    return story


def remember(story):
    if not story.session.store.git._run("status", "--porcelain"):
        tree = tree_of(story.session, "HEAD")
        story.saved.setdefault(tree, copy.deepcopy(story.plain.now))


@pytest.fixture(autouse=True)
def not_waiting_for_the_disk(monkeypatch):
    monkeypatch.setattr(store, "_sync", lambda handle: None)
    monkeypatch.setattr(history, "SETTINGS", (*history.SETTINGS, "core.fsync=none"))


@pytest.mark.parametrize("seed", range(3))
def test_a_random_story_matches_the_plain_rules(seed, tmp_path):
    story = tell(seed, tmp_path, 100)
    assert story.tally["submit landed"] > 10


@pytest.mark.slow
def test_many_random_stories_match_the_plain_rules(tmp_path):
    total: Counter[str] = Counter()
    for seed in range(100, 130):
        total += tell(seed, tmp_path, 200).tally
    print(total)
    assert min(total[f"accept {how}"] for how in ("done", "changed", "stuck")) > 5
    assert min(total[f"submit {how}"] for how in ("landed", "asked", "wrong", "unheard")) > 50
    assert total["undo landed"] > 50 and total["undo asked"] > 10 and total["reopen with a proposal"] > 10
