"""What a node says about itself, as lines for `nodoscope nodes` and for assistants. The editor has its own way."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from nodoscope.contracts import NodeInfo, Param
from nodoscope.engine.story import UNITS, reference, split

HEADING = "bold"


def short(info: NodeInfo) -> str:
    """Its first sentence, for a list."""
    text = " ".join(info.help.split("\n\n")[0].split())
    first = re.match(r".+?[.?](?= |$)", text)
    return first[0] if first else text


def explain(info: NodeInfo, models: str, *, cite: bool = True) -> Iterator[tuple[str, str]]:
    """Lines and their style. `models`: which ones there are, or how to find out."""
    yield f"{info.name}, {info.id} {info.version}\n", HEADING
    yield info.help, ""
    if info.inputs:
        yield "\nInputs", HEADING
    for port in info.inputs:
        kind = (
            f"{port.type}, {'any number of wires' if port.several else 'all images at once'}" if port.all else port.type
        )
        files = f"files: {' '.join(port.picker.endings)}" if port.picker else ""
        yield from _entry(
            f"{port.name}: {kind}", "optional" if port.optional else "", files, models if port.models else "",
            text=port.help,
        )  # fmt: skip
    if info.params:
        yield "\nSettings", HEADING
    for param in info.params:
        options = " | ".join(choice.value for choice in param.choices)
        yield from _entry(f"{param.name} = {usual(param)}", limits(param), options, text=param.help)
    yield "\nOutputs", HEADING
    for output in info.outputs:
        yield from _entry(
            f"{output.name}: {output.type}", "several for each image" if output.expands else "", text=output.help
        )
    if info.cite and cite:
        yield "\nPlease cite", HEADING
    for entry in info.cite if cite else ():
        when, source = split(entry)
        found = reference(source)
        yield from _entry(
            found.text or found.link, f"for {when}" if when else "", text=found.link if found.text else ""
        )


def _entry(first: str, *more: str, text: str = "") -> Iterator[tuple[str, str]]:
    yield f"  {first}{'  (' + ', '.join(filter(None, more)) + ')' if any(more) else ''}", ""
    if text:
        yield f"      {' '.join(text.split())}", ""


def usual(param: Param) -> str:
    """The value that counts as long as nobody sets another one."""
    unit = UNITS.get(param.unit, param.unit)
    if param.default is None:
        return ("not set" if param.optional else "has to be set") + (f", in {unit}" if unit else "")
    return written(param.default) + (f" {unit}" if unit else "")


def limits(param: Param) -> str:
    return " ".join(
        f"{word} {limit:g}" for word, limit in (("from", param.min), ("to", param.max)) if limit is not None
    )


def written(value: Any) -> str:
    """A setting for people."""
    if value is None:
        return "not set"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list | tuple):
        return ", ".join(map(written, value))
    return f"{value:g}" if isinstance(value, float) else str(value)
