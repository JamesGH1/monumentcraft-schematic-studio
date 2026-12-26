import contextlib
import itertools
import os
import resource
import subprocess
import threading
import time
from concurrent.futures import wait

import numpy as np
import pytest
from engine import DIRT, STONE, at, cells, files, new_design, put, reopened, run

from studio import store as store_module
from studio.design import DesignError
from studio.grid import CELLS, Table
from studio.session import Session
from studio.store import OutsideChange, Store, create
from studio.textfiles import hand_text, parse_hand


def git(path, *args):
    return subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, check=False)


@pytest.fixture
def design(tmp_path):
    session = new_design(tmp_path)
    session.submit("james", "floor", [put("floor", params={"width": 40, "depth": 40})])
    session.save_point()
    return session


def test_three_blocks_are_three_lines_of_diff(design):
    row = [(x, 0, z, STONE) for z in range(3) for x in range(10)]
    design.submit("james", "rows", [cells(*row)])
    design.save_point()
    design.submit("james", "dots", [cells((12, 0, 0, STONE), (13, 0, 2, STONE), (14, 0, 3, STONE))])
    design.store.flush()
    diff = git(design.store.path, "diff", "--unified=0", "--no-prefix").stdout.splitlines()
    assert [line for line in diff if line[0] in "+-" and line[:3] not in ("+++", "---")] == [
        "+12 0 0 minecraft:stone | @FLOOR",
        "+13 0 2 minecraft:stone | @FLOOR",
        "+14 0 3 minecraft:stone | @FLOOR",
    ]
    assert files(design)["hand/0_0_0.txt"].startswith(b"0..9 0 0 minecraft:stone | @FLOOR\n")


def test_hand_text_round_trip_has_one_spelling():
    rng = np.random.default_rng(3)
    source = Table("-", ["minecraft:air", "minecraft:stone", "@FLOOR"])
    values, expect = rng.integers(0, 4, (2, CELLS)).astype(np.uint16)
    expect[values == 0] = 0
    edits = values, expect, (values != 0) & (rng.random(CELLS) < 0.5)
    key = (-2, 0, 5)
    text = hand_text(key, edits, source)
    back = parse_hand(key, text, "hand/-2_0_5.txt", source.id)
    assert all(np.array_equal(a, b) for a, b in zip(back, edits, strict=True))
    assert hand_text(key, back, source) == text


@pytest.mark.parametrize(
    ("path", "text", "complaint"),
    [
        (
            "hand/0_0_0.txt",
            "1 0 0 minecraft:stone | -\n2 0 0 minecraft:stoone | -\n",
            "0_0_0.txt, line 2: .*stone",
        ),
        ("hand/0_0_0.txt", "<<<<<<< HEAD\n", "line 1: expected"),
        ("hand/0_0_0.txt", "16 0 0 minecraft:stone | -\n", "line 1: .*another file"),
        ("hand/0_0_0.txt", "1..4 0 0 minecraft:stone | -\n3 0 0 minecraft:dirt | -\n", "line 2: .*already"),
        ("hand/0_0_0.txt", "1 0 0 minecraft:stone | - | gpt\n", "line 1: expected"),
        ("hand/0_0_0.txt", "", "0_0_0.txt: this file is empty"),
        ("hand/-0_0_0.txt", "", "hand files are named"),
        ("design.json", "", "design.json, line 1"),
        ("parts/floor.json", '{"generator": "box",\n "at": [0, 0]}', "parts/floor.json: at must be 3"),
        ("parts/floor.json", '{"generator": "box",\n oops}', "parts/floor.json, line 2"),
        ("design.json", '{"format": 1}', "design.json: 'minecraft' is missing"),
        ("generators/Bad Name.py", "", "not a usable file name"),
    ],
)
def test_a_damaged_file_is_named(design, path, text, complaint):
    target = design.store.path / path
    target.parent.mkdir(exist_ok=True)
    target.write_text(text)
    with pytest.raises(DesignError, match=complaint):
        reopened(design)


def test_links_are_not_followed(design, tmp_path):
    secret = tmp_path / "secret.py"
    secret.write_text("secret")
    (design.store.path / "generators/leak.py").symlink_to(secret)
    with pytest.raises(DesignError, match=r"generators/leak\.py is not a plain file"):
        reopened(design)


def test_a_journal_can_not_reach_out_of_the_folder(design, tmp_path):
    (design.store.path / ".studio/journal").write_text('{"parts/../../caught.json": "x"}\n')
    with pytest.raises(DesignError, match="not a file of a design"):
        reopened(design)
    assert not (tmp_path / "caught.json").exists()


def test_a_change_from_outside_is_refused_not_overwritten(design):
    design.store.flush()
    part = design.store.path / "parts/floor.json"
    edited = part.read_text().replace('"width": 40', '"width": 20')
    part.write_text(edited)
    before = design.version
    with pytest.raises(OutsideChange, match=r"parts/floor.json was changed outside"):
        design.submit("james", "dot", [cells((0, 5, 0, STONE))])
    assert (design.version, at(design, 0, 5, 0), part.read_text()) == (before, "air", edited)
    assert at(Session.open(design.store.path, run), 30, 0, 0) == "air"


@pytest.mark.parametrize("how", ["written over", "written into", "removed", "a new one"])
def test_a_hand_file_changed_from_outside_is_never_lost(design, how):
    """With thousands of hand files an edit can't look at each; what it can miss, the next commit finds."""
    design.submit("james", "dots", [cells((0, 5, 0, STONE), (100, 5, 0, STONE))])
    design.save_point()
    far, line = design.store.path / "hand/6_0_0.txt", "101 5 0 minecraft:dirt | -\n"
    if how == "written into":
        with far.open("a") as file:
            file.write(line)
    elif how == "written over":
        far.with_suffix(".new").write_text(line)
        far.with_suffix(".new").rename(far)
    elif how == "removed":
        far.unlink()
    else:
        (far.parent / "7_0_0.txt").write_text("112 5 0 minecraft:dirt | -\n")
    with pytest.raises(OutsideChange, match=r"hand/[67]_0_0\.txt was changed outside"):
        design.submit("james", "near", [cells((1, 5, 0, STONE))])
        design.save_point()
    again = Session.open(design.store.path, run)
    assert "dirt" in (at(again, 101, 5, 0), at(again, 112, 5, 0)) or at(again, 100, 5, 0) == "air"


class PowerCut(Exception):
    pass


def lose_power(session, monkeypatch, at_sync, change):
    """Do `change`, and stop everything at the n-th time the disk is asked to hold something. Then do to the
    files the worst a power cut can: what the disk was never asked to hold is empty. False when it got through."""
    folder, held, asked = session.store.path, {}, []

    def sync(handle):
        asked.append(handle)
        if len(asked) > at_sync:
            raise PowerCut
        stat = os.fstat(handle)
        held[stat.st_ino] = stat.st_size

    before = {path: path.stat().st_mtime_ns for path in folder.rglob("*")}
    monkeypatch.setattr(store_module, "_sync", sync)
    change()
    wait([session.store._last])
    monkeypatch.undo()
    for path in folder.rglob("*"):
        if ".git" not in path.parts and path.is_file() and before.get(path) != path.stat().st_mtime_ns:
            os.truncate(path, min(held.get(path.stat().st_ino, 0), path.stat().st_size))
    return len(asked) > at_sync


def test_a_power_cut_at_any_moment_leaves_a_whole_design(tmp_path, monkeypatch):
    """Two changes, the first one of five files; whichever moment the power goes, both, one or none are there."""
    seen = set()
    for moment in itertools.count():
        session = new_design(tmp_path, f"d{moment}")
        session.submit("james", "floor", [put("floor", params={"width": 40})])
        session.store.flush()
        tower = [put("tower", params={"height": 9}, at=[0, 1, 0]), cells((0, 9, 0, STONE), (30, 0, 0, STONE))]

        def both(session=session, tower=tower):
            session.submit("james", "tower", tower)
            with contextlib.suppress(OutsideChange):  # it may have noticed already that the disk is gone
                session.submit("james", "dot", [cells((0, 9, 0, DIRT))])

        cut = lose_power(session, monkeypatch, moment, both)
        again = Session.open(session.store.path, run)
        found = tuple(at(again, *spot) for spot in ((1, 9, 1), (0, 9, 0), (30, 0, 0)))
        assert found in {
            ("air", "air", "quartz_block"),
            ("quartz_block", "stone", "stone"),
            ("quartz_block", "dirt", "stone"),
        }
        seen.add(found)
        assert at(reopened(again), 0, 9, 0) == found[1]
        if not cut:
            break
    assert moment >= 8 and len(seen) >= 2 and found[1] == "dirt"


def test_a_change_that_does_not_fit_on_the_disk_is_not_made(design):
    design.submit("james", "dot", [cells((0, 20, 0, STONE))])
    design.store.flush()
    before, limits = design.version, resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (500, limits[1]))
    try:
        with pytest.raises(DesignError, match="could not be saved, so it was not made: File too large"):
            design.submit("james", "many", [cells(*((x, 21, x % 7, STONE) for x in range(100)))])
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, limits)
    assert design.version == before and at(design, 0, 21, 0) == "air"
    # half of it may not stay behind and hide what comes after
    design.store._disk.submit = lambda *_: None
    design.submit("james", "dot", [cells((0, 22, 0, STONE))])
    again = Session.open(design.store.path, run)
    assert (at(again, 0, 21, 0), at(again, 0, 22, 0)) == ("air", "stone")


def test_what_could_not_reach_its_file_is_completed_on_opening(design, monkeypatch):
    def full(self, path, data):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Store, "_put", full)
    design.submit("james", "dot", [cells((0, 20, 0, STONE))])
    with pytest.raises(OutsideChange, match=r"is safe, but could not be put in its files: .*No space"):
        design.store.flush()
    # this session has lost track of its files, so it writes no more
    with pytest.raises(OutsideChange):
        design.submit("james", "dot", [cells((0, 21, 0, STONE))])
    monkeypatch.undo()
    again = Session.open(design.store.path, run)
    assert (at(again, 0, 20, 0), at(again, 0, 21, 0)) == ("stone", "air")


def test_a_disk_that_fills_up_between_two_changes_loses_neither(design, monkeypatch):
    """The first change fails to reach its files just after the second one looked whether all is well. The second
    then went through alone and emptied the journal, with the first one still in it."""
    design.store.flush()
    put_all, note = Store._put_all, Store._note
    looked, failed = threading.Event(), threading.Event()

    def full(self, files):
        looked.wait(5)
        monkeypatch.setattr(Store, "_put_all", put_all)  # and then there is room again
        failed.set()
        raise OSError(28, "No space left on device")

    def late(self, line):
        looked.set()
        failed.wait(5)
        time.sleep(0.1)
        note(self, line)

    monkeypatch.setattr(Store, "_put_all", full)
    design.submit("james", "one", [cells((0, 20, 0, STONE))])
    monkeypatch.setattr(Store, "_note", late)
    design.submit("james", "two", [cells((40, 21, 0, STONE))])
    monkeypatch.setattr(Store, "_note", note)
    with pytest.raises(OutsideChange, match="No space"):
        design.save_point()
    again = Session.open(design.store.path, run)
    assert (at(again, 0, 20, 0), at(again, 40, 21, 0)) == ("stone", "stone")


def test_a_disk_that_is_still_full_says_so_on_opening(design, monkeypatch):
    def full(self, path, data):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(Store, "_put", full)
        design.submit("james", "dot", [cells((0, 20, 0, STONE))])
        with pytest.raises(OutsideChange):
            design.store.flush()
        with pytest.raises(DesignError, match=r"the last changes are safe, but can't be put .*No space"):
            Session.open(design.store.path, run)
    assert at(Session.open(design.store.path, run), 0, 20, 0) == "stone"


def test_locks_of_a_killed_git_are_cleared_on_opening(design, monkeypatch):
    monkeypatch.setattr("studio.history.ORPHAN_SECONDS", 0)
    for lock in ("index.lock", "HEAD.lock", "refs/heads/main.lock", "objects/maintenance.lock"):
        (design.store.path / ".git" / lock).touch()
    with pytest.raises(DesignError, match="git add failed"):
        design.submit("ai:x", "dot", [cells((0, 1, 0, STONE))])
        design.submit("ai:x", "dot", [cells((0, 2, 0, STONE))])
    again = reopened(design)
    again.submit("ai:x", "dot", [cells((0, 3, 0, STONE))])
    assert again.history(1)[0].message.startswith("dot") and again.save_point() is None


def test_a_git_that_hangs_is_stopped_and_leaves_no_lock(design, monkeypatch, tmp_path):
    slow = tmp_path / "bin" / "git"
    slow.parent.mkdir()
    slow.write_text('#!/bin/sh\ntouch "$GIT_DIR/index.lock"\nsleep 60 &\nwait\n')
    slow.chmod(0o755)
    monkeypatch.setattr("studio.history.GIT_SECONDS", 0.3)
    with monkeypatch.context() as patch:
        patch.setenv("PATH", f"{slow.parent}:{os.environ['PATH']}")
        started = time.monotonic()
        with pytest.raises(DesignError, match="git add took longer than"):
            design.store.git.commit("x", "James")
    assert time.monotonic() - started < 5
    monkeypatch.setattr("studio.history.GIT_SECONDS", 60)
    design.submit("james", "dot", [cells((0, 1, 0, STONE))])
    assert design.save_point()


def test_closing_packs_the_history(design, monkeypatch):
    monkeypatch.setattr("studio.history.LOOSE_OBJECTS", 30)
    for i in range(10):
        design.submit("james", "dot", [cells((i, 1, 0, STONE))])
        design.save_point()
    design.close()
    objects = design.store.path / ".git" / "objects"
    assert len(list(objects.glob("??/*"))) == 0 and list(objects.glob("pack/*.pack"))
    assert len(design.history(100)) == 13


def test_a_design_is_private_and_has_its_own_identity(design, tmp_path):
    path = design.store.path
    assert git(path, "log", "--format=%cn", "-1").stdout == "Schematic Studio\n"
    assert git(path, "status", "--porcelain").stdout == ""
    git(tmp_path, "init", "--bare", "elsewhere.git")
    pushed = git(path, "push", str(tmp_path / "elsewhere.git"), "main")
    assert pushed.returncode and "never pushed" in pushed.stderr
    with pytest.raises(DesignError, match="already a design"):
        create("base", "Again", tmp_path)
    with pytest.raises(DesignError, match="not a usable design name"):
        create("../escape", "Out", tmp_path)
