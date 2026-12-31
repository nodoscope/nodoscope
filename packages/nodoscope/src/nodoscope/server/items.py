"""What a run, or a look at the cache, knows about one item. For the previews on all nodes at once."""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Collection, Sequence
from functools import cached_property
from typing import NamedTuple

from nodoscope.contracts import Artifact, Item, Workflow
from nodoscope.contracts.api import ItemList, ItemResult, ItemView, OlderResult, ResultItem, Said
from nodoscope.engine import Run
from nodoscope.engine.graph import is_one_of
from nodoscope.engine.results import plain_flow
from nodoscope.engine.scheduler import Node, Task

GOOD = ("done", "cached")
MOST_PIECES = 100  # of one item that are sent at once
ITEM = "item"  # the column that says which item a row is about

type Outputs = dict[str, dict[str, Item]]


class Together(NamedTuple):
    """What a result was made from that isn't about one of several items."""

    count: int  # of the items, directly or through the nodes before
    names: frozenset[str]  # of those that the node got a result for, so a table can have rows for each


class Older(NamedTuple):
    """What a node had made of an item before the last changes. It keeps nothing else of that time in memory."""

    flow: Workflow
    outputs: Outputs
    together: Together | None


class Results:
    """What a page can ask for: a run, or what a check found in the cache."""

    def __init__(self, run: Run, client: str = "", after: Sequence[Results] = ()) -> None:
        self.run, self.client = run, client
        #: By node and item, for what has no result now.
        self.older: dict[tuple[str, str], Older] = {}
        before = [(each, each.together()) for each in after]
        for name, node in run.nodes.items() if after else ():
            same = [(each, together.get(name)) for each, together in before if each.has(node)]
            for task in node.tasks.values():
                if task.state not in GOOD:
                    olders = (each.last(name, task.name, together) for each, together in same)
                    found = next(filter(None, olders), None)
                    if found:
                        self.older[name, task.name] = found

    @cached_property
    def flow(self) -> Workflow:
        """As others may see it."""
        return plain_flow(self.run)

    def has(self, node: Node) -> bool:
        """Under the same name, there may be another node by now."""
        mine = self.run.nodes.get(node.name)
        return mine is not None and mine.step.info.id == node.step.info.id

    def together(self) -> dict[str, Together]:
        """For the nodes whose results aren't about one of several items: a map of all photos, for example."""
        found: dict[str, Together] = {}
        for name, node in self.run.nodes.items():  # in the order in which they run
            tasks = list(node.tasks.values())
            counts, names = [0], set[str]()
            for value in list(tasks[0].inputs.values()) if len(tasks) == 1 else ():
                makers = value if isinstance(value, list) else [value] if value else []
                if isinstance(value, list):
                    counts.append(len(value))
                    names.update(item for _, item in value if len(value) > 1)
                if len(makers) == 1 and (before := found.get(makers[0][0].node.name)):
                    counts.append(before.count)
            if max(counts):
                found[name] = Together(max(counts), frozenset(names))
        return found

    def last(self, node: str, item: str, together: Together | None) -> Older | None:
        """The newest result that the page has seen."""
        task = self.run.nodes[node].tasks.get(item)
        if task and task.state in GOOD:
            return Older(self.flow, task.outputs, together)
        return self.older.get((node, item))

    def find(self, node: str, artifact: str) -> tuple[Item, Workflow] | None:
        """One of the files that a node made, and the workflow that made it."""
        tasks = list(self.run.nodes[node].tasks.values()) if node in self.run.nodes else []
        made = [(task.outputs, None) for task in tasks]
        made += [(older.outputs, older.flow) for (name, _), older in self.older.items() if name == node]
        for outputs, flow in made:
            for items in list(outputs.values()):
                for item in list(items.values()):
                    if item.artifact.id == artifact:
                        return item, flow or self.flow
        return None


class Shelf:
    """Where each artifact is that a page has heard of. Pages know only the id, so they can't ask for other files."""

    def __init__(self, most: int = 50_000) -> None:
        self._most, self._lock = most, threading.Lock()
        self._artifacts: OrderedDict[str, Artifact] = OrderedDict()

    def put(self, artifact: Artifact) -> str:
        with self._lock:
            self._artifacts[artifact.id] = artifact
            self._artifacts.move_to_end(artifact.id)
            if len(self._artifacts) > self._most:
                self._artifacts.popitem(last=False)
        return artifact.id

    def get(self, name: str) -> Artifact | None:
        with self._lock:
            return self._artifacts.get(name)


def view_item(results: Results, key: str | None, shelf: Shelf) -> ItemView:
    """The first item, if no node has the one that was asked for. That happens after the user chose other files."""
    run = results.run
    several = run.checked.several.union(
        *(names for node in list(run.nodes.values()) if len(names := names_of(node)) > 1)
    )
    if key is None or not _about(several, key):
        key = first_item(run, several)
    nodes, together = {}, results.together()
    for name, node in list(run.nodes.items()):
        task = find_task(node, key, several)
        if task is not None:
            nodes[name] = _result(task, together.get(name), results.older.get((name, task.name)), key, shelf)
    return ItemView(key=key, nodes=nodes)


def list_items(run: Run, node: Node) -> ItemList:
    """Whoever looks at an image wants to know of a warning about it from any node."""
    names, tasks = names_of(node), node.tasks
    warnings: dict[str, list[str]] = {name: [] for name in names}
    for name, each in list(run.nodes.items()):
        for task in list(each.tasks.values()):
            if task.name in warnings and task.state in GOOD and task.warns:
                warnings[task.name].append(name)
    return ItemList(
        keys=names,
        states=[tasks[name if name in tasks else next(iter(tasks))].state for name in names],
        warnings={item: nodes for item, nodes in warnings.items() if nodes},
    )


def names_of(node: Node) -> list[str]:
    """The items that one can go through at this node. If it runs only once, it may still make several."""
    names = list(node.tasks)
    made = next(iter(list(node.tasks[names[0]].outputs.values())), {}) if len(names) == 1 else {}
    return list(made) if len(made) > 1 else names


def first_item(run: Run, several: Collection[str]) -> str:
    """The first that all nodes know, if there is one. For example, only some images may have outlines drawn by hand."""
    nodes = [(node, names) for node in list(run.nodes.values()) if (names := names_of(node))]
    lists = [names for node, names in nodes if len(names) > 1 or (names[0] in several and not node.step.for_all)]
    if not lists:
        return nodes[0][1][0] if nodes else ""
    known = set(lists[0]).intersection(*lists)
    return next((name for name in lists[0] if name in known), lists[0][0])


def find_task(node: Node, key: str, several: Collection[str]) -> Task | None:
    """Of the item. The only one belongs to all items, unless it is one of several itself."""
    names = list(node.tasks)
    found = _about(names, key)
    if not found and len(names) == 1 and (node.step.for_all or not is_one_of(names[0], several)):
        found = names
    return node.tasks[found[0]] if found else None


def _about(names: Collection[str], key: str) -> list[str]:
    """The item itself, the pieces of it, or the whole that it is a piece of."""
    if key in names:
        return [key]
    pieces = [name for name in names if name.startswith(f"{key}/")]
    if pieces:
        return pieces
    whole = key.rpartition("/")[0]
    while whole and whole not in names:
        whole = whole.rpartition("/")[0]
    return [whole] if whole else []


def _result(task: Task, together: Together | None, older: Older | None, key: str, shelf: Shelf) -> ItemResult:
    def sent(outputs: Outputs, together: Together | None) -> dict[str, list[ResultItem]]:
        found = {}
        for port, items in list(outputs.items()):
            names = _about(list(items), key)
            if not names and not (together and together.names.issuperset(items)):  # otherwise, it is about other items
                found[port] = [_sent(item, shelf, together) for item in list(items.values())[:MOST_PIECES]]
            else:
                found[port] = [_sent(items[name], shelf) for name in names[:MOST_PIECES]]
        return found

    return ItemResult(
        key=task.name,
        state=task.state,
        message=task.message,
        hint=task.hint,
        log=task.log,
        because=task.because and task.because.node.name,
        said=[Said(level=level, text=text) for level, text in list(task.said)],
        outputs=sent(task.outputs, together),
        older=older and OlderResult(outputs=sent(older.outputs, older.together)),
    )


def _sent(item: Item, shelf: Shelf, together: Together | None = None) -> ResultItem:
    artifact = item.artifact
    columns = artifact.rows.columns if artifact.type == "Table" and artifact.rows else []
    if together and together.names and any(column.name == ITEM for column in columns):
        together = None  # each of its rows is about one of them
    return ResultItem(
        key=item.key,
        id=shelf.put(artifact),
        type=artifact.type,
        name=artifact.name,
        raster=artifact.raster,
        rows=artifact.rows,
        together=together and together.count,
    )
