import numpy as np
import pytest

from studio.grid import SectionMap, Table, by_section


@pytest.fixture
def scattered():
    rng = np.random.default_rng(7)
    pos = np.unique(rng.integers(-60, 90, (5000, 3)), axis=0).astype(np.int32)
    return pos, rng.integers(1, 500, len(pos)).astype(np.uint16)


def test_table_ids_are_stable():
    table = Table()
    a = table.id("minecraft:stone")
    assert (table.id("minecraft:dirt"), table.id("minecraft:stone"), table[0]) == (a + 1, a, "minecraft:air")


def test_cells_round_trip(scattered):
    pos, ids = scattered
    grid = SectionMap()
    grid.set_many(pos, ids)
    back, back_ids = grid.cells()
    order, back_order = np.lexsort(pos.T), np.lexsort(back.T)
    assert np.array_equal(pos[order], back[back_order]) and np.array_equal(ids[order], back_ids[back_order])
    assert np.array_equal(grid.get_many(pos), ids)
    assert grid.count() == len(pos) == sum(grid.counts().values())
    assert all(grid.get(*map(int, p)) == i for p, i in zip(pos[:50], ids[:50], strict=True))


def test_dense_round_trip_and_box(scattered):
    pos, ids = scattered
    grid = SectionMap()
    grid.set_many(pos, ids)
    box = grid.box()
    assert box == (*pos.min(axis=0), *pos.max(axis=0))
    dense = grid.dense(box[:3], box[3:])
    assert SectionMap.from_dense(dense, box[:3]) == grid
    p = pos[0] - box[:3]
    assert dense[p[1], p[2], p[0]] == ids[0]


def test_last_write_wins_and_empty_sections_disappear():
    grid = SectionMap()
    twice = np.array([[1, 2, 3], [1, 2, 3]], np.int32)
    grid.set_many(twice, np.array([4, 5], np.uint16))
    assert grid.get(1, 2, 3) == 5
    grid.set_many(twice, 0)
    assert len(grid) == 0 and grid.box() is None


def test_copies_do_not_share_writes(scattered):
    pos, ids = scattered
    grid = SectionMap()
    grid.set_many(pos, ids)
    snapshot = grid.copy()
    grid.set_many(pos[:10], 0)
    assert np.array_equal(snapshot.get_many(pos), ids)
    with pytest.raises(ValueError):
        next(iter(snapshot.sections.values()))[0] = 1


def test_by_section_keeps_order_and_handles_nothing():
    assert list(by_section(np.zeros((0, 3), np.int32))) == []
    pos = np.array([[0, 0, 0], [-1, 0, 0], [1, 0, 0]], np.int32)
    assert {k: rows.tolist() for k, rows in by_section(pos)} == {(0, 0, 0): [0, 2], (-1, 0, 0): [1]}
