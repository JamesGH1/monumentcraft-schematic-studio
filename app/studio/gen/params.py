"""The numbers and switches a generator can be asked for, and checking what comes in."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Param:
    """One declared parameter. Make it with `param`, `choice` or `flag`."""

    kind: str
    default: Any
    help: str
    low: float | None = None
    high: float | None = None
    options: tuple[str, ...] | None = None

    def check(self, name: str, value: Any) -> Any:
        """`value` in this parameter's own type. Raises ValueError saying what would be right."""
        if self.kind == "flag":
            if not isinstance(value, bool):
                raise ValueError(f"parameter {name} is true or false, not {value!r}")
            return value
        if self.kind == "choice":
            if value not in self.options:
                raise ValueError(f"parameter {name} is one of {', '.join(self.options)}, not {value!r}")
            return value
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError(f"parameter {name} is a number, not {value!r}")
        if not self.low <= value <= self.high:
            raise ValueError(f"parameter {name} goes from {self.low} to {self.high}, not {value}")
        if self.kind == "whole":
            if value != int(value):
                raise ValueError(f"parameter {name} is a whole number, not {value}")
            return int(value)
        return float(value)

    def describe(self) -> dict[str, Any]:
        shown = {"kind": self.kind, "default": self.default, "help": self.help}
        if self.options:
            shown["options"] = list(self.options)
        elif self.kind != "flag":
            shown |= {"low": self.low, "high": self.high}
        return shown


def param(default: float, low: float, high: float, help: str) -> Param:
    """A number from `low` to `high`. A whole-number default makes it a whole-number parameter;
    write 4.0 for one that may have decimals."""
    made = Param("whole" if isinstance(default, int) else "number", default, help, low, high)
    made.check("default", default)
    return made


def choice(default: str, options: Sequence[str], help: str) -> Param:
    """One of a few words."""
    made = Param("choice", default, help, options=tuple(options))
    made.check("default", default)
    return made


def flag(default: bool, help: str) -> Param:
    """Yes or no."""
    return Param("flag", default, help)


class Params:
    """The values for one run, read as `p.radius`."""

    def __init__(self, values: Mapping[str, Any]):
        self.__dict__.update(values)

    def __getattr__(self, name: str) -> Any:
        raise AttributeError(
            f"no parameter {name!r} in PARAMS; there are: {', '.join(self.__dict__) or 'none'}"
        )


def resolve(declared: Mapping[str, Param], given: Mapping[str, Any]) -> Params:
    """Defaults, overlaid with the checked values of `given`."""
    unknown = sorted(given.keys() - declared.keys())
    if unknown:
        raise ValueError(
            f"no parameter called {', '.join(unknown)}; there are: {', '.join(declared) or 'none'}"
        )
    return Params({n: p.check(n, given[n]) if n in given else p.default for n, p in declared.items()})
