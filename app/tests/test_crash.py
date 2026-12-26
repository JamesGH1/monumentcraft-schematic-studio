"""The studio is killed at random moments, over and over, on the same design. Each time it must open again as it
was after some change, no older than the last one it reported, and must be able to go on, Git included."""

import os
import random
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from engine import AIR, STONE, at, cells, new_design, put, run

from studio.session import Session

AI = "ai:claude-code-1f3c"
PLACES = {"james": (0, 40, 80), AI: (120, 160, 200)}
"""Each writes his number, bit by bit, in three places far apart: three files that must agree."""


def write(session: Session, number: int) -> str:
    """Change number `number`: every third one is an AI's, which makes two commits."""
    actor = AI if number % 3 == 0 else "james"
    bits = [(x + i, 50, 0, STONE if number >> i & 1 else AIR) for x in PLACES[actor] for i in range(14)]
    ops = [cells(*bits)]
    if actor == "james":
        ops.append(put("tower", at=[0, 100, number]))
    session.submit(actor, f"number {number}", ops)
    if number % 7 == 0:
        session.save_point()
    return actor


def read(session: Session, actor: str) -> int:
    numbers = {sum((at(session, x + i, 50, 0) == "stone") << i for i in range(14)) for x in PLACES[actor]}
    if actor == "james" and "tower" in session.design.parts:
        numbers.add(session.design.parts["tower"].at[2])
    assert len(numbers) == 1, f"half a change: {numbers}"
    return numbers.pop()


def go_on(path: Path) -> None:
    """The process that gets killed. It says each number once the change is made."""
    session = Session.open(path, run)
    print("open", flush=True)
    number = max(read(session, actor) for actor in PLACES)
    while True:
        number += 1
        write(session, number)
        print(number, flush=True)


def kill_again_and_again(folder: Path, times: int, seed: int) -> int:
    path, chance = new_design(folder).store.path, random.Random(seed)
    last = locks = 0
    for round_ in range(times):
        process = subprocess.Popen([sys.executable, __file__, path], stdout=subprocess.PIPE, text=True)
        assert process.stdout.readline() == "open\n"
        time.sleep(chance.random() ** 2 * 0.8)
        os.kill(process.pid, signal.SIGKILL)
        told = [int(line) for line in process.communicate()[0].split() if line.isdigit()]
        last = max([last, *told])

        locks += any((path / ".git").rglob("*.lock"))
        session = Session.open(path, run)
        found = max(read(session, actor) for actor in PLACES)
        assert last <= found <= last + 1, f"round {round_}: {last} was reported, {found} is there"
        last = found + 1
        write(session, last)
        session.save_point()
        assert not session.store.git._run("status", "--porcelain")
        assert max(read(Session.open(path, run), actor) for actor in PLACES) == last
    Session.open(path, run).store.git._run("fsck", "--strict")
    print(f"  {times} kills over {last} changes, {locks} left a lock behind")
    return last


def test_a_killed_studio_opens_again_with_a_whole_design(tmp_path):
    assert kill_again_and_again(tmp_path, 5, seed=1) > 10


@pytest.mark.slow
def test_a_hundred_kills(tmp_path):
    assert kill_again_and_again(tmp_path, 100, seed=2) > 100


if __name__ == "__main__":
    go_on(Path(sys.argv[1]))
