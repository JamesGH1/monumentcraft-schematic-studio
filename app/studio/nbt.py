"""Minecraft's NBT files (gzip, big-endian), read and written without losing a type.

Numbers come as Byte, Short, Int, Long, Float and Double, text as str, compounds as dict, lists as List,
arrays as numpy int8, int32 and int64. Reading is bounded: a hostile file cannot take more memory than the
limits below allow, and everything wrong with a file raises NbtError.
"""

from __future__ import annotations

import gzip
import struct
import zlib
from collections.abc import Iterable
from typing import Any

import numpy as np

MAX_BYTES = 256 * 1024 * 1024
MAX_TAGS = 2_000_000
MAX_DEPTH = 128


class NbtError(ValueError):
    """The data is damaged, over a limit, or cannot be written as NBT."""


class Byte(int):
    __slots__ = ()


class Short(int):
    __slots__ = ()


class Int(int):
    __slots__ = ()


class Long(int):
    __slots__ = ()


class Float(float):
    __slots__ = ()


class Double(float):
    __slots__ = ()


class List(list):
    """A list of one type of tag. `tag` is that type's number; it only matters for an empty list."""

    __slots__ = ("tag",)

    def __init__(self, items: Iterable[Any] = (), tag: int = 0):
        super().__init__(items)
        self.tag = tag


Compound = dict[str, Any]

_END, _STRING, _LIST, _COMPOUND = 0, 8, 9, 10
_NUMBERS = {
    1: (Byte, struct.Struct(">b")),
    2: (Short, struct.Struct(">h")),
    3: (Int, struct.Struct(">i")),
    4: (Long, struct.Struct(">q")),
    5: (Float, struct.Struct(">f")),
    6: (Double, struct.Struct(">d")),
}
_ARRAYS = {7: np.dtype(">i1"), 11: np.dtype(">i4"), 12: np.dtype(">i8")}
_TAG_OF_NUMBER = {kind: tag for tag, (kind, _) in _NUMBERS.items()}
_TAG_OF_ARRAY = {dtype.newbyteorder("="): tag for tag, dtype in _ARRAYS.items()}
_LENGTH = struct.Struct(">i")
_SHORT_LENGTH = struct.Struct(">H")


def load(data: bytes) -> Compound:
    """The root compound of a gzipped NBT file. (The root's own name, always empty in practice, is dropped.)"""
    reader = _Reader(_unzip(data))
    if reader.byte() != _COMPOUND:
        raise NbtError("the file does not start with a compound")
    reader.text()
    root = reader.value(_COMPOUND, 0)
    if reader.at != len(reader.data):
        raise NbtError("there is something after the end of the data")
    return root


def dump(root: Compound) -> bytes:
    """A gzipped NBT file. The same content always gives the same bytes."""
    return gzip.compress(encode(root), 6, mtime=0)


def encode(root: Compound) -> bytes:
    """The NBT itself, before gzip."""
    out = bytearray((_COMPOUND, 0, 0))
    _write(out, _COMPOUND, root, 0)
    return bytes(out)


def _unzip(data: bytes) -> bytes:
    stream = zlib.decompressobj(wbits=31)
    try:
        out = stream.decompress(data, MAX_BYTES + 1)
    except zlib.error as error:
        raise NbtError(f"not a gzip file, or a damaged one ({error})") from None
    if len(out) > MAX_BYTES:
        raise NbtError(f"unpacks to more than {MAX_BYTES >> 20} MB")
    if not stream.eof:
        raise NbtError("the file is cut short")
    return out


class _Reader:
    def __init__(self, data: bytes):
        self.data, self.at, self.tags_left = data, 0, MAX_TAGS

    def take(self, count: int) -> int:
        """Move past `count` bytes and say where they start."""
        start = self.at
        if count < 0 or start + count > len(self.data):
            raise NbtError("the data is cut short, or a length in it is wrong")
        self.at = start + count
        return start

    def byte(self) -> int:
        return self.data[self.take(1)]

    def length(self) -> int:
        return _LENGTH.unpack_from(self.data, self.take(4))[0]

    def text(self) -> str:
        size = _SHORT_LENGTH.unpack_from(self.data, self.take(2))[0]
        start = self.take(size)
        return _decode_text(self.data[start : start + size])

    def count_tags(self, count: int) -> None:
        self.tags_left -= count
        if self.tags_left < 0:
            raise NbtError(f"more than {MAX_TAGS:,} tags")

    def value(self, tag: int, depth: int) -> Any:
        if depth > MAX_DEPTH:
            raise NbtError(f"nested deeper than {MAX_DEPTH} levels")
        if tag in _NUMBERS:
            kind, form = _NUMBERS[tag]
            return kind(form.unpack_from(self.data, self.take(form.size))[0])
        if tag == _STRING:
            return self.text()
        if tag in _ARRAYS:
            dtype = _ARRAYS[tag]
            count = self.length()
            start = self.take(count * dtype.itemsize)
            return np.frombuffer(self.data, dtype, count, start).astype(dtype.newbyteorder("="))
        if tag == _COMPOUND:
            out: Compound = {}
            while (child := self.byte()) != _END:
                self.count_tags(1)
                name = self.text()
                out[name] = self.value(child, depth + 1)
            return out
        if tag == _LIST:
            child, count = self.byte(), max(self.length(), 0)
            if count and child == _END:
                raise NbtError("a list with items of no type")
            self.count_tags(count)
            return List((self.value(child, depth + 1) for _ in range(count)), child)
        raise NbtError(f"there is no tag type {tag}")


def _tag_of(value: Any) -> int:
    if isinstance(value, str):
        return _STRING
    if isinstance(value, dict):
        return _COMPOUND
    if isinstance(value, List):
        return _LIST
    tag = _TAG_OF_ARRAY.get(value.dtype) if isinstance(value, np.ndarray) else _TAG_OF_NUMBER.get(type(value))
    if tag is None:
        raise NbtError(f"{type(value).__name__} has no NBT type; use Int, Double, List, … from this module")
    return tag


def _write(out: bytearray, tag: int, value: Any, depth: int) -> None:
    if depth > MAX_DEPTH:
        raise NbtError(f"nested deeper than {MAX_DEPTH} levels")
    if tag in _NUMBERS:
        try:
            out += _NUMBERS[tag][1].pack(value)
        except struct.error, OverflowError:
            raise NbtError(f"{value} does not fit in a {type(value).__name__}") from None
    elif tag == _STRING:
        _write_text(out, value)
    elif tag in _ARRAYS:
        out += _LENGTH.pack(len(value))
        out += value.astype(_ARRAYS[tag]).tobytes()
    elif tag == _COMPOUND:
        for name, child in value.items():
            child_tag = _tag_of(child)
            out.append(child_tag)
            _write_text(out, name)
            _write(out, child_tag, child, depth + 1)
        out.append(_END)
    else:
        tags = {_tag_of(item) for item in value} or {value.tag}
        if len(tags) > 1:
            raise NbtError("a list can only hold one type of tag")
        child_tag = tags.pop()
        out.append(child_tag)
        out += _LENGTH.pack(len(value))
        for item in value:
            _write(out, child_tag, item, depth + 1)


# Java writes text in its own UTF-8: a zero as two bytes, and characters past U+FFFF as two surrogates.


def _decode_text(raw: bytes) -> str:
    if raw.isascii():
        return raw.decode()
    try:
        text = raw.replace(b"\xc0\x80", b"\0").decode("utf-8", "surrogatepass")
    except UnicodeDecodeError:
        raise NbtError("a text in the file is not valid") from None
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "surrogatepass")


def _write_text(out: bytearray, text: str) -> None:
    units = "".join(
        c if c <= "￿" else chr(0xD7C0 + (ord(c) >> 10)) + chr(0xDC00 + (ord(c) & 0x3FF)) for c in text
    )
    raw = units.encode("utf-8", "surrogatepass").replace(b"\0", b"\xc0\x80")
    if len(raw) > 0xFFFF:
        raise NbtError("a text longer than 65535 bytes")
    out += _SHORT_LENGTH.pack(len(raw))
    out += raw
