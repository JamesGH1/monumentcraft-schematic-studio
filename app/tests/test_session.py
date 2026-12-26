"""The promises a session makes, as small stories with James and an AI."""

import re
import subprocess

import pytest
from engine import DIRT, GENERATORS, GLASS, STONE, at, box, cells, files, new_design, put, reopened

from studio import compose
from studio.changes import Change
from studio.compose import Missing
from studio.decisions import Unheard
from studio.design import DesignError
from studio.hand_edits import StaleCell
from studio.history import Git
from studio.proposal import Proposal, ProposalChanged
from studio.sandbox import GeneratorError

AI, OTHER = "ai:claude-code-1f3c", "ai:claude-code-77aa"


@pytest.fixture
def design(tmp_path):
    """A 40x40 quartz floor at height 0."""
    session = new_design(tmp_path)
    session.submit("james", "floor", [put("floor", params={"width": 40, "depth": 40})])
    session.save_point()
    return session


@pytest.fixture
def strict(design):
    """The same, and everything an AI does waits for James."""
    design.submit("james", "limit", [{"op": "settings", "ai_limit": 0}])
    design.save_point()
    return design


def accept(design, proposal):
    return design.accept(proposal.id, proposal.revision, "james")


def fill(box, value, **more):
    return {"op": "fill", "box": box, "value": value, **more}


# hand edits


def test_a_hand_edit_survives_new_parameters_and_is_flagged(design):
    design.submit("james", "marks", [cells((3, 0, 3, STONE), (35, 0, 3, STONE))])
    design.submit("james", "smaller", [put("floor", params={"width": 20})])
    assert (at(design, 3, 0, 3), at(design, 35, 0, 3), at(design, 34, 0, 3)) == ("stone", "stone", "air")
    found, (cell,) = design.stale()
    assert (found.count, found.box) == (1, (35, 0, 3, 35, 0, 3))
    assert cell == StaleCell(35, 0, 3, STONE, "@FLOOR", "-", "james")

    again = reopened(design)
    assert again.stale() == design.stale() and again.blocks.count() == design.blocks.count()

    # "I mean it": by setting it again, or by saying so
    design.submit("james", "keep it", [cells((35, 0, 3, STONE))])
    assert design.stale()[0].count == 0


def test_keeping_edits_says_that_they_are_fine_where_they_are(design):
    design.submit("james", "marks", [cells((3, 0, 3, STONE), (35, 0, 3, STONE), (36, 0, 20, STONE))])
    design.submit("james", "smaller", [put("floor", params={"width": 20})])
    before = design.blocks
    design.submit("james", "fine", [{"op": "keep_edits", "box": [30, 0, 0, 39, 0, 9]}])
    assert [(c.x, c.z) for c in design.stale()[1]] == [(36, 20)]
    design.submit("james", "all fine", [{"op": "keep_edits", "box": None}])
    assert design.stale()[0].count == 0 == reopened(design).stale()[0].count and design.blocks == before
    # they are his, so what an AI says about them waits for him; and the part coming back is news again
    design.submit("james", "wider", [put("floor", params={"width": 40})])
    assert design.stale()[0].count == 2
    waiting = design.submit(AI, "fine", [{"op": "keep_edits"}])
    assert isinstance(waiting, Proposal) and (waiting.hand, waiting.stale) == (2, 0)


def test_what_james_paints_is_his_also_where_it_was_so_already(design):
    """The part may change under it; what an AI only repeats is no edit."""
    design.submit("james", "try", [cells((3, 0, 3, STONE), (0, 9, 0, STONE))])
    design.submit("james", "back", [cells((3, 0, 3, "quartz_block"), (0, 9, 0, "air"))])
    assert design.hand_edits().cells == [(3, 0, 3, "minecraft:quartz_block")]
    design.submit(AI, "the same", [cells((5, 0, 5, "@FLOOR"), (5, 9, 5, "air"))])
    assert design.hand_edits(by="ai").count == 0
    design.submit("james", "dirt floor", [put("floor", params={"value": DIRT})])
    assert (at(design, 3, 0, 3), at(design, 4, 0, 3)) == ("quartz_block", "dirt")
    change = design.undo("james")
    assert change.blocks.total == 1599
    design.submit("james", "clear", [{"op": "clear_edits", "box": None}])
    assert not [name for name in files(design) if name.startswith("hand/")]


def test_clearing_edits_shows_the_part_again(design):
    design.submit("james", "paint", [fill([0, 0, 0, 20, 0, 0], STONE)])
    design.submit("james", "clear", [{"op": "clear_edits", "box": [5, 0, 0, 30, 0, 0]}])
    assert [at(design, x, 0, 0) for x in (4, 5, 20)] == ["stone", "quartz_block", "quartz_block"]


# operations


@pytest.mark.parametrize(
    ("where", "count"), [("all", 125), ("air", 100), ("solid", 25), ("walls", 80), ("shell", 98)]
)
def test_fill(design, where, count):
    change = design.submit("james", "fill", [fill([12, 2, 20, 16, -2, 16], STONE, where=where)])
    assert change.blocks.gained == {STONE: count}


def test_replace_matches_what_is_seen_and_keeps_properties(design):
    design.submit(
        "james",
        "stairs",
        [
            cells(
                (0, 1, 0, "@FLOOR:stairs[facing=west,half=top]"),
                (1, 1, 0, "oak_stairs[facing=south,shape=inner_left]"),
                (2, 1, 0, "oak_stairs[facing=north]"),
            )
        ],
    )
    swap = {"op": "replace", "from": ["quartz_stairs", "oak_stairs[facing=south]"], "to": "spruce_stairs"}
    design.submit("james", "spruce", [swap])
    assert at(design, 0, 1, 0) == "spruce_stairs[facing=west,half=top,shape=straight,waterlogged=false]"
    assert at(design, 1, 1, 0) == "spruce_stairs[facing=south,half=bottom,shape=inner_left,waterlogged=false]"
    assert at(design, 2, 1, 0).startswith("oak_stairs[facing=north")
    # an exact block of another kind becomes a fence that looks at its neighbours
    design.submit("james", "posts", [cells((8, 1, 8, STONE), (9, 1, 8, STONE))])
    design.submit("james", "fence", [{"op": "replace", "from": ["stone"], "to": "oak_fence"}])
    assert "east=true" in at(design, 8, 1, 8) and "east=false" in at(design, 9, 1, 8)


def test_replace_sees_blocks_that_an_earlier_operation_brought_in(design):
    ops = [
        fill([0, 1, 0, 3, 1, 3], "minecraft:bricks"),
        {"op": "replace", "from": ["quartz_block", "bricks"], "to": "sandstone"},
    ]
    design.submit("james", "two steps", ops)
    assert (at(design, 0, 1, 0), at(design, 9, 0, 9)) == ("sandstone", "sandstone")


def test_copy_turns_the_blocks_and_keeps_roles(design):
    design.submit("james", "stair", [cells((1, 1, 0, "@FLOOR:stairs[facing=east]"), (0, 2, 0, STONE))])
    copy = {"op": "copy", "box": [0, 1, 0, 1, 2, 0], "to": [20, 1, 20], "rotate": 90}
    design.submit("james", "copy", [copy])
    # the 2x2x1 box lies along z now, its lowest corner at 20 1 20
    assert at(design, 20, 1, 21).startswith("quartz_stairs[facing=south") and at(design, 20, 2, 20) == "stone"
    roles = {"FLOOR": {"block": "gold_block", "stairs": "oak_stairs"}}
    design.submit("james", "wood", [{"op": "palette_put", "name": "main", "roles": roles}])
    assert at(design, 20, 1, 21).startswith("oak_stairs[facing=south")


@pytest.mark.parametrize(
    ("op", "complaint"),
    [
        ({"op": "paint"}, "op 2: 'paint' is not an operation; use one of set, fill"),
        ({"op": "fill", "box": [0, 0, 0, 1, 1, 1]}, r"op 2 \(fill\): 'value' is missing"),
        (fill([0, 0, 0, 1, 1], STONE), "must be 6 whole numbers"),
        (fill([0, 0, 0, 999, 99, 999], STONE), "holds 100,000,000 blocks; the most at once is 8,000,000"),
        (cells((0, 0, 0, "minecraft:stonne")), "did you mean minecraft:stone"),
        (cells((0, 0, 0, "@ROOF")), "palette has no role ROOF"),
        ({"op": "part_put", "id": "../x", "generator": "box"}, "not a usable part name"),
        ({"op": "part_put", "id": "x", "generator": "boxx"}, "no generator 'boxx'; known are:.* box"),
        ({"op": "part_put", "id": "x", "import": "/etc/passwd"}, "import must look like"),
        ({"op": "part_put", "id": "x", "import": "imports/../../a.litematic"}, "not a usable import name"),
        ({"op": "replace", "from": ["air"], "to": STONE}, "use fill"),
        ({"op": "use_palette", "name": "wood"}, "this design has: main; the library has: hall"),
    ],
)
def test_a_bad_operation_undoes_the_whole_list(design, op, complaint):
    before, was = design.version, files(design)
    with pytest.raises(DesignError, match=complaint):
        design.submit("james", "both", [cells((0, 5, 0, STONE)), op])
    assert (design.version, at(design, 0, 5, 0), files(design)) == (before, "air", was)


def test_a_generator_that_fails_changes_nothing_and_says_where(design):
    ops = [
        {"op": "generator_put", "name": "bad", "code": "broken"},
        {"op": "part_put", "id": "x", "generator": "bad"},
    ]
    with pytest.raises(
        DesignError, match=r"part 'x': generator 'bad': name 'wdth' is not defined \(line 3\)"
    ):
        design.submit(AI, "try", ops)
    assert "x" not in design.design.parts


def test_a_design_with_a_broken_part_opens_and_can_only_be_repaired(design):
    (design.store.path / "generators/box.py").write_text("broken")
    session = reopened(design)
    assert "part 'floor'" in session.problems[0] and session.blocks.count() == 0
    with pytest.raises(DesignError, match="part 'floor'"):
        session.submit("james", "dot", [cells((0, 0, 0, STONE))])
    session.submit("james", "repair", [{"op": "generator_put", "name": "box", "code": "box"}])
    assert session.problems == () and session.blocks.count() == 1600


def test_a_missing_generator_run_is_asked_for_before_anything_changes(design, monkeypatch):
    """The server makes such runs outside the design's thread, and then asks again."""
    runs = []
    monkeypatch.setitem(GENERATORS, "box", lambda **p: runs.append(p) or box(**p))
    design.composer.runs_here = False
    ops = [cells((0, 5, 0, GLASS)), put("a", params={"height": 7}), put("b", params={"height": 8})]
    before = design.model, files(design)
    with pytest.raises(Missing) as missing:
        design.submit("james", "towers", ops)
    assert (design.model, files(design), runs) == (*before, [])
    for make in missing.value.needs.values():
        make()
    design.submit("james", "towers", ops)
    assert len(runs) == 2 and at(design, 0, 7, 0) == "quartz_block"


def test_a_failed_run_is_not_tried_again(design, monkeypatch):
    runs = []

    def failing(kind):
        def fail(**params):
            runs.append(params)
            raise GeneratorError(kind, "no")

        return fail

    monkeypatch.setitem(GENERATORS, "box", failing("timeout"))
    for _ in range(3):
        with pytest.raises(DesignError, match="part 'a': generator 'box': no"):
            design.submit(AI, "try", [put("a")])
    assert len(runs) == 1
    # unless the generator had no part in it
    monkeypatch.setitem(GENERATORS, "box", failing("sandbox"))
    monkeypatch.setattr(compose, "TRY_AGAIN_SECONDS", 0)
    for _ in range(3):
        with pytest.raises(DesignError):
            design.submit(AI, "try", [put("b", params={"width": 3})])
    assert len(runs) == 4


# undo


def test_undo_leaves_what_somebody_else_changed_later(design):
    design.submit(AI, "stone row", [fill([0, 0, 0, 9, 0, 0], STONE)])
    design.submit("james", "one of them", [cells((4, 0, 0, GLASS))])
    change = design.undo(AI)
    assert [at(design, x, 0, 0) for x in (3, 4, 5)] == ["quartz_block", "glass", "quartz_block"]
    assert change.kept.tolist() == [[4, 0, 0]]
    design.redo(AI)
    assert [at(design, x, 0, 0) for x in (3, 4, 5)] == ["stone", "glass", "stone"]
    design.undo("james")
    assert at(design, 4, 0, 0) == "stone"
    with pytest.raises(DesignError, match="nothing to undo for Other"):
        design.undo("ai:other")


def test_james_takes_back_the_latest_he_made_or_accepted(design):
    """Accept, then Ctrl+Z: that used to take back older work of his own, without a word."""
    design.submit("james", "his dot", [cells((0, 9, 0, GLASS))])
    accept(design, design.submit(AI, "paint", [fill([0, 0, 0, 39, 0, 39], STONE)]))
    design.submit(OTHER, "a small one", [cells((0, 8, 0, GLASS))])
    change = design.undo("james")
    assert (change.actor, change.whose, change.label) == ("james", AI, "Undo: paint")
    assert (at(design, 5, 0, 5), at(design, 0, 8, 0)) == ("quartz_block", "glass")
    assert design.undo("james").title == "his dot"
    assert (design.redo("james").title, design.redo("james").title) == ("his dot", "paint")
    assert design.undo("james").title == "paint"
    design.submit("james", "something new", [cells((9, 9, 9, GLASS))])
    with pytest.raises(DesignError, match="nothing to redo for James"):
        design.redo("james")


def test_james_takes_back_any_change_by_its_number(design):
    assert design.steps.undoable is None
    first = design.submit(AI, "one", [cells((0, 8, 0, GLASS))])
    second = design.submit(OTHER, "two", [cells((1, 8, 0, GLASS))])
    design.submit("james", "his", [cells((2, 8, 0, GLASS))])
    assert design.steps.undoable.version == second.version
    design.undo("james", first.version)
    assert [at(design, x, 8, 0) for x in range(3)] == ["air", "glass", "glass"]
    with pytest.raises(DesignError, match="can't be taken back any more"):
        design.undo("james", first.version)
    with pytest.raises(DesignError, match="can't be taken back any more"):
        design.undo(AI, second.version)
    design.redo("james")
    assert at(design, 0, 8, 0) == "glass" and design.steps.undoable.version == second.version
    design.undo("james", second.version)
    assert design.steps.undoable is None


def test_undo_of_parts_palettes_and_order(design):
    everything = files(design)
    ops = [
        {"op": "palette_put", "name": "wood", "roles": {"FLOOR": {"block": "oak_planks"}}},
        {"op": "generator_put", "name": "box2", "code": "box"},
        put("low", generator="box2", palette="wood", at=[0, -1, 0]),
        put("floor", params={"width": 10}),
        {"op": "part_order", "ids": ["low", "floor"]},
    ]
    accept(design, design.submit(AI, "wooden underlay", ops))
    after = files(design)
    design.undo("james")
    assert files(design) == everything
    landed = design.redo("james")
    assert files(design) == after

    # James builds on it: his part stays, and so does the generator it needs
    design.submit("james", "mine", [put("high", generator="box2", at=[0, 9, 0])])
    change = design.undo("james", landed.version)
    assert design.design.settings.order == ("floor", "high")
    assert change.kept_entries == ("generators box2",)
    assert (at(design, 0, 9, 0), at(design, 0, -1, 0)) == ("quartz_block", "air")


def test_a_removed_part_comes_back_at_its_place(design):
    design.submit("james", "two more", [put("b", at=[0, 1, 0]), put("c", at=[0, 2, 0])])
    design.submit(AI, "remove b", [{"op": "part_remove", "id": "b"}])
    design.submit("james", "another", [put("d", at=[0, 3, 0])])
    design.undo(AI)
    assert design.design.settings.order == ("floor", "b", "c", "d")


# proposals and limits


def test_a_big_ai_change_waits_for_james(design):
    before = design.version, files(design)
    proposal = design.submit(AI, "paint", [fill([0, 0, 0, 39, 0, 39], STONE)])
    assert proposal.blocks.gained == {STONE: 1600} and (proposal.size, proposal.revision) == (1600, 1)
    for somebody in (AI, OTHER):
        with pytest.raises(DesignError, match="only James can accept"):
            design.accept(proposal.id, 1, somebody)
    assert (design.version, files(design)) == before
    accept(design, proposal)
    assert at(design, 39, 0, 39) == "stone" and design.proposal is None


def test_an_ai_asks_to_take_back_what_james_accepted(strict):
    """And what it adds meanwhile goes back as well, in one step."""
    before = files(strict)
    accept(strict, strict.submit(AI, "dot", [cells((0, 1, 0, STONE))]))
    after = files(strict)
    strict.tell(AI)
    asked = strict.undo(AI)
    assert isinstance(asked, Proposal) and (asked.label, asked.blocks.removed) == ("Undo: dot", 1)
    grown = strict.submit(AI, "another", [cells((5, 1, 0, GLASS))])
    with pytest.raises(DesignError, match="undo is for what is in the design"):
        strict.undo(AI)
    change = accept(strict, grown)
    assert change.labels == ("Undo: dot", "another") and at(strict, 0, 1, 0) == "air"
    strict.undo("james")
    assert files(strict) == after
    strict.undo("james")
    assert files(strict) == before


def test_accepting_lands_what_was_shown_or_nothing(strict):
    """The review's worst find: 1,000 stone were shown, 27,000 TNT landed."""
    heard = []
    strict.listen(lambda kind, payload: heard.append((kind, payload)))
    shown = strict.submit(AI, "a row", [fill([0, 1, 0, 9, 1, 0], STONE)])
    grown = strict.submit(AI, "a wall", [fill([0, 1, 0, 9, 9, 0], "minecraft:tnt")])
    assert (grown.id, grown.revision, grown.label) == (shown.id, 2, "a row, and 1 more")
    with pytest.raises(ProposalChanged, match="look again"):
        accept(strict, shown)
    assert at(strict, 0, 1, 0) == "air" and strict.proposal is grown

    # James changes the floor under it: the picture is another one, and the page hears of it before he can accept
    strict.submit("james", "taller", [put("floor", params={"height": 3})])
    with pytest.raises(ProposalChanged):
        accept(strict, grown)
    kind, latest = heard[-1]
    assert kind == "proposal" and latest.revision == 3 and latest.blocks.changed == 20
    change = accept(strict, latest)
    assert strict.blocks == latest.after.blocks and change.blocks.added == 70
    assert [d.outcome for d in strict.decisions] == ["accepted"]


def test_an_edit_elsewhere_leaves_the_revision_alone(strict):
    proposal = strict.submit(AI, "a row", [fill([0, 1, 0, 9, 1, 0], STONE)])
    strict.submit("james", "far", [cells((30, 5, 30, GLASS))])
    assert strict.refresh() is False and strict.proposal.revision == 1
    strict.submit("james", "same section", [cells((3, 5, 3, GLASS))])
    heard = []
    strict.listen(lambda kind, payload: heard.append(kind))
    # same picture, but the page draws whole sections and needs his new block in this one
    assert strict.refresh() is False and heard == ["proposal"]
    accept(strict, proposal)
    assert [at(strict, *p) for p in ((30, 5, 30), (3, 5, 3), (0, 1, 0))] == ["glass", "glass", "stone"]


def test_a_neighbour_of_the_proposal_is_part_of_the_picture(strict):
    proposal = strict.submit(AI, "a post", [cells((5, 1, 5, "~oak_fence"))])
    strict.submit("james", "beside it", [cells((6, 1, 5, STONE))])
    assert strict.refresh() and strict.proposal.revision == 2
    with pytest.raises(ProposalChanged):
        accept(strict, proposal)
    accept(strict, strict.proposal)
    assert "east=true" in at(strict, 5, 1, 5)


def test_accepting_keeps_what_james_changed_meanwhile(strict):
    strict.submit("james", "before", [cells((1, 0, 0, GLASS), (2, 0, 0, GLASS))])
    ops = [put("floor", params={"width": 41}), fill([0, 0, 0, 9, 0, 0], STONE)]
    proposal = strict.submit(AI, "wider, in stone", ops)
    assert proposal.hand == 2
    strict.submit("james", "meanwhile", [cells((2, 0, 0, "quartz_block"), (3, 0, 0, DIRT), (30, 0, 0, DIRT))])
    strict.refresh()
    change = accept(strict, strict.proposal)
    row = [at(strict, x, 0, 0) for x in (0, 1, 2, 3, 30, 40)]
    assert row == ["stone", "stone", "quartz_block", "dirt", "dirt", "quartz_block"]
    assert sorted(change.kept.tolist()) == [[2, 0, 0], [3, 0, 0]]
    assert (change.actor, change.by, change.hand) == (AI, "james", 1)
    assert strict.history(1)[0].author == "AI (Claude Code)"


def test_an_edit_taken_back_leaves_no_hole_in_a_proposal(strict):
    proposal = strict.submit(AI, "a row", [fill([0, 1, 0, 9, 1, 0], STONE)])
    strict.submit("james", "try", [cells((4, 1, 0, GLASS))])
    strict.undo("james")
    change = accept(strict, proposal)
    assert at(strict, 4, 1, 0) == "stone" and len(change.kept) == 0


def test_a_proposal_that_can_not_be_built_any_more_waits_and_says_so(strict):
    proposal = strict.submit(
        AI, "longer", [{"op": "part_order", "ids": ["floor"]}, put("floor", params={"width": 60})]
    )
    strict.submit("james", "another part", [put("tower", at=[0, 1, 0])])
    assert strict.refresh() and "ids must list every part" in strict.proposal.problem
    assert strict.proposal.blocks.total == 0 and strict.proposal.after is strict.model
    with pytest.raises(DesignError, match="can't be built any more: op 1"):
        accept(strict, strict.proposal)
    # it can be built again once the reason is gone
    strict.undo("james")
    assert strict.refresh() and strict.proposal.problem is None
    assert strict.proposal.revision == proposal.revision + 2
    accept(strict, strict.proposal)
    assert at(strict, 59, 0, 0) == "quartz_block"


def test_one_proposal_at_a_time(strict):
    events = []
    strict.listen(lambda kind, payload: events.append(kind))
    strict.submit(AI, "one", [cells((0, 1, 0, STONE))])
    with pytest.raises(
        DesignError, match=r"a suggestion by Claude Code waits already \(one\).*another design"
    ):
        strict.submit(OTHER, "two", [cells((0, 3, 0, STONE))])
    with pytest.raises(DesignError, match="change nothing in the suggestion"):
        strict.submit(AI, "again", [cells((0, 1, 0, STONE))])
    with pytest.raises(DesignError, match="only James or Claude Code"):
        strict.reject(strict.proposal.id, OTHER)
    strict.reject(strict.proposal.id, AI)
    assert events == ["proposal", "closed"] and strict.untold(AI) == []
    with pytest.raises(DesignError, match="does not wait any more"):
        strict.accept(strict.decisions[0].id, 1, "james")
    assert at(strict, 0, 1, 0) == "air"


def test_an_ai_hears_what_james_decided_before_it_writes_on(design):
    """It used to land the next small change as if nothing had been said."""
    asked = design.submit(AI, "paint", [fill([0, 0, 0, 39, 0, 39], STONE)])
    design.reject(asked.id, "james", "too\x00tall\ud83d")
    dot = [cells((0, 1, 0, STONE))]
    assert isinstance(design.submit(OTHER, "not its business", [cells((9, 9, 9, STONE))]), Change)
    for session in (design, reopened(design)):  # also when the studio stopped in between
        with pytest.raises(Unheard) as refused:
            session.submit(AI, "dot", dot)
        assert "'paint': REJECTED by James; nothing changed. The note: \"too tall\"" in str(refused.value)
        assert at(session, 0, 1, 0) == "air"
    assert isinstance(session.submit(AI, "dot", dot), Change) and reopened(session).untold(AI) == []


def test_what_waits_survives_a_restart(strict, tmp_path):
    ops = [put("tower", at=[0, 1, 0]), cells((9, 1, 9, STONE))]
    strict.submit(AI, "a tower", ops[:1])
    old = strict.submit(AI, "and a stone", ops[1:])
    strict.submit("james", "under it", [cells((9, 1, 9, GLASS))])
    strict.refresh()
    assert strict.proposal.hand == 0 and strict.proposal.kept.cells.tolist() == [[9, 1, 9]]
    again = reopened(strict)
    new = again.proposal
    assert (new.labels, new.actor, new.problem) == (old.labels, AI, None) and new.id != old.id
    # what he did meanwhile is no longer told apart from older edits: it is counted, and up to him
    assert new.hand == 1 and at(again, 9, 1, 9) == "glass"
    assert accept(again, new).hand == 1 and at(again, 0, 1, 0) == "quartz_block"
    assert reopened(again).proposal is None


def test_a_proposal_that_can_not_be_kept_is_reported_lost(strict):
    accept(strict, strict.submit(AI, "dot", [cells((0, 1, 0, STONE))]))
    strict.tell(AI)
    strict.undo(AI)
    again = reopened(strict)
    assert again.proposal is None
    (lost,) = again.tell(AI)
    assert (lost.outcome, lost.label) == ("lost", "Undo: dot") and "send it again" in lost.text
    (strict.store.path / ".studio/waiting.json").write_text("{")
    assert reopened(strict).proposal is None


def test_a_suggestion_counts_only_the_edits_it_loosens_itself(strict):
    strict.submit("james", "his", [cells((3, 0, 3, STONE), (30, 0, 3, STONE))])
    strict.submit("james", "smaller", [put("floor", params={"width": 20})])
    assert strict.stale()[0].count == 1
    assert strict.submit(AI, "elsewhere", [put("roof", at=[0, 9, 0])]).stale == 0
    assert strict.submit(AI, "under his", [put("floor", params={"value": DIRT})]).stale == 1


# James's hand edits


def test_an_ai_never_touches_a_hand_edit_of_james_by_itself(design):
    design.submit("james", "his", [cells((3, 0, 3, STONE), (4, 0, 3, STONE), (0, 5, 0, "~oak_fence"))])
    for ops, count, first in (
        ([fill([4, 0, 3, 9, 0, 3], GLASS)], 1, [4, 0, 3]),
        ([{"op": "clear_edits", "box": None}], 3, [3, 0, 3]),
        ([cells((3, 0, 3, "quartz_block"))], 1, [3, 0, 3]),
        ([{"op": "replace", "from": ["oak_fence"], "to": "birch_fence"}], 1, [0, 5, 0]),
        ([{"op": "copy", "box": [9, 0, 9, 9, 0, 9], "to": [3, 0, 3]}], 1, [3, 0, 3]),
    ):
        asked = design.submit(AI, "over it", ops)
        assert isinstance(asked, Proposal) and asked.size < 512
        assert (asked.hand, asked.hand_cells[0].tolist()) == (count, first)
        design.reject(asked.id, AI)
    proposal = design.submit(AI, "over it", [fill([4, 0, 3, 9, 0, 3], GLASS)])
    assert accept(design, proposal).hand == 1
    # what an AI made, an AI may change
    assert design.submit(OTHER, "again", [fill([4, 0, 3, 9, 0, 3], DIRT)]).hand == 0


def test_the_same_block_again_does_not_take_an_edit_from_james(design):
    design.submit("james", "his", [cells((3, 0, 3, STONE))])
    change = design.submit(
        AI, "a row", [fill([0, 0, 3, 9, 0, 3], GLASS, where="air"), fill([2, 0, 3, 5, 0, 3], STONE)]
    )
    assert change.hand == 0 and design.hand_edits() == (1, (3, 0, 3, 3, 0, 3), [(3, 0, 3, STONE)])
    # the part now gives stone by itself: his edit is still there, and still his
    stone = [put("floor", params={"value": STONE, "width": 20, "depth": 20})]
    design.submit("james", "limit", [{"op": "settings", "ai_limit": 5000}])
    assert design.submit(AI, "stone floor", stone).hand == 0
    assert design.submit(AI, "stone", [fill([0, 0, 0, 9, 0, 9], STONE)]).hand == 0
    assert design.hand_edits().count == 1 and design.hand_edits(by="ai").count == 0


def test_hand_edits_know_whose_they_are(design):
    design.submit("james", "his", [cells((0, 1, 0, STONE), (1, 1, 0, STONE))])
    design.submit(AI, "its", [cells((2, 1, 0, STONE), (3, 1, 0, STONE))])
    assert files(design)["hand/0_0_0.txt"].decode() == (
        "0..1 1 0 minecraft:stone | -\n2..3 1 0 minecraft:stone | - | ai\n"
    )
    design.submit("james", "mine now", [cells((3, 1, 0, STONE))])
    change = design.undo(AI)  # takes back only what is still its own
    assert change.kept.tolist() == [[3, 1, 0]] and at(design, 3, 1, 0) == "stone"
    design.redo(AI)
    for session in (design, reopened(design)):
        his, its = session.hand_edits(limit=2), session.hand_edits(by="ai")
        assert (his.count, his.box, len(his.cells)) == (3, (0, 1, 0, 3, 1, 0), 2)
        assert its == (1, (2, 1, 0, 2, 1, 0), [(2, 1, 0, STONE)])
    design.submit("james", "below", [put("floor", at=[0, 1, 0])])
    assert [(c.x, c.by) for c in design.stale()[1]] == [(0, "james"), (1, "james"), (2, "ai"), (3, "james")]


# palettes


def test_a_role_is_looked_up_in_the_part_then_the_design_then_main(design):
    roles = {"FLOOR": {"block": "oak_planks"}, "WALL": {"block": "bricks"}}
    ops = [
        {
            "op": "palette_put",
            "name": "main",
            "roles": {"WALL": {"block": "stone"}, "ROOF": {"block": "slate"}},
        },
        {"op": "palette_put", "name": "wood", "roles": roles},
        {"op": "palette_put", "name": "gold", "roles": {"FLOOR": {"block": "gold_block"}}},
        {"op": "use_palette", "name": "wood"},
        cells((0, 9, 0, "@FLOOR"), (1, 9, 0, "@WALL"), (2, 9, 0, "@ROOF")),
        put("gold", palette="gold", at=[0, 5, 0], params={"value": "@FLOOR"}),
        put("wall", palette="gold", at=[0, 6, 0], params={"value": "@WALL"}),
    ]
    ops[0]["roles"]["ROOF"]["block"] = "deepslate"
    design.submit("james", "palettes", ops)
    assert [at(design, x, 9, 0) for x in range(3)] == ["oak_planks", "bricks", "deepslate[axis=y]"]
    assert (at(design, 0, 5, 0), at(design, 0, 6, 0)) == ("gold_block", "bricks")


def test_a_library_palette_moves_into_the_design_when_it_is_used(design):
    design.submit("james", "ship", [put("deck", palette="liner", at=[0, 3, 0], params={"value": "@HULL"})])
    kept = files(design)["palettes/liner.json"]
    assert at(reopened(design), 0, 3, 0) == at(design, 0, 3, 0) != "air"
    design.submit(
        "james", "mine", [{"op": "palette_put", "name": "hall", "roles": {"WALL": {"block": STONE}}}]
    )
    assert len(design.design.palettes["hall"]) > 5
    design.undo("james")
    design.undo("james")
    assert set(design.design.palettes) == {"main"} and b"HULL" in kept


def test_palette_put_changes_what_it_names_and_nothing_else(design):
    def change(roles):
        design.submit("james", "p", [{"op": "palette_put", "name": "main", "roles": roles}])
        return design.design.palettes["main"]

    assert change({"FLOOR": {"slab": "quartz_slab", "stairs": None}}) == {
        "FLOOR": {"block": "minecraft:quartz_block", "slab": "quartz_slab"}
    }
    assert "WALL" in change({"WALL": {"block": "bricks"}})
    assert change({"WALL": {"block": None}}).keys() == {"FLOOR"}


def test_the_ai_stays_inside_the_area_james_opened(design):
    design.submit("james", "area", [{"op": "settings", "area": [0, 1, 0, 9, 9, 9]}])
    design.submit(AI, "inside", [cells((9, 1, 9, "~oak_fence"))])
    for op in (cells((10, 1, 9, STONE)), put("floor", at=[1, 0, 0]), {"op": "part_remove", "id": "floor"}):
        with pytest.raises(DesignError, match="outside the area"):
            design.submit(AI, "outside", [op])
    with pytest.raises(DesignError, match="only James can change a design's settings"):
        design.submit(AI, "more room", [{"op": "settings", "area": None, "ai_limit": 10**6}])
    design.submit("james", "outside", [cells((10, 1, 9, "~oak_fence"))])
    assert "east=true" in at(design, 9, 1, 9)


# versions and history


def test_changes_since(design):
    start = design.version
    design.submit("james", "a", [cells((0, 1, 0, STONE))])
    design.submit(AI, "b", [cells((0, 2, 0, STONE))])
    since = design.changes_since(start, not_by=AI)
    assert since.complete and [c.label for c in since.changes] == ["a"]
    assert since.changes[0].blocks.sample == [(0, 1, 0, "minecraft:air", STONE)]
    assert design.changes_since(design.version).changes == []
    for i in range(500):
        design.submit("james", "c", [cells((0, 3, 0, STONE if i % 2 else DIRT))])
    assert not design.changes_since(start).complete
    # a version from an earlier run of the server is not mistaken for one of this run
    again = reopened(design)
    assert again.version > design.version and not again.changes_since(design.version).complete


def test_a_change_that_does_nothing_is_no_change(design):
    before = design.version
    change = design.submit("james", "nothing", [cells((0, 9, 0, "air"))])
    assert (change.version, change.blocks.total) == (before, 0)


def test_restore_brings_back_everything_and_can_be_undone(design):
    old, was = design.history(1)[0], files(design)
    assert old.message.startswith("floor")
    design.submit("james", "changes", [put("tower", at=[0, 1, 0]), cells((0, 0, 0, STONE))])
    design.submit("james", "less", [put("floor", params={"width": 5})])
    latest = files(design)
    change = design.restore(old.id)
    assert re.fullmatch(r"Restore the version of \d+ [A-Z][a-z]{2}, \d\d:\d\d: floor", change.label)
    assert files(design) == was and design.blocks.count() == 1600
    design.undo("james")
    assert files(design) == latest
    with pytest.raises(DesignError, match="no version abcdef1"):
        design.restore("abcdef1")
    with pytest.raises(DesignError, match="not a version id"):
        design.restore("--output=/tmp/x")


def test_restoring_keeps_the_limits_james_set_since(design):
    old = design.history(1)[0]
    design.submit(
        "james", "limits", [{"op": "settings", "ai_limit": 5, "area": [0, 0, 0, 9, 9, 9], "name": "New"}]
    )
    design.restore(old.id)
    settings = design.design.settings
    assert (settings.name, settings.ai_limit, settings.area) == ("Void base", 5, (0, 0, 0, 9, 9, 9))


def test_an_undo_that_can_not_be_done_does_not_block_the_ones_before(design, monkeypatch):
    design.submit("james", "dot", [cells((0, 1, 0, STONE))])
    design.submit("james", "wider", [put("floor", params={"width": 41})])
    for entry in design.store.cache.glob("*.npz"):
        entry.unlink()
    monkeypatch.setitem(GENERATORS, "box", GENERATORS["broken"])
    with pytest.raises(
        DesignError, match="'wider' can't be undone any more, so that step is gone: part 'floor'"
    ):
        design.undo("james")
    design.undo("james")
    assert at(design, 0, 1, 0) == "air" and at(design, 40, 0, 0) == "quartz_block"


@pytest.mark.parametrize("label", ["zero\0 \x1b[31m", "half \ud83d", "\n", "\u202eback"])
def test_no_label_can_stop_the_history(design, label):
    design.submit(AI, label, [cells((0, 1, 0, STONE))])
    design.submit("james", label, [cells((0, 2, 0, STONE))])
    assert design.save_point(label) and design.save_point() is None
    assert all(c.message.isprintable() or "\n" in c.message for c in design.history())


def test_a_change_whose_commit_fails_is_still_a_change(design, monkeypatch):
    commit = Git.commit

    def failing(self, message, author):
        if author != "James":
            raise DesignError("git commit failed: the disk is full")
        return commit(self, message, author)

    monkeypatch.setattr(Git, "commit", failing)
    change = design.submit(AI, "dot", [cells((0, 1, 0, STONE))])
    assert change.version == design.version and at(reopened(design), 0, 1, 0) == "stone"
    monkeypatch.undo()
    design.save_point()
    assert "dot" in design.history(1)[0].message


def test_long_messages_stay_short(design):
    for i in range(60):
        design.submit("james", f"{i} " + "x" * 300, [cells((0, 1, 0, STONE if i % 2 else DIRT))])
    design.save_point()
    whole = subprocess.run(
        ["git", "-C", design.store.path, "log", "-1", "--format=%B"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert len(whole.stdout) < 20_000 and "- and 20 more" in whole.stdout
    assert len(design.history(1)[0].message) == 2000


def test_the_history_lists_what_a_grown_suggestion_holds(strict):
    strict.submit(AI, "a wall", [cells((0, 1, 0, STONE))])
    accept(strict, strict.submit(AI, "a door", [cells((0, 2, 0, STONE))]))
    title, _, *body = strict.history(1)[0].message.split("\n")
    assert title == "a wall, and 1 more"
    assert body == ["- a wall, and 1 more (accepted by James): +2 -0 ~0 blocks", "  - a wall", "  - a door"]


def test_the_history_says_who_did_what(design):
    design.submit("james", "his dot", [cells((0, 1, 0, STONE))])
    design.submit(AI, "-m\nits dot", [cells((0, 2, 0, STONE))])
    its, his = design.history(2)
    assert (his.author, his.message) == ("James", "his dot\n\n- his dot: +1 -0 ~0 blocks")
    assert (its.author, its.message.splitlines()[0]) == ("AI (Claude Code)", "-m its dot")
    assert design.save_point() is None
