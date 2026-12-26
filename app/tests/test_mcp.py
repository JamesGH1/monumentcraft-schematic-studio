"""The tools, driven the way T3 does it: the SDK's own client over stdio against a running server."""

import asyncio
import json
import os
import re
import subprocess
import sys
import time
from types import SimpleNamespace

import numpy as np
import pytest
from live import running
from mcp.client import Client
from mcp.client.stdio import StdioServerParameters

from studio import config
from studio.actors import new_ai, who
from studio.ai_tools import TOOLS
from studio.grid import SectionMap, Table
from studio.litematic import write
from studio.tool_specs import BY_NAME, INSTRUCTIONS

TOWER = '''"""A square tower."""
from studio_gen import Build, param

PARAMS = {"height": param(12, 1, 60, "how high, blocks")}


def build(p, b: Build):
    b.box((0, 0, 0), (9, p.height - 1, 9), "@WALL")
'''


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    with running(tmp_path_factory.mktemp("mcp"), 3853) as found:
        yield found


def environment(folder, port):
    names = {"DESIGNS": "designs", "CACHE": "cache", "CONFIG": "config", "SOCKET": "studio.sock"}
    return {f"STUDIO_{k}": str(folder / v) for k, v in names.items()} | {"STUDIO_PORT": str(port)}


def bridge(server, *args):
    keep = {
        k: os.environ[k] for k in ("PATH", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS") if k in os.environ
    }
    return Client(
        StdioServerParameters(
            command=sys.executable,
            args=["-I", "-m", "studio.mcp_server", *args],
            env=keep | environment(server.socket.parent, server.port),
        )
    )


class Thread:
    """An AI in a T3 thread."""

    def __init__(self, client):
        self.client = client

    async def __call__(self, tool, **args):
        result = await self.client.call_tool(tool, args)
        text = result.content[0].text
        assert len(text.encode()) < 25_000 and len(result.content) <= 3
        assert not result.is_error, text
        return text

    async def fails(self, tool, **args):
        result = await self.client.call_tool(tool, args)
        assert result.is_error, result.content[0].text
        return result.content[0].text


def test_the_tools_cost_little_and_say_honestly_what_they_do(server):
    async def story():
        async with bridge(server) as client:
            return await client.list_tools()

    tools = asyncio.run(story()).tools
    assert {t.name for t in tools} == TOOLS.keys() == BY_NAME.keys()
    assert len(json.dumps([t.model_dump(by_alias=True, exclude_none=True) for t in tools])) / 4 < 4000
    assert len(INSTRUCTIONS) < 1500
    writers = {t.name for t in tools if not t.annotations.read_only_hint}
    assert writers == {
        "design_create", "generator_write", "part_put", "part_remove", "palette_put", "blocks_edit",
        "proposal_withdraw", "undo", "import_litematic", "export_litematic",
    }  # fmt: skip
    text = json.dumps([t.input_schema for t in tools])
    assert not any(word in text for word in ("anyOf", "oneOf", "$ref", "null}"))


@pytest.mark.sandbox
def test_building_with_james(server):
    async def story():
        async with bridge(server, "--design", "tower-base") as client:
            ai = Thread(client)
            assert "tower-base" in await ai("design_create", name="Tower base")
            assert "APPLIED" in await ai(
                "palette_put", name="main", label="walls", roles={"WALL": {"block": "bricks"}}
            )
            wrong = await ai.fails(
                "generator_write", name="tower", label="x", code=TOWER.replace("p.height", "p.hight")
            )
            assert "hight" in wrong and "line 8" in wrong
            tried = await ai("generator_write", name="tower", label="a tower", code=TOWER)
            assert "1,200 cells" in tried and "10 x 12 x 10" in tried and "APPLIED" in tried

            asked = await ai("part_put", id="tower", generator="tower", label="put up the tower")
            assert "WAITING FOR JAMES" in asked and "1,200" in asked and "/d/tower-base" in asked
            assert "Empty" in await ai("design_info")
            page = server.join("tower-base")
            waiting = asyncio.create_task(ai("proposal_wait"))
            await asyncio.sleep(0.2)
            shown = page.proposal()
            assert shown["who"] == "Mcp"
            page.ask("accept", proposal=shown["id"], revision=shown["revision"])
            decision = await waiting
            assert "ACCEPTED" in decision

            version = int(re.search(r"version (\d+)", decision)[1])
            page.set([0, 11, 0, "minecraft:gold_block"])
            news = await ai("changes_since", version=version)
            assert "0 11 0: bricks -> gold_block" in news
            info = await ai("design_info")
            assert "height=12*" in info and "1 by James, 0 by AIs" in info and "0 11 0 gold_block" in info
            higher = await ai("part_put", id="tower", params={"height": 13}, label="one higher")
            assert "APPLIED" in higher and "+100 -0 ~0" in higher
            assert "gold_block (hand edit, over tower)" in await ai("blocks_query", points=[[0, 11, 0]])
            layers = await ai("blocks_query", box=[-1, 9, -1, 10, 12, 10])
            assert "y 9..10, 12" in layers and "y 11" in layers
            assert "APPLIED" in await ai("undo") and "1,200 blocks" in await ai("design_info")
            assert "1 within 0 11 0\n0 11 0" in await ai("measure", what="find", block="gold_block")
            summary = await ai("measure")
            assert "10 x 12 x 10" in summary and "All in one piece" in summary
            assert "differ, within" in summary and "0 11 0 is gold_block" in summary
            assert "axis" in await ai.fails("measure", what="profile")
            page.close()

    asyncio.run(story())


def fill(box, value="minecraft:stone"):
    return [{"op": "fill", "box": box, "value": value}]


def test_all_an_ai_does_goes_into_the_proposal_that_waits(server):
    """Small or big, it is added; its own looks show it; nobody else's do."""
    slug, page = server.new("Growing"), None

    def ai(tool, **args):
        answer = server.ai(tool, slug, **args)
        return answer.get("text") or answer["error"]

    page = server.join(slug)
    first = ai("blocks_edit", label="floor", ops=fill([0, 0, 0, 29, 0, 29]))
    assert first.startswith("WAITING FOR JAMES: nothing is in the design yet. This changes 900 blocks")
    assert "Written" not in first and f"/d/{slug}" in first
    more = ai("blocks_edit", label="a post", ops=fill([0, 1, 0, 0, 3, 0]))
    assert more.startswith("Added to your waiting proposal: now 2 steps, +903 -0 ~0 blocks. Nothing is in")
    assert "3 steps" in ai("palette_put", name="main", label="walls", roles={"WALL": {"block": "bricks"}})
    assert "2 1 0: stone" not in ai("blocks_query", points=[[0, 1, 0]])
    mine = ai("blocks_query", points=[[0, 1, 0]])
    assert mine.startswith("With your waiting proposal") and "0 1 0: stone" in mine
    assert "0 1 0: air" in ai("blocks_query", points=[[0, 1, 0]], show="current")
    assert "903 blocks" in ai("measure") and "no blocks" in ai("measure", show="current")
    others = ai("blocks_query", points=[[0, 1, 0]], actor="ai:codex-0002")
    assert "without the waiting proposal by Test" in others and "0 1 0: air" in others
    assert "isn't yours" in ai("proposal_withdraw", actor="ai:codex-0002")
    assert "proposal_withdraw takes it back" in ai("undo")

    shown = page.proposal()
    while len(shown["entries"]) < 1:
        shown = page.proposal()
    assert page.ask("reject", proposal=shown["id"], note="smaller")["ok"]
    refused = ai("blocks_edit", label="a small one", ops=fill([0, 0, 0, 0, 0, 0]))
    assert (
        "Nothing was written" in refused
        and 'REJECTED by James; nothing changed. The note: "smaller"' in refused
    )
    assert "APPLIED" in ai("blocks_edit", label="a small one", ops=fill([0, 0, 0, 0, 0, 0]))
    assert "REJECTED" in ai("proposal_wait")  # asked again, it is said again
    ai("blocks_edit", label="again", ops=fill([0, 0, 0, 29, 0, 29]))
    assert "Withdrawn: again" in ai("proposal_withdraw")
    assert "withdrawn by you" in ai("proposal_wait")


@pytest.mark.parametrize("tool", ["changes_since", "design_info", "proposal_wait", "generator_write"])
def test_every_way_to_hear_of_a_decision_tells_it_once(server, tool):
    slug = server.new(f"News {tool}")
    page = server.join(slug)
    server.ai("blocks_edit", slug, label="floor", ops=fill([0, 0, 0, 29, 0, 29]))
    page.ask("reject", proposal=page.proposal()["id"], note="smaller")
    args = {
        "changes_since": {"version": page.hello["version"]},
        "generator_write": {"name": "t", "label": "x", "code": TOWER},
    }
    answer = server.ai(tool, slug, **args.get(tool, {}))
    text = answer.get("text") or answer["error"]
    assert "Your proposal 'floor': REJECTED" in text and "smaller" in text
    assert ("Nobody else changed anything" in text) == (tool == "changes_since")
    assert "REJECTED" not in server.ai("design_info", slug)["text"]
    assert "APPLIED" in server.ai("blocks_edit", slug, label="small", ops=fill([0, 0, 0, 0, 0, 0]))["text"]


def test_a_second_ai_hears_whose_suggestion_is_in_the_way(server):
    slug = server.new("Two")
    page = server.join(slug)
    server.ai("blocks_edit", slug, label="floor", ops=fill([0, 0, 0, 29, 0, 29]))
    other = {"actor": "ai:codex-0002"}
    refused = server.ai("blocks_edit", slug, label="roof", ops=fill([0, 9, 0, 29, 9, 29]), **other)["error"]
    assert "by Test waits already (floor)" in refused and "Work on another design" in refused
    assert "another AI's: floor, by Test" in server.ai("proposal_wait", slug, seconds=1, **other)["text"]
    page.ask("reject", proposal=page.proposal()["id"])
    assert "is decided" not in server.ai("proposal_wait", slug, **other)["text"]
    assert (
        "WAITING"
        in server.ai("blocks_edit", slug, label="roof", ops=fill([0, 9, 0, 29, 9, 29]), **other)["text"]
    )
    assert (
        "WAITING FOR JAMES, not in what follows: roof, by you"
        in server.ai("design_info", slug, **other)["text"]
    )


@pytest.mark.sandbox
def test_the_way_on_from_a_suggestion_that_can_not_be_built(server):
    slug = server.new("Stuck")
    page = server.join(slug)
    slab = TOWER.replace("@WALL", "stone")
    server.ai("generator_write", slug, name="slab", label="x", code=slab)
    server.ai("part_put", slug, id="a", generator="slab", label="x", params={"height": 1})
    server.ai("part_put", slug, id="b", generator="slab", label="taller", below="a", params={"height": 40})

    def problem():
        time.sleep(0.5)
        return server.http.get(f"/api/designs/{slug}").json()["proposal"]["problem"]

    another = {"op": "part_put", "id": "c", "generator": "slab", "at": [30, 0, 0], "params": {"height": 1}}
    page.ask("apply", ops=[another])
    assert problem() is None  # another part is no reason
    page.ask("apply", ops=[{"op": "part_remove", "id": "a"}])
    assert "there is no other part 'a'" in problem()
    said = server.ai("proposal_wait", slug, seconds=1)["text"]
    assert "can't be built" in said and "proposal_withdraw, then send again" in said
    more = server.ai("blocks_edit", slug, label="dot", ops=fill([0, 0, 0, 0, 0, 0]))["error"]
    assert "Withdraw it" in more


@pytest.mark.sandbox
def test_an_export_says_what_is_not_in_it(server):
    slug = server.new("Partial")
    server.ai("generator_write", slug, name="t", label="x", code=TOWER.replace("@WALL", "stone"))
    server.ai("part_put", slug, id="a", generator="t", label="x", params={"height": 2})
    server.ai("blocks_edit", slug, label="dot", ops=fill([20, 9, 0, 20, 9, 0]))
    server.ai("blocks_edit", slug, label="floor", ops=fill([20, 0, 0, 49, 0, 29]))
    room = server.hub.room(slug)
    asyncio.run_coroutine_threadsafe(room.close(), room._loop).result(20)
    (room.path / "generators" / "t.py").write_text("broken(")
    text = server.ai("export_litematic", slug)["text"]
    assert "NOT IN THE FILE, tell James: part 'a': generator 't'" in text
    assert "Without the proposal that waits: floor, by you" in text


def test_james_hears_when_his_own_edits_are_touched(server):
    slug = server.new("His edits")
    page = server.join(slug)
    page.set([5, 0, 5, "minecraft:gold_block"], [6, 0, 5, "minecraft:gold_block"])
    info = server.ai("design_info", slug)["text"]
    assert "2 by James, 0 by AIs" in info and "5 0 5 gold_block" in info
    asked = server.ai("blocks_edit", slug, label="small", ops=fill([5, 0, 5, 5, 0, 5]))["text"]
    assert "WAITING FOR JAMES" in asked and "1 of James's hand edits, the first at 5 0 5" in asked
    assert page.proposal()["hand"] == 1


def test_undoing_an_accepted_proposal_is_a_proposal(server):
    slug = server.new("Undo")
    page = server.join(slug)
    server.ai("blocks_edit", slug, label="floor", ops=fill([0, 0, 0, 29, 0, 29]))
    shown = page.proposal()
    page.ask("accept", proposal=shown["id"], revision=shown["revision"])
    server.ai("proposal_wait", slug)
    asked = server.ai("undo", slug)["text"]
    assert asked.startswith("Undo: floor") and "WAITING FOR JAMES" in asked and "-900" in asked


@pytest.mark.sandbox
def test_one_part_alone_and_one_below_another(server):
    slug = server.new("Parts")

    def ai(tool, **args):
        answer = server.ai(tool, slug, **args)
        return answer.get("text") or answer["error"]

    slab = TOWER.replace("(9, p.height - 1, 9)", "(p.height - 1, 0, 9)").replace("@WALL", "stone")
    ai("generator_write", name="slab", label="x", code=slab)
    ai("generator_write", name="other", label="x", code=slab.replace("stone", "~oak_fence"))
    ai("part_put", id="fence", generator="other", label="x")
    ai("part_put", id="base", generator="slab", label="x", params={"height": 20})
    assert "stone (base, over fence)" in ai("blocks_query", points=[[0, 0, 0]])
    only = ai("measure", part=["fence"])
    assert "12 x 1 x 10" in only and "oak_fence 120" in only and "exactly" in only
    assert "20 x 1 x 10" in ai("measure", part="base")
    assert "the parts are: fence, base" in ai("measure", part=["roof"])
    assert "order of the parts" in ai("part_put", id="base", below="fence", label="x")
    assert "oak_fence[east=true" in ai("blocks_query", points=[[0, 0, 0]])
    empty = TOWER.replace('b.box((0, 0, 0), (9, p.height - 1, 9), "@WALL")', "print('hm')")
    refused = ai("generator_write", name="nothing", label="x", code=empty)
    assert "placed no blocks" in refused and "hm" in refused


@pytest.mark.sandbox
def test_a_test_run_names_every_role_without_a_block(server):
    slug = server.new("Roles")
    server.ai("palette_put", slug, name="main", label="x", roles={"WALL": {"block": "bricks"}})
    code = TOWER.replace("@WALL", "@WALL:stairs[facing=north]")
    text = server.ai("generator_write", slug, name="t", label="x", code=code)["text"]
    assert "No palette has a block for @WALL:stairs" in text


def test_a_summary_is_short_whatever_the_build(server):
    slug = server.new("Busy")
    page = server.join(slug)
    names = ["oak_stairs", "stone_stairs", "brick_stairs", "oak_slab", "stone", "dirt", "bricks", "oak_fence"]
    cells = [[x, y, (x * 7 + y) % 40, names[(x + y) % 8]] for x in range(60) for y in range(0, 40, 2)]
    page.set(*cells)
    names = [f"{kind}[facing={side},half={half}]" for kind in ("oak_stairs", "stone_stairs")
             for side in ("north", "south", "east", "west") for half in ("top", "bottom")]  # fmt: skip
    page.set(*([70 + i, 0, 4 * j, name] for i, name in enumerate(names) for j in range(5)))
    page.set(
        *(
            [70 + i, 0, 4 * j, name.replace("half", "waterlogged=true,half")]
            for i, name in enumerate(names)
            for j in range(5, 9)
        )
    )
    text = server.ai("measure", slug)["text"]
    assert "oak_stairs 222," in text  # every way it faces, also those beyond the first few
    assert (
        len(text) < 2500 and "waterlogged=false" not in text and text.splitlines()[1].count("oak_stairs") == 1
    )
    assert "y 2: 60" in server.ai("measure", slug, what="levels")["text"]


def test_two_threads_of_one_program_are_two_ais():
    a, b = new_ai("claude-code"), new_ai("claude-code")
    assert a != b and who(a) == who(b) == "Claude Code" and len(new_ai("x" * 99)) <= 43
    assert [who(new_ai(n)) for n in ("codex-mcp-client", "OpenCode", "My Tool", "")] == [
        "Codex", "OpenCode", "My Tool", "Unknown",
    ]  # fmt: skip


def test_mistakes_come_back_as_advice(server):
    async def story():
        async with bridge(server) as client:
            ai = Thread(client)
            await ai("design_create", name="Mistakes")
            assert "designs_list" in await ai.fails("design_info")
            assert "mistakes" in await ai.fails("design_info", design="mistake")
            assert "one of" in await ai.fails("part_put", design="mistakes", id="a", label="x", rotate=45)
            assert "no parameter" in await ai.fails("undo", design="mistakes", steps=3)
            edit = {"op": "set", "cells": [[0, 0, 0, "oak_plank"]]}
            assert "minecraft:oak_planks" in await ai.fails(
                "blocks_edit", design="mistakes", label="x", ops=[edit]
            )
            assert "nothing to undo" in await ai.fails("undo", design="mistakes")
            long = await ai.fails("generator_read", design="mistakes", name="x" * 1_000_000)
            assert len(long) < 5000
            assert "litematic" in await ai.fails(
                "import_litematic", design="mistakes", path="/etc/passwd", label="x"
            )
            as_text = json.dumps([edit | {"cells": [[0, 0, 0, "stone"]]}])
            assert "APPLIED" in await ai("blocks_edit", design="mistakes", label="x", ops=as_text)

    asyncio.run(story())


def test_files_in_and_out(server, tmp_path):
    states = Table()
    cube = SectionMap.from_dense(np.full((5, 5, 5), states.id("minecraft:stone"), np.uint16), (0, 0, 0))
    write(tmp_path / "Cube 5.litematic", cube, states, name="Cube", author="test")

    async def story():
        async with bridge(server, "--design", "files") as client:
            ai = Thread(client)
            await ai("design_create", name="Files")
            path = str(tmp_path / "Cube 5.litematic")
            brought = await ai("import_litematic", path=path, label="a cube", at=[10, 0, 0])
            assert "APPLIED" in brought and "Read Cube 5.litematic, as part cube-5 at 10 0 0" in brought
            assert "as part cube-5-2 at 23 0 0" in await ai("import_litematic", path=path, label="another")
            await ai("undo")
            (tmp_path / "Broken.litematic").write_bytes(b"junk")
            broken = await ai.fails("import_litematic", path=str(tmp_path / "Broken.litematic"), label="x")
            assert "/tmp" not in broken and ".studio" not in broken
            assert "5 x 5 x 5 (x 10..14" in await ai("design_info")
            return await ai("export_litematic")

    assert "125 blocks" in asyncio.run(story())


@pytest.mark.jar
@pytest.mark.skipif(not config.JAR.is_file(), reason="needs the client jar")
def test_pictures_reach_the_model_and_the_disk(server):
    async def story():
        async with bridge(server, "--design", "pictures") as client:
            ai = Thread(client)
            await ai("design_create", name="Pictures")
            floor = [{"op": "fill", "box": [0, 0, 0, 19, 0, 19], "value": "minecraft:oak_planks"}]
            await ai("blocks_edit", ops=floor, label="floor")
            shown = await client.call_tool("render", {"views": ["iso", "eye 2 2 18 to 10 0 0"], "size": 9000})
            await ai("blocks_edit", ops=[floor[0] | {"box": [0, 1, 0, 29, 1, 29]}], label="roof")
            return shown, await client.call_tool("render", {"show": "diff"})

    for result in asyncio.run(story()):
        text, picture = result.content
        assert picture.type == "image" and len(picture.data) < 400_000
        assert os.path.getsize(text.text.rpartition("Saved as ")[2]) == len(
            picture.data
        ) * 3 // 4 - picture.data.count("=")


@pytest.mark.sandbox
def test_a_call_starts_the_studio_when_it_is_not_running(tmp_path):
    folder = SimpleNamespace(socket=tmp_path / "studio.sock", port=3854)

    async def story():
        async with bridge(folder) as client:
            return await Thread(client)("designs_list")

    try:
        assert "no designs yet" in asyncio.run(story())
        shown = ["systemctl", "--user", "show", "schematic-studio-3854", "-p", "MemoryMax", "--value"]
        assert subprocess.run(shown, capture_output=True, text=True).stdout.strip() == str(2 << 30)
    finally:
        subprocess.run(["systemctl", "--user", "stop", "schematic-studio-3854"], check=False)
    assert not (tmp_path / "studio.sock").exists()
