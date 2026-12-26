import asyncio
import contextlib
import json
import shutil
import socket
import subprocess
import threading
import time

import numpy as np
import pytest
from engine import new_design
from live import AI, read_frame, running
from websockets.exceptions import ConnectionClosed

from studio import gate, hub
from studio.compose import Composer
from studio.content import Content, save
from studio.grid import SectionMap
from studio.proposal import Proposal
from studio.room import OUTBOX_BYTES, Client
from studio.session import Session
from studio.wire import RESYNC, proposal_news

STONE = "minecraft:stone"


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    with running(tmp_path_factory.mktemp("server"), 3852) as found:
        yield found


@pytest.fixture
def slug(server, request):
    return server.new(request.node.name[5:45])


def block(server, slug, x, y, z):
    """The state at a cell, read the way the page does it."""
    states = server.http.get(f"/api/designs/{slug}").json()["states"]
    _, _, sections = read_frame(server.http.get(f"/api/designs/{slug}/blocks").content)
    section = sections.get((x >> 4, y >> 4, z >> 4), np.zeros(4096, int))
    return states[section[(y & 15) * 256 + (z & 15) * 16 + (x & 15)]]


def fill(size, value="minecraft:stone"):
    return [{"op": "fill", "box": [0, 0, 0, size - 1, 0, size - 1], "value": value}]


def limit(page, blocks):
    assert page.ask("apply", ops=[{"op": "settings", "ai_limit": blocks}])["ok"]


@pytest.fixture
def slow_generators(monkeypatch):
    """Every run takes 0.4 s and gives a row of stone as long as its `n`. Returns how many ran at once."""
    running, most = [], []

    def make(composer, key, part, _code):
        running.append(key)
        most.append(len(running))
        time.sleep(0.4)
        row = SectionMap()
        row.set_many(
            np.stack([np.arange(part.params["n"]), *np.zeros((2, part.params["n"]), int)], axis=1), 1
        )
        save(composer._cache / f"{key}.npz", Content(row, ["-", STONE]))
        running.remove(key)

    monkeypatch.setattr(Composer, "_make", make)
    return most


def test_an_edit_reaches_the_other_browser(server, slug):
    mine, other = server.join(slug), server.join(slug)
    reply = mine.set([1, 2, -3, STONE], [40, 0, 0, "oak_planks"])
    assert reply["ok"] and reply["version"] == mine.hello["version"] + 1
    news = other.next("change")
    assert (news["version"], news["actor"], news["added"]) == (reply["version"], "james", 2)
    magic, version, sections = other.frame()
    assert (magic, version, set(sections)) == (b"SSD1", reply["version"], {(0, 0, -1), (2, 0, 0)})
    names = dict(enumerate(news["states_added"], news["states_from"]))
    assert names[int(sections[0, 0, -1][2 * 256 + 13 * 16 + 1])] == STONE
    assert block(server, slug, 40, 0, 0) == "minecraft:oak_planks"

    assert other.ask("undo")["ok"]
    mine.next("change")
    _, _, emptied = mine.frame()
    assert not any(section.any() for section in emptied.values())


def test_a_wrong_edit_changes_nothing_and_helps(server, slug):
    page = server.join(slug)
    reply = page.set([0, 0, 0, STONE], [1, 0, 0, "minecraft:stoone"])
    assert not reply["ok"] and "minecraft:stone" in reply["suggestions"]
    assert server.http.get(f"/api/designs/{slug}").json()["blocks"] == 0


def test_the_snapshot_is_only_sent_when_it_changed(server, slug):
    page, url = server.join(slug), f"/api/designs/{slug}/blocks"
    first = server.http.get(url)
    assert server.http.get(url, headers={"If-None-Match": first.headers["etag"]}).status_code == 304
    page.set([0, 0, 0, STONE])
    assert server.http.get(url, headers={"If-None-Match": first.headers["etag"]}).status_code == 200


def test_james_accepts_an_ai_proposal(server, slug):
    page, other = server.join(slug), server.join(slug)
    answer = server.ai("blocks_edit", slug, ops=fill(30), label="floor")
    assert "WAITING FOR JAMES" in answer["text"] and "900" in answer["text"]
    proposal = page.proposal()
    magic, _, sections = page.frame()
    assert (
        magic == b"SSP1" and sum(np.count_nonzero(s) for s in sections.values()) == 900 == proposal["added"]
    )
    assert server.http.get(f"/api/designs/{slug}").json()["blocks"] == 0

    other.set([5, 0, 5, "minecraft:glass"])  # his edit under the ghost stays his, and that is a new picture
    changed = page.proposal()
    assert changed["revision"] > proposal["revision"] and changed["added"] == 899
    _, _, sections = page.frame()
    states = server.http.get(f"/api/designs/{slug}").json()["states"]
    assert states[sections[0, 0, 0][5 * 16 + 5]] == "minecraft:glass"

    old = page.ask("accept", proposal=proposal["id"], revision=proposal["revision"])
    assert not old["ok"] and block(server, slug, 0, 0, 0) == "minecraft:air"
    reply = page.ask("accept", proposal=proposal["id"], revision=changed["revision"])
    assert reply["ok"] and reply["kept"] == 1
    assert block(server, slug, 5, 0, 5) == "minecraft:glass" and block(server, slug, 0, 0, 0) == STONE
    assert "ACCEPTED" in server.ai("proposal_wait", slug)["text"]
    assert not page.ask("accept", proposal=proposal["id"], revision=changed["revision"])["ok"]


def test_edits_in_a_row_wait_for_no_slow_proposal(server, slug, monkeypatch):
    page, refreshed = server.join(slug), []

    def slow(session):
        refreshed.append(session.version)
        time.sleep(0.4)

    server.ai("blocks_edit", slug, ops=fill(30), label="floor")
    monkeypatch.setattr(Session, "refresh", slow)
    longest = 0.0
    for i in range(12):
        started = time.monotonic()
        last = page.set([i, 5, 0, STONE])["version"]
        longest = max(longest, time.monotonic() - started)
        time.sleep(0.04)
    time.sleep(1)
    assert refreshed == [last] and longest < 0.3


def test_generators_leave_room_for_james(server, slug, slow_generators):
    page = server.join(slug)
    crowd = [
        threading.Thread(
            target=server.ai,
            args=("part_put", slug, f"ai:x-000{i}"),
            kwargs={"id": f"p{i}", "generator": "hall", "label": "x", "params": {"n": i + 1}},
        )
        for i in range(6)
    ]
    for one in crowd:
        one.start()
    time.sleep(0.1)
    started = time.monotonic()
    assert page.set([0, 0, 0, STONE])["ok"] and time.monotonic() - started < 0.3
    for one in crowd:
        one.join()
    assert max(slow_generators) == hub.GENERATORS_AT_ONCE


def test_james_waits_for_no_generator_that_a_suggestion_needs(server, slug, slow_generators):
    """His click took 3.7 s when the suggestion had to be built again on what he had changed."""
    page = server.join(slug)
    put = {"op": "part_put", "id": "a", "generator": "hall"}
    page.ask("apply", ops=[put | {"params": {"n": 5}}, {"op": "settings", "ai_limit": 0}])
    assert "WAITING" in server.ai("part_put", slug, id="a", params={"m": 1}, at=[0, 1, 0], label="x")["text"]
    page.ask("apply", ops=[put | {"params": {"n": 9}}])  # and so the suggestion needs another run
    time.sleep(0.1)
    started = time.monotonic()
    for x in range(5):
        assert page.set([x, 5, 0, STONE])["ok"]
    assert time.monotonic() - started < 0.3
    asked = page.proposal()
    while asked["added"] != 9:
        asked = page.proposal()
    assert page.ask("accept", proposal=asked["id"], revision=asked["revision"])["ok"]


def test_a_rejection_reaches_a_waiting_ai_with_the_note(server, slug):
    page = server.join(slug)
    server.ai("blocks_edit", slug, ops=fill(30), label="floor")
    proposal = page.proposal()
    page.connection.send(
        json.dumps({"id": "r", "type": "reject", "proposal": proposal["id"], "note": "too big"})
    )
    started = time.monotonic()
    answer = server.ai("proposal_wait", slug, seconds=20)["text"]
    assert "REJECTED" in answer and "too big" in answer and time.monotonic() - started < 5
    assert page.next("closed")["outcome"] == "rejected"


def test_an_ai_cannot_accept_its_own_big_change(server, slug):
    page = server.join(slug)
    server.ai("blocks_edit", slug, ops=fill(30), label="floor")
    pending = page.proposal()["id"]
    tries = [
        server.ai("proposal_accept", slug, proposal=pending),
        server.ai("blocks_edit", slug, label="x", ops=[{"op": "settings", "ai_limit": 10**9}]),
        server.ai("blocks_edit", slug, actor="james", ops=fill(30), label="floor"),
        server.ai("blocks_edit", slug, actor="ai:x\njames", ops=fill(30), label="floor"),
        server.ai("blocks_edit", slug, actor="ai:claude\n-0001", ops=fill(30), label="floor"),
        server.raw(json.dumps({"type": "accept", "proposal": pending}).encode() + b"\n"),
        server.raw(b'{"tool": "accept", "args": {}, "actor": "james"}\n'),
        server.raw(b"[" * 100_000 + b"\n"),
    ]
    assert all("error" in answer for answer in tries)
    after = server.http.get(f"/api/designs/{slug}").json()
    assert after["blocks"] == 0 and after["proposal"]["id"] == pending and after["ai_limit"] == 512


def test_a_new_connection_catches_up(server, slug):
    first = server.join(slug)
    first.set([0, 0, 0, STONE])
    server.ai("blocks_edit", slug, ops=fill(30), label="floor")
    first.close()
    again = server.join(slug)
    assert again.hello["version"] == first.hello["version"] + 1
    assert again.proposal()["added"] == 899
    assert again.frame()[0] == b"SSP1"


def test_somebody_joining_takes_no_news_from_the_others(server, slug):
    first = server.join(slug)
    server.ai("blocks_edit", slug, ops=fill(30), label="floor")
    refused = server.ai(
        "blocks_edit", slug, actor="ai:other-0002", ops=fill(31, "minecraft:gold_block"), label="x"
    )
    assert "only one" in refused["error"]  # but gold now has a number
    server.join(slug)
    first.connection.send(
        json.dumps(
            {"id": "g", "type": "apply", "ops": [{"op": "set", "cells": [[0, 9, 0, "minecraft:gold_block"]]}]}
        )
    )
    assert "minecraft:gold_block" in first.next("change")["states_added"]


def test_a_click_inside_a_big_suggestion_sends_one_section_of_it(server, slug):
    """It used to send all of it again, up to 18 MB."""
    page = server.join(slug)
    server.ai("blocks_edit", slug, ops=fill(100), label="floor")
    first = page.proposal()
    whole = page.frame()[2]
    assert len(whole) == 49 and first["gone"] == [] and first["labels"] == ["floor"]
    page.set([20, 0, 20, "minecraft:glass"])
    second = page.proposal()
    assert set(page.frame()[2]) == {(1, 0, 1)} and second["gone"] == []
    late = server.join(slug)  # somebody new gets everything, after whatever he may still have is taken away
    assert late.next("proposal")["proposal"] is None and late.proposal()["id"] == second["id"]
    assert len(late.frame()[2]) == 49
    server.ai("proposal_withdraw", slug)
    end = page.next("closed")
    assert (end["outcome"], end["who"], end["label"]) == ("withdrawn", "Test", "floor")


def test_what_a_browser_holds_of_a_suggestion_is_always_right(tmp_path):
    """Whatever happens to it: what was sent so far, put together the way the page does it, is the suggestion."""
    session = new_design(tmp_path)
    session.submit("james", "limit", [{"op": "settings", "ai_limit": 0}])
    held, told, sent = {}, {}, []

    def hear(kind, proposal):
        nonlocal told
        if kind == "proposal":
            about, data = proposal_news(proposal, session.version, told, {})
            told = proposal.sections
            sections = read_frame(data)[2]
            for key in json.loads(about)["proposal"]["gone"]:
                del held[tuple(key)]
            held.update(sections)
            sent.append(len(sections))

    session.listen(hear)
    row = {"op": "fill", "box": [0, 0, 0, 79, 0, 0], "value": STONE}
    session.submit("ai:x", "a row", [row])
    for box, value in (
        ([0, 0, 0, 40, 0, 0], STONE),
        ([50, 1, 0, 50, 1, 0], "glass"),
        ([9, 0, 0, 60, 0, 0], "air"),
    ):
        session.submit("james", "his", [row | {"box": box, "value": value}])
        session.refresh()
        assert isinstance(session.proposal, Proposal) and held.keys() == session.proposal.sections.keys()
        assert all(np.array_equal(held[key], section) for key, section in session.proposal.sections.items())
    assert sent == [5, 0, 1, 2]


def test_closing_a_design_commits_it_and_it_opens_again(server, slug):
    server.join(slug).set([0, 0, 0, STONE])
    room = server.hub.room(slug)
    asyncio.run_coroutine_threadsafe(room.close(), room._loop).result(20)
    assert block(server, slug, 0, 0, 0) == STONE
    history = server.http.get(f"/api/designs/{slug}").json()["history"]
    assert history[0]["message"].startswith("by hand") and len(history) == 2

    restored = server.http.post(f"/api/designs/{slug}/restore", json={"commit": history[1]["id"]})
    assert restored.json()["version"] > 0 and block(server, slug, 0, 0, 0) == "minecraft:air"


def test_james_takes_back_what_an_ai_did(server, slug):
    page, other = server.join(slug), server.join(slug)
    server.ai("blocks_edit", slug, ops=fill(5), label="floor")
    news = other.next("change")
    assert (news["actor"], news["who"], news["hand"]) == (AI, "Test", 0)
    page.set([0, 0, 0, "minecraft:glass"])
    reply = page.ask("undo", version=news["version"])
    assert reply["ok"] and (reply["took_back"], reply["kept"]) == ("floor", 1)
    other.next("change")
    undone = other.next("change")
    assert (undone["by"], undone["label"], undone["removed"]) == ("james", "Undo: floor", 24)
    assert not page.ask("undo", version=news["version"])["ok"]
    assert page.ask("redo")["took_back"] == "floor"
    # and it hears of it: this used to say that nobody had changed anything
    text = server.ai("changes_since", slug, version=news["version"])["text"]
    assert "James took back your change: floor" in text and "James brought back your change: floor" in text


def test_a_page_opened_later_still_offers_to_undo_the_ai(server, slug):
    assert server.http.get(f"/api/designs/{slug}").json()["undoable"] is None
    server.ai(
        "blocks_edit", slug, actor=AI, label="a stone", ops=[{"op": "set", "cells": [[0, 5, 0, "stone"]]}]
    )
    james, other = server.join(slug), server.join(slug)
    offered = {"version": james.hello["version"], "who": "Test", "label": "a stone"}
    james.set([1, 5, 0, "gold_block"])
    assert server.http.get(f"/api/designs/{slug}").json()["undoable"] == offered
    james.ask("undo", version=offered["version"])
    assert other.next("history")["undoable"] == offered  # his own edit went into the history first
    assert other.next("history")["undoable"] is None


def test_the_page_hears_of_every_edit_that_lost_its_ground(server, slug, slow_generators):
    page, other = server.join(slug), server.join(slug)
    put = {"op": "part_put", "id": "row", "generator": "hall"}
    page.ask("apply", ops=[put | {"params": {"n": 9}}])
    assert other.next("parts")["parts"][0]["box"] == [0, 0, 0, 8, 0, 0]
    page.set([7, 0, 0, "minecraft:glass"], [8, 0, 0, "minecraft:glass"])
    page.ask("apply", ops=[put | {"params": {"n": 5}}])
    assert other.next("parts")["stale"] == {
        "count": 2,
        "box": [7, 0, 0, 8, 0, 0],
        "cells": [[7, 0, 0], [8, 0, 0]],
    }
    page.set([7, 0, 0, "minecraft:dirt"])  # a hand edit can settle it too
    assert other.next("parts")["stale"]["count"] == 1
    page.ask("apply", ops=[{"op": "keep_edits", "box": None}])
    assert other.next("parts")["stale"] == {"count": 0, "box": None, "cells": []}


def test_the_page_knows_whether_everything_is_saved(server, slug):
    james = server.join(slug)
    james.set([0, 5, 0, "gold_block"])
    assert server.http.get(f"/api/designs/{slug}").json()["unsaved"]
    james.ask("save", message="Gold")
    assert not server.http.get(f"/api/designs/{slug}").json()["unsaved"]


def test_the_page_hears_which_hand_edits_a_proposal_replaces(server, slug):
    james = server.join(slug)
    james.set([2, 5, 0, "gold_block"], [3, 5, 0, "gold_block"])
    fill = {"op": "fill", "box": [3, 5, 0, 9, 5, 0], "value": "stone"}
    server.ai("blocks_edit", slug, actor=AI, label="a row", ops=[fill])
    waiting = james.proposal()
    assert (waiting["hand"], waiting["hand_cells"]) == (1, [[3, 5, 0]])


def test_a_design_made_again_under_an_old_name_is_another_one(server, slug):
    page = server.join(slug)
    page.set([0, 0, 0, STONE])
    url = f"/api/designs/{slug}/blocks"
    old = server.http.get(url).headers["etag"]
    server.hub.room(slug)._session.store.flush()
    shutil.rmtree(server.hub.root / slug)
    assert server.http.get(url).status_code == 404
    with pytest.raises(ConnectionClosed):
        page.connection.recv(timeout=5)
        page.connection.recv(timeout=5)
    assert server.new(slug) == slug
    server.join(slug).set([9, 9, 9, STONE])  # as many versions as the old one had
    assert server.http.get(url, headers={"If-None-Match": old}).status_code == 200
    assert block(server, slug, 0, 0, 0) == "minecraft:air"


def test_a_link_to_a_folder_elsewhere_is_no_design(server, slug, tmp_path):
    (tmp_path / "design.json").write_text("{}")
    (server.hub.root / "elsewhere").symlink_to(tmp_path)
    assert "elsewhere" not in {d["slug"] for d in server.http.get("/api/designs").json()}
    assert server.http.get("/api/designs/elsewhere").status_code == 404


def test_who_asks_for_nothing_is_shown_out(server, monkeypatch):
    monkeypatch.setattr(gate, "MAX_CONNECTIONS", 20)
    crowd = [socket.create_connection(("127.0.0.1", server.port)) for _ in range(40)]
    assert server.http.get("/api/designs").status_code == 200
    for one in crowd:
        one.close()
    monkeypatch.setattr(gate, "REQUEST_SECONDS", 0.2)
    slow = socket.create_connection(("127.0.0.1", server.port))
    slow.sendall(b"GET / HTTP/1.1\r\nHost: ")
    slow.settimeout(5)
    with contextlib.suppress(ConnectionResetError):  # hung up on, one way or the other
        assert slow.recv(100) == b""


def test_files_changed_from_outside_win(server, slug):
    page = server.join(slug)
    page.set([0, 0, 0, STONE])
    server.hub.room(slug)._session.store.flush()
    file = server.hub.root / slug / "hand" / "0_0_0.txt"
    file.write_text(file.read_text().replace("stone", "glass"))
    assert not page.set([1, 0, 0, STONE])["ok"]
    assert page.set([1, 0, 0, STONE])["ok"]
    assert block(server, slug, 0, 0, 0) == "minecraft:glass"


def test_export_and_import_round_trip(server, slug):
    server.join(slug).set([3, 4, 5, STONE], [4, 4, 5, "minecraft:oak_stairs[facing=west]"])
    file = server.http.get(f"/api/designs/{slug}/export.litematic")
    assert file.status_code == 200 and f"{slug}.litematic" in file.headers["content-disposition"]
    copy = server.new("Copy")
    done = server.http.post(
        f"/api/designs/{copy}/import", params={"name": "My Ship.litematic"}, content=file.content
    )
    assert done.status_code == 201 and done.json()["part"] == "my-ship"
    assert done.json()["warnings"] == []
    assert "facing=west" in block(server, copy, 1, 0, 0)
    # a second one lands beside what is there: 8 blocks of air to its east, on its lowest level
    server.join(copy).set([4, -3, 2, STONE])
    http = server.http.post(
        f"/api/designs/{copy}/import", params={"name": "b.litematic"}, content=file.content
    )
    parts = {part["id"]: part["box"] for part in server.http.get(f"/api/designs/{copy}").json()["parts"]}
    assert parts[http.json()["part"]] == [13, -3, 0, 14, -3, 0]


@pytest.mark.parametrize("body", [b"", b"junk", b"\x1f\x8b" + b"\0" * 5000])
def test_a_broken_file_is_not_kept(server, slug, body):
    answer = server.http.post(f"/api/designs/{slug}/import", params={"name": "x"}, content=body)
    assert answer.status_code == 400 and answer.json()["error"]
    assert not list((server.hub.root / slug).glob("imports/*"))


def test_hostile_requests_get_a_plain_refusal(server, slug):
    http = server.http
    for bad in ("..", "%2e%2e", "a%2f..%2fb", "UPPER", "nothing-here", "%00", "x" * 300):
        assert http.get(f"/api/designs/{bad}").status_code in (400, 404)
    for path in (
        "/../pyproject.toml",
        "/%2e%2e/%2e%2e/pyproject.toml",
        "/assets/..%2f..%2f..%2fpyproject.toml",
    ):
        assert http.get(path).status_code == 404
    for body in (b"", b"{", b"[]", b'{"name": 5}', b"[" * 100_000, b"\xff\xfe"):
        assert http.post("/api/designs", content=body).status_code == 400
    assert http.post("/api/designs", content=b"x" * (5 << 20)).status_code == 413
    assert http.post(f"/api/designs/{slug}/import", content=b"x" * (65 << 20)).status_code == 413
    assert http.post(f"/api/designs/{slug}/restore", json={"commit": "--help"}).status_code == 400

    page = server.join(slug)
    for text in ("", "{", "[]", "5", '{"id": "x", "type": "launch"}', "[" * 100_000):
        page.connection.send(text)
    page.connection.send(b"\0\1")
    for ops in (
        None,
        [],
        [{}],
        [{"op": "set", "cells": [[0, 0, 0, 5]]}],
        [{"op": "set", "cells": [[10**30, 0, 0, STONE]]}],
    ):
        assert not page.ask("apply", ops=ops)["ok"]
    assert page.set([0, 0, 0, STONE])["ok"]


def test_a_browser_that_falls_behind_is_told_to_load_again():
    async def story():
        sent, gate = [], asyncio.Event()

        async def send(message):
            await gate.wait()
            sent.append(message)

        client = Client(send)
        pump = asyncio.create_task(client.pump())
        client.tell("first")
        await asyncio.sleep(0)
        for _ in range(6):
            client.tell(b"\0" * (OUTBOX_BYTES // 4))
        client.reply({"re": 1})
        client.tell("news after")
        gate.set()
        await asyncio.sleep(0.01)
        assert sent == ["first", RESYNC, "news after", '{"re": 1}']

        client.tell(huge := b"\0" * (OUTBOX_BYTES + 1))  # one big change is no reason to start again
        await asyncio.sleep(0.01)
        pump.cancel()
        assert sent[-1] is huge

    asyncio.run(story())


def test_a_browser_that_leaves_while_it_is_let_in_is_not_kept(server, slug):
    """One that stayed behind would keep the design open for ever."""
    server.join(slug).close()
    room = server.hub.room(slug)

    async def story():
        client = Client(None)
        joining = asyncio.create_task(room.join(client))
        await asyncio.sleep(0)
        room.leave(client)
        await joining
        await asyncio.sleep(0.05)
        return client in room.clients

    assert asyncio.run_coroutine_threadsafe(story(), room._loop).result(20) is False


def test_a_dead_browser_does_not_hold_up_the_others(server, slug, monkeypatch):
    monkeypatch.setattr("studio.room.OUTBOX_BYTES", 2 << 20)
    dead, page = server.join(slug), server.join(slug)  # `dead` stops reading: its buffers fill up
    started = time.monotonic()
    for i in range(40):
        assert page.ask("apply", ops=fill(120, STONE if i % 2 else "minecraft:dirt"))["ok"]
    assert time.monotonic() - started < 10
    dead.next("resync")
    assert dead.next("proposal")["proposal"] is None
    last = page.set([0, 5, 0, STONE])["version"]
    while dead.next("change")["version"] != last:
        pass


def test_stopping_commits_everything(tmp_path):
    with running(tmp_path, 3858) as server:
        slug = server.new()
        server.join(slug).set([0, 0, 0, STONE])
    git = ["git", "-C", str(tmp_path / "designs" / slug)]
    assert subprocess.check_output([*git, "status", "--porcelain"]) == b""
    assert b"by hand" in subprocess.check_output([*git, "log", "--format=%s"])
    assert not server.socket.exists()


def test_the_page_is_cached_as_far_as_it_never_changes(server, tmp_path, monkeypatch):
    (tmp_path / "dist" / "assets").mkdir(parents=True)
    (tmp_path / "dist" / "index.html").write_text("<p>the studio")
    (tmp_path / "dist" / "assets" / "app-1a2b.js").write_text("run()")
    (tmp_path / "secret").write_text("secret")
    monkeypatch.setattr("studio.server.WEB", tmp_path / "dist")
    for path in ("/", "/d/void-base"):
        shown = server.http.get(path)
        assert shown.text == "<p>the studio" and shown.headers["cache-control"] == "no-cache"
        assert server.http.get(path, headers={"If-None-Match": shown.headers["etag"]}).status_code == 304
    script = server.http.get("/assets/app-1a2b.js")
    assert "immutable" in script.headers["cache-control"] and "javascript" in script.headers["content-type"]
    for path in ("/%2e%2e/secret", "/assets/%2e%2e/%2e%2e/secret", "/nope.js", "/assets"):
        assert server.http.get(path).status_code == 404


@pytest.mark.jar
def test_the_block_list_says_what_the_neighbours_decide(server):
    blocks = {block["id"]: block for block in server.http.get("/api/palette-blocks").json()}
    assert blocks["minecraft:oak_stairs"]["derived"] == ["shape"]
    assert blocks["minecraft:stone"]["derived"] == []
