"""Generators that attack, break or lie. Each has to end in a clean GeneratorError, in time, leaving nothing."""

import os
import subprocess
import threading
import time

import numpy as np
import pytest

from studio import sandbox
from studio.sandbox import GeneratorError, Limits, describe, run

pytestmark = pytest.mark.sandbox
QUICK = Limits(seconds=3, memory=300 * 1024 * 1024)


def leftovers() -> list[str]:
    """Scopes of ours that still exist. Whatever a generator starts lives in one."""
    ours = f"studio-gen-{os.getpid()}-*"
    listing = ["systemctl", "--user", "list-units", "--all", "--no-legend", "--plain", ours]
    return subprocess.run(listing, capture_output=True, text=True, check=True).stdout.splitlines()


@pytest.fixture(autouse=True)
def nothing_left_behind():
    yield
    patience = time.monotonic() + 2  # systemd takes a moment to forget a scope
    while leftovers() and time.monotonic() < patience:
        time.sleep(0.05)
    assert leftovers() == []


def fails(code: str, kind: str, says: str = "", limits: Limits = QUICK) -> GeneratorError:
    started = time.monotonic()
    with pytest.raises(GeneratorError) as caught:
        run(code, {}, limits)
    assert time.monotonic() - started < limits.seconds + 2
    assert caught.value.kind == kind and says in caught.value.message, str(caught.value)
    return caught.value


def test_a_good_generator():
    code = (
        "from studio_gen import Build, param\n"
        "PARAMS = {'size': param(3, 1, 9, 'blocks')}\n"
        "def build(p, b):\n"
        "    b.box((0, 0, 0), (p.size - 1, 0, 0), '@FLOOR')\n"
        "    b.set((0, 0, 0), 'minecraft:stone')\n"
        "    b.mark('end', (p.size - 1, 0, 0))\n"
        "    print('made', p.size)\n"
    )
    assert describe(code) == {"size": {"kind": "whole", "default": 3, "low": 1, "high": 9, "help": "blocks"}}
    result = run(code, {"size": 4})
    cells = {tuple(p): result.values[i] for p, i in zip(result.pos.tolist(), result.idx, strict=True)}
    assert cells == {(0, 0, 0): "minecraft:stone"} | {(x, 0, 0): "@FLOOR" for x in (1, 2, 3)}
    assert (result.pos.dtype, result.idx.dtype) == (np.int32, np.uint16)
    assert result.marks == {"end": [3, 0, 0, 3, 0, 0]} and result.log == "made 4"


# the hostile six


def test_no_network():
    fails(
        "import socket\ndef build(p, b):\n    socket.create_connection(('1.1.1.1', 53), 1)",
        "error",
        "unreachable",
    )


def test_no_abstract_sockets_or_local_services():
    fails(
        "import socket\ndef build(p, b):\n    socket.create_connection(('127.0.0.1', 22), 1)",
        "error",
        "refused",
    )


@pytest.mark.parametrize(
    "path", ["~/.ssh", str(sandbox.HERE), "/etc/passwd", "/proc/self", "/run/user", "/usr/bin/sh"]
)
def test_no_reading_outside(path):
    target = os.path.expanduser(path)
    fails(f"import os\ndef build(p, b):\n    os.stat({target!r})", "error", "No such file")


@pytest.mark.parametrize("path", ["/studio/x", "/usr/lib/x", "/x", "/studio/studio_gen/__init__.py"])
def test_no_writing_outside_tmp(path):
    fails(f"def build(p, b):\n    open('/tmp/x', 'w').close()\n    open({path!r}, 'w')", "error", "Read-only")


def test_endless_loop():
    code = "def build(p, b):\n    print('here')\n    work()\ndef work():\n    while True: pass"
    error = fails(code, "timeout", "after 3 seconds")
    assert (error.line, error.log) == (5, "here")


def test_endless_loop_in_the_library_names_the_line_that_calls_it():
    code = "def build(p, b):\n    while True:\n        b.box((0, 0, 0), (9, 9, 9), '@A')"
    assert fails(code, "timeout", limits=Limits(seconds=3, cells=10_000)).line == 3


def test_a_loop_that_swallows_everything_still_ends():
    code = "def build(p, b):\n    while True:\n        try: p.n\n        except BaseException: pass"
    assert fails(code, "timeout").line in (3, 4)


def test_too_much_memory_names_the_line():
    error = fails("import numpy as np\ndef build(p, b):\n    x = 1\n    y = np.ones(500_000_000)", "memory")
    assert error.line == 4


def test_memory_is_counted_over_all_processes():
    code = (
        "import os, mmap, time\n"
        "def build(p, b):\n"
        "    for _ in range(8):\n"  # each child may have 300 MB for itself, but not all together
        "        if os.fork() == 0:\n"
        "            m = mmap.mmap(-1, 100 << 20)\n"
        "            for i in range(0, len(m), 4096): m[i] = 1\n"
        "            time.sleep(60)\n"
        "    time.sleep(60)\n"
    )
    fails(code, "memory")


def test_fork_bomb():
    code = (
        "import os\ndef build(p, b):\n    while True:\n        try: os.fork()\n        except OSError: pass"
    )
    fails(code, "timeout")


# breaking out of the conversation


def test_print_flood_is_cut_off_and_not_kept():
    error = fails(
        "import os\ndef build(p, b):\n    while True: os.write(1, b'x' * 65536)", "output", "printed more"
    )
    assert len(error.log) <= sandbox.LOG_TAIL


def test_printing_cannot_touch_the_result():
    code = "import os\ndef build(p, b):\n    os.write(1, b'SSG1' * 99); os.write(2, b'\\x00\\xff')\n    b.set((0, 0, 0), '@A')"
    result = run(code, {})
    assert result.values == ["@A"] and result.log.endswith("SSG1��")


FORGE = "import os, struct, json\nfd = int(__import__('sys').argv[1])\ndef build(p, b):\n    "


@pytest.mark.parametrize(
    ("send", "says"),
    [
        ("os.write(fd, struct.pack('<I', 2**32 - 1) + b'{}')", "cut off"),
        ("os.write(fd, struct.pack('<I', 100) + b'{}')", "cut off"),
        ("os.write(fd, struct.pack('<I', 4) + b'\\xff\\xfe{}')", "not JSON"),
        ("h = b'[' * 200000; os.set_blocking(fd, True); os.write(fd, struct.pack('<I', len(h)) + h)", ""),
        ("h = json.dumps({'cells': 7_000_000, 'values': [], 'marks': {}}).encode(); os.write(fd, struct.pack('<I', len(h)) + h)", "claims 7000000"),
        ("h = json.dumps({'cells': 10**30, 'values': [], 'marks': {}}).encode(); os.write(fd, struct.pack('<I', len(h)) + h)", "claims"),
        ("h = json.dumps({'cells': 1, 'values': [['@A', 0, None]], 'marks': {}}).encode(); os.write(fd, struct.pack('<I', len(h)) + h + struct.pack('<iiiH', 2**31 - 1, 0, 0, 0))", "further than"),
        ("h = json.dumps({'cells': 1, 'values': [['@A', 0, None]], 'marks': {}}).encode(); os.write(fd, struct.pack('<I', len(h)) + h + struct.pack('<iiiH', 0, 0, 0, 9))", "not in its list"),
        ("h = json.dumps({'cells': 0, 'values': [['@A' * 999, 0, None]], 'marks': {}}).encode(); os.write(fd, struct.pack('<I', len(h)) + h)", "not a block"),
        ("h = json.dumps({'cells': 0, 'values': [['@A', 0, None]] * 4097, 'marks': {}}).encode(); os.write(fd, struct.pack('<I', len(h)) + h)", "list of values"),
        ("h = json.dumps({'cells': 0, 'values': [['@A', 45, None]], 'marks': {}}).encode(); os.write(fd, struct.pack('<I', len(h)) + h)", "unknown turn"),
        ("h = json.dumps({'cells': 0, 'values': [], 'marks': {'a': [1e999] * 6}}).encode(); os.write(fd, struct.pack('<I', len(h)) + h)", "mark"),
    ],
)  # fmt: skip
def test_lying_answers(send, says):
    fails(FORGE + send + "; os._exit(0)", "output", says)


def test_lying_description():
    send = 'h = b\'{"params": {"r": {"kind": [[1]]}}}\'; os.write(fd, struct.pack(\'<I\', len(h)) + h); os._exit(0)'
    with pytest.raises(GeneratorError, match="parameter 'r' makes no sense"):
        describe(f"import os, struct, sys\nfd = int(sys.argv[1])\n{send}")


def test_result_flood_is_capped():
    code = FORGE + "\n    while True: os.write(fd, b'x' * 65536)"
    fails(code, "output", "far more", Limits(seconds=10, cells=1000))


def test_leaving_without_a_word():
    fails("import os\ndef build(p, b): os._exit(3)", "crash", "status 3")
    fails("import sys\ndef build(p, b): sys.exit()", "error", "exit()")


def test_daemon_child_dies_with_the_run():
    code = (
        "import os, time\n"
        "def build(p, b):\n"
        "    if os.fork() == 0:\n"
        "        os.setsid()\n"
        "        if os.fork() == 0: time.sleep(60)\n"
        "        os._exit(0)\n"
        "    b.set((0, 0, 0), '@A')\n"
    )
    started = time.monotonic()
    assert run(code, {}).values == ["@A"]
    assert time.monotonic() - started < 3


# honest mistakes


@pytest.mark.parametrize(
    ("code", "kind", "says", "line"),
    [
        ("def build(p, b)\n    pass", "syntax", "expected ':'", 1),
        ("def build(p, b):\n    f()\ndef f(n=0):\n    f(n + 1)", "error", "without end", 4),
        ("def build(p, b):\n    b.set((0, 0, 0), 'Stone Bricks')", "error", "not a block value", 2),
        ("def build(p, b):\n    b.set((0, 0, 0), '@A')\n    b.set((1, 0, 0), 'stone_brikcs')", "error", "has no block", 3),
        ("def build(p, b):\n    b.set((0, 0, 0), '@A:stair[facing=south]')", "error", "did you mean stairs", 2),
        ("def build(p, b):\n    for i in range(5000): b.set((i, 0, 0), f'@A{i}')", "error", "at most 4,096 different", 2),
        ("def build(p, b):\n    b.fil", "error", "AttributeError", 2),
        ("import scipy\ndef build(p, b): pass", "error", "only numpy", 1),
        ("x = 1", "error", "build(p, b)", None),
        ("PARAMS = {'r': 5}\ndef build(p, b): pass", "error", "PARAMS is a dict", None),
        ("def build(p, b):\n    raise ValueError('\\ud800 \\x00 \\u202e')", "error", "", 2),
        ("x = '\ud800'\ndef build(p, b): pass", "error", "", None),
        ("\x00\x00", "syntax", "null bytes", None),
        ("class E(Exception):\n    def __str__(self): raise self\ndef build(p, b): raise E", "error", "cannot be shown", 3),
        ("def build(p, b): b.box((0, 0, 0), (999, 999, 999), '@A')", "error", "1000 x 1000 x 1000", 1),
    ],
)  # fmt: skip
def test_mistakes_are_explained(code, kind, says, line):
    assert fails(code, kind, says).line == line


def test_parameters_are_checked():
    code = "from studio_gen import param\nPARAMS = {'r': param(5, 1, 9, 'reach')}\ndef build(p, b): pass"
    for given, says in (
        ({"r": 10}, "from 1 to 9"),
        ({"r": 2.5}, "whole number"),
        ({"q": 1}, "no parameter called q"),
    ):
        with pytest.raises(GeneratorError, match=says) as caught:
            run(code, given)
        assert caught.value.kind == "params"
    with pytest.raises(GeneratorError, match="plain JSON"):
        run(code, {"r": float("nan")})


def test_same_result_every_time():
    code = (
        "import random, numpy as np\n"
        "def build(p, b):\n"
        "    for x, word in enumerate({'ash', 'birch', 'oak', 'elm'}): b.set((x, 0, 0), '@' + word.upper())\n"
        "    b.set((0, random.randrange(9**5) % 999, 0), '@R')\n"
        "    b.set((0, 0, int(np.random.default_rng().integers(999))), '@N')\n"
    )
    a, b = run(code, {}), run(code, {})
    assert a.values == b.values and np.array_equal(a.pos, b.pos) and np.array_equal(a.idx, b.idx)


def test_many_at_once():
    code = "def build(p, b): b.set((0, 0, 0), '@A')"
    done = []
    threads = [threading.Thread(target=lambda: done.append(run(code, {}).values)) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert done == [["@A"]] * 6
