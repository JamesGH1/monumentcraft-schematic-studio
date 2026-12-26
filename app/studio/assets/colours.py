"""Colours the game mixes in from the biome or the block's state. The biome here is always plains."""

from __future__ import annotations

GRASS = 0x91BD59
FOLIAGE = 0x77AB2F
DRY_FOLIAGE = 0xA37546
WATER = 0x3F76E4
SPRUCE, BIRCH, LILY_PAD, GROWN_STEM = 0x619961, 0x80A755, 0x208030, 0xE0C71C

DYES = {
    "white": 0xF9FFFE,
    "orange": 0xF9801D,
    "magenta": 0xC74EBD,
    "light_blue": 0x3AB3DA,
    "yellow": 0xFED83D,
    "lime": 0x80C71F,
    "pink": 0xF38BAA,
    "gray": 0x474F52,
    "light_gray": 0x9D9D97,
    "cyan": 0x169C9C,
    "purple": 0x8932B8,
    "blue": 0x3C44AA,
    "brown": 0x835432,
    "green": 0x5E7C16,
    "red": 0xB02E26,
    "black": 0x1D1D21,
}

_FIXED = {
    **dict.fromkeys(
        (
            "grass_block",
            "short_grass",
            "tall_grass",
            "fern",
            "large_fern",
            "potted_fern",
            "bush",
            "sugar_cane",
        ),
        (GRASS,),
    ),
    **dict.fromkeys(("pink_petals", "wildflowers"), (0xFFFFFF, GRASS)),
    **dict.fromkeys(
        ("oak_leaves", "jungle_leaves", "acacia_leaves", "dark_oak_leaves", "mangrove_leaves", "vine"),
        (FOLIAGE,),
    ),
    **dict.fromkeys(("water", "bubble_column", "water_cauldron"), (WATER,)),
    **dict.fromkeys(("attached_melon_stem", "attached_pumpkin_stem"), (GROWN_STEM,)),
    "spruce_leaves": (SPRUCE,),
    "birch_leaves": (BIRCH,),
    "leaf_litter": (DRY_FOLIAGE,),
    "lily_pad": (LILY_PAD,),
}


def _redstone(power: int) -> int:
    p = power / 15
    red = p * 0.6 + (0.4 if p else 0.3)
    green, blue = max(0.0, p * p * 0.7 - 0.5), max(0.0, p * p * 0.6 - 0.7)
    return int(red * 255) << 16 | int(green * 255) << 8 | int(blue * 255)


def tints(block: str, props: dict[str, str]) -> tuple[int, ...]:
    """The colours a block's `tintindex` numbers stand for."""
    if block == "redstone_wire":
        return (_redstone(int(props["power"])),)
    if block in ("melon_stem", "pumpkin_stem"):
        age = int(props["age"])
        return (age * 32 << 16 | (255 - age * 8) << 8 | age * 4,)
    if block.endswith("banner"):
        return (DYES[block.removesuffix("_banner").removesuffix("_wall")],)
    return _FIXED.get(block, ())
