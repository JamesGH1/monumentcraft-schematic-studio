import io

import numpy as np
import pytest
from PIL import Image

from studio import cli, config, drawing, render, views
from studio.grid import SectionMap, Table

RED, BLUE, LIME, GREY = (f"minecraft:{c}_concrete" for c in ("red", "blue", "lime", "gray"))


def build(*boxes) -> tuple[SectionMap, Table]:
    table, grid = Table(), SectionMap()
    for x0, y0, z0, x1, y1, z1, state in boxes:
        shape = (y1 - y0 + 1, z1 - z0 + 1, x1 - x0 + 1)
        cells = np.argwhere(np.ones(shape))[:, [2, 0, 1]] + (x0, y0, z0)
        grid.set_many(cells.astype(np.int32), table.id(state))
    return grid, table


def picture(png: bytes) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(png)).convert("RGB")).astype(int)


def centre(image: np.ndarray, colour: str) -> tuple[float, float]:
    """Where the red, green or blue parts of a picture are, as fractions of it (x, y)."""
    channel = ["red", "green", "blue"].index(colour)
    others = np.delete(image, channel, axis=2).max(axis=2)
    y, x = np.nonzero(image[..., channel] > others + 40)
    return x.mean() / image.shape[1], y.mean() / image.shape[0]


@pytest.fixture(params=["gpu", "flat"])
def way(request, monkeypatch):
    """Both ways of drawing must agree about where things are."""
    if request.param == "flat":

        def broken(*_):
            raise OSError("switched off")

        monkeypatch.setattr(drawing.GPU, "ask", broken)
    else:
        monkeypatch.delattr(render, "flat_picture")  # no quiet falling back
    return request.param


def test_views_are_named_or_refused():
    assert views.parse_view("Slice  Y=-12").cut == (1, -12)
    assert views.parse_view("iso") == views.parse_view("iso se")
    for wrong in ("iso up", "slice y", "front", ""):
        with pytest.raises(ValueError, match="use one of"):
            views.parse_view(wrong)


def test_buried_blocks_are_left_out():
    grid, _ = build((-5, 3, 11, 14, 22, 30, GREY))
    solid = np.array([False, True])
    scene = drawing.scene_of(grid, solid)
    assert len(scene.positions) == 20**3 - 18**3
    assert scene.positions.min(axis=0).tolist() == [-5, 3, 11]
    corner = (scene.positions == (-5, 3, 11)).all(axis=1)
    assert scene.covered[corner].tolist() == [0b101010]  # up, south and east
    assert len(drawing.scene_of(grid, np.array([False, False])).positions) == 20**3


@pytest.mark.jar
class TestSheets:
    # red in the west, blue in the east, lime on top in the south, on a grey floor
    SCENE = (
        (0, 0, 0, 19, 0, 9, GREY),
        (0, 1, 4, 0, 1, 5, RED),
        (19, 1, 4, 19, 1, 5, BLUE),
        (9, 1, 9, 10, 1, 9, LIME),
    )

    def test_directions(self, way):
        grid, table = build(*self.SCENE)

        def where(view, colour):
            return centre(picture(render.sheet(grid, table, [view], 700)), colour)

        assert where("south", "red")[0] < 0.2 and where("south", "blue")[0] > 0.6
        assert where("north", "red")[0] > 0.6 and where("north", "blue")[0] < 0.2
        assert where("top", "red")[0] < 0.2 and where("top", "blue")[0] > 0.6
        assert where("top", "green")[1] > where("top", "red")[1]  # south is down
        assert where("iso", "blue")[0] > where("iso", "green")[0] > where("iso", "red")[0]
        assert where("iso nw", "red")[0] > where("iso nw", "blue")[0]

    def test_the_build_fills_its_tile_exactly(self, way):
        grid, table = build((3, -7, 40, 34, 0, 47, RED))
        png = render.sheet(grid, table, ["south"], 800)
        image = picture(png)
        tile = views.best_layout([views.parse_view("south")], grid.box(), 800)[0]
        assert tile.width == pytest.approx(tile.height * 4, abs=2)
        inside = image[tile.top : tile.top + tile.height, tile.left : tile.left + tile.width]
        red = inside[..., 0] > inside[..., 2] + 40
        assert red[2:-2, 2:-2].all()
        assert image.shape[0] <= 800 and image.shape[1] <= 800
        assert len(Image.open(io.BytesIO(png)).getcolors()) <= 256

    def test_a_slice_opens_the_inside(self, way):
        grid, table = build((0, 0, 0, 9, 9, 9, GREY), (3, 3, 3, 6, 6, 6, RED))
        for view in ("slice y=5", "slice x=5", "slice z=5"):
            centre(picture(render.sheet(grid, table, [view], 400)), "red")
        with pytest.raises(ValueError, match="outside"):
            render.sheet(grid, table, ["slice y=12"], 400)
        assert not (np.ptp(picture(render.sheet(grid, table, ["top"], 400)), axis=2) > 60).any()

    def test_what_changed_is_coloured(self, way):
        before, table = build((0, 0, 0, 9, 0, 9, GREY), (0, 1, 0, 0, 1, 9, GREY))
        after = before.copy()
        after.set_many(np.array([(0, 1, z) for z in range(10)], np.int32), 0)
        after.set_many(np.array([(9, 1, z) for z in range(10)], np.int32), table.id(GREY))
        image = picture(render.diff_sheet(before, after, ["top"], 500))
        assert centre(image, "green")[0] > 0.5 > centre(image, "red")[0]
        his = np.array([(0, 1, z) for z in range(5)], np.int32)
        assert render._changes(before, after, his)[1] == [10, 5, 0, 5]
        image = picture(render.diff_sheet(before, after, ["top"], 500, None, his))
        yellow = (image[..., :2].min(axis=2) > image[..., 2] + 90).nonzero()
        assert (
            yellow[1].mean() / image.shape[1] < 0.5
            and yellow[0].mean() < centre(image, "red")[1] * image.shape[0]
        )
        with pytest.raises(ValueError, match="no block looks different"):
            render.diff_sheet(before, before.copy(), ["top"])

    def test_a_block_of_a_mod_is_drawn(self, way):
        grid, table = build((0, 0, 0, 9, 9, 9, GREY), (0, 10, 0, 9, 10, 9, "mod:lamp[lit=true]"))
        rows = picture(render.sheet(grid, table, ["south"], 400))[30:, 20]
        assert (np.ptp(rows[:5], axis=1) > 20).all()  # the lamp is there, in a colour

    def test_a_change_deep_inside_a_solid_build_shows(self, way):
        before, _ = build((0, 0, 0, 19, 19, 19, GREY), (0, 0, 20, 9, 19, 29, GREY))
        after = before.copy()
        after.set_many(np.argwhere(np.ones((3, 3, 3))).astype(np.int32) + np.array((12, 8, 8)), 0)
        kinds, _ = render._changes(before, after, np.zeros((0, 3), np.int32))
        assert (render._diff_scene(kinds).ids == render.REMOVED).sum() == 3**3 - 1
        assert len(render._diff_scene(kinds).ids) < 3000  # and not the thousands of blocks around it
        image = picture(render.diff_sheet(before, after, ["south"], 500, before.box()))
        assert centre(image, "red")[0] == pytest.approx(0.65, abs=0.15)
        near, far = image[100, 60], image[100, 380]
        assert way == "gpu" or near.sum() > far.sum() + 30  # what is unchanged keeps its shape

    def test_limits(self, way):
        grid, table = build((0, 0, 0, 299, 3, 299, GREY))
        image = picture(render.sheet(grid, table, ["iso", "iso nw", "top", "north", "east"], 5000))
        assert max(image.shape) <= render.MAX_PIXELS
        with pytest.raises(ValueError, match="don't fit"):
            render.sheet(grid, table, ["iso"] * 200, 300)
        with pytest.raises(ValueError, match="no blocks"):
            render.sheet(SectionMap(), table, ["iso"])


@pytest.mark.jar
def test_too_much_for_the_gpu_is_drawn_flat(monkeypatch):
    monkeypatch.setattr(render, "MAX_FACES", 50)
    monkeypatch.setattr(drawing.GPU, "ask", lambda *_: pytest.fail("asked the GPU"))
    chest = "minecraft:chest[facing=south,type=single,waterlogged=false]"
    grid, table = build((0, 0, 0, 5, 5, 5, chest))
    image = picture(render.sheet(grid, table, ["south"], 300))
    red, green, blue = image[60, 60]
    assert red > green > blue  # brown, and not the colours of what shares the chest's texture layers


@pytest.mark.jar
def test_a_drawing_process_that_dies_costs_only_the_textures(monkeypatch, tmp_path):
    gpu = drawing.Gpu()
    monkeypatch.setattr(drawing, "GPU", gpu)
    monkeypatch.setattr(config, "JAR", tmp_path / "gone.jar")
    grid, table = build((0, 0, 0, 5, 5, 5, RED))
    image = picture(render.sheet(grid, table, ["iso"], 300))
    assert centre(image, "red")
    with pytest.raises(OSError, match="stopped"):
        gpu.ask({"scenes": [], "shots": []}, [])
    assert gpu._process is None


@pytest.mark.jar
def test_an_eye_view_stands_where_it_is_told_and_near_things_are_bigger(monkeypatch):
    # looking north from z=20 along a corridor: red near on the left, blue far on the right
    grid, table = build(
        (-3, 0, 15, -3, 0, 15, RED), (3, 0, -9, 3, 0, -9, BLUE), (0, -9, -40, 0, -9, 60, GREY)
    )
    image = picture(render.sheet(grid, table, ["eye 0 0 20 to 0 0 -5"], 800))
    red, blue = centre(image, "red"), centre(image, "blue")
    assert red[0] < 0.4 and blue[0] == pytest.approx(
        0.5 + 3 / 28.5 * image.shape[0] / image.shape[1] * 0.65, abs=0.04
    )
    assert np.count_nonzero(image[..., 0] > image[..., 2] + 40) > 10 * np.count_nonzero(
        image[..., 2] > image[..., 0] + 40
    )
    with pytest.raises(ValueError, match="inside a block"):
        render.sheet(grid, table, ["eye -3 0 15 to 0 0 0"], 800)
    monkeypatch.setattr(render, "MAX_FACES", 1)
    with pytest.raises(ValueError, match="smaller box"):
        render.sheet(grid, table, ["eye 0 0 20 to 0 0 -5"], 800)


@pytest.mark.jar
def test_the_check_command_speaks_the_drawing_process_s_language():
    assert "textures" in cli._render()
