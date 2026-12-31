"""Real worker processes, and everything that a bad node can do to them."""

from __future__ import annotations

import itertools
import json
import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from queue import SimpleQueue

import psutil
import pytest

from nodoscope.contracts.messages import Cancel, Ready, Stop
from nodoscope.engine import Engine, Pack
from nodoscope.engine.packs import versions
from nodoscope.engine.workers import Gone, Pool, Worker

from .tools import FIXTURES, LocalWorker, events, execute, flow, numbers, pack, states, values

LOAD = ("fake_pack.load", {"file": "in"})
# Tests of a group run in one process, because every process has to start its own workers.
shared, alone = pytest.mark.xdist_group("shared-workers"), pytest.mark.xdist_group("own-workers")


@pytest.fixture
def short_grace(monkeypatch) -> float:
    """Don't wait the full three seconds for a node that never stops by itself."""
    monkeypatch.setattr("nodoscope.engine.scheduler.GRACE", 0.5)
    return 0.5


@pytest.fixture(scope="module")
def engine(tmp_path_factory):
    """One for all tests here, because starting workers takes a second. A name with spaces, a dot and an accent."""
    home = tmp_path_factory.mktemp("engine") / "Bäume v. 2"
    with Engine(home, [pack("fake_pack"), pack("evil_pack")], workers=2, gpu="cuda:0") as engine:
        yield engine


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    numbers(tmp_path / "in", a=1, b=2)
    return tmp_path


def evil(node: str, **params: object):
    """The bad node gets one item. Good nodes work beside it."""
    nodes = {"a": LOAD, "bad": (f"evil_pack.{node}", params), "good": ("fake_pack.add", {"amount": 1})}
    return flow(nodes, "a.table > bad.table", "a.table > good.table")


@contextmanager
def stop_when_busy(run):
    """Stop as soon as the bad node has said that it works."""

    def wait() -> None:
        while not any(event.node == "bad" for event in events(run, "progress")):
            time.sleep(0.005)
        run.stop()

    thread = threading.Thread(target=wait)
    thread.start()
    yield
    thread.join()


def ends(pid: int, seconds: float = 5) -> bool:
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        try:
            if psutil.Process(pid).status() == psutil.STATUS_ZOMBIE:
                return True
        except psutil.NoSuchProcess:
            return True
        time.sleep(0.02)
    return False


@shared
def test_good_nodes(engine, folder: Path) -> None:
    workflow = flow({"a": LOAD, "b": "add", "all": "gather"}, "a.table > b.table", "b.table > all.tables")
    run = execute(engine, workflow, folder)
    assert run.state == "done" and values(run, "all") == {"all": 5}
    assert set(states(execute(engine, workflow, folder)).values()) == {"cached"}


@alone
def test_a_worker_is_one_process_and_starts_quickly(folder: Path, tmp_path: Path) -> None:
    with Engine(tmp_path / "home", [pack("fake_pack")], workers=1) as fresh:
        started = time.perf_counter()
        execute(fresh, flow({"a": LOAD}), folder)
        assert time.perf_counter() - started < 10  # about 1 s on a laptop, but CI computers are slow
        (worker,) = fresh.pool.workers
        assert psutil.Process(worker.pid).children() == [] or os.name == "nt"
        assert Path(psutil.Process(worker.pid).cwd()).name == "logs"
    assert ends(worker.pid)


@shared
@pytest.mark.parametrize("node", ["crash", "library", "quit"])
def test_a_crash_turns_one_node_red(engine, folder: Path, node: str) -> None:
    run = execute(engine, evil(node), folder)
    assert run.state == "failed"
    assert states(run)["bad"] == "failed" and states(run)["a"] in ("done", "cached")
    assert values(run, "good") == {"a": 2, "b": 3}
    failed = events(run, "failed")
    assert {event.key for event in failed} == {"a", "b"}
    assert all("crashed" in event.message for event in failed)
    if node == "crash":
        assert "about to crash" in failed[0].log and "in crash" in failed[0].log  # the log names the line
    assert ("The log says" in failed[0].hint) == (node != "quit")  # that one ends without a word


@shared
@pytest.mark.parametrize("node", ["hang", "stuck"])
def test_stop_ends_what_doesnt_listen(engine, folder: Path, node: str, short_grace: float) -> None:
    started = time.perf_counter()
    run = execute(engine, evil(node), folder, during=stop_when_busy)
    assert run.state == "stopped" and short_grace < time.perf_counter() - started < 10
    assert engine.pool.busy == []
    after = execute(engine, flow({"a": LOAD, "b": ("add", {"amount": 5})}, "a.table > b.table"), folder)
    assert after.state == "done"


@shared
def test_a_node_that_prints_without_end(engine, folder: Path) -> None:
    for params in ({"lines": 200_000}, {"lines": 200_000, "ends": False}):
        run = execute(engine, evil("flood", **params), folder)
        assert run.state == "done"
    logs = Path(engine.pool.workers[0]._folder)
    assert all(log.stat().st_size < 6 * 2**20 for log in logs.glob("*.log"))


@shared
@pytest.mark.parametrize(
    ("node", "message"),
    [
        ("wander", "This node returned a file outside its folder: __init__.py."),
        ("wrong", "This node should return Table, but it returned int."),
    ],
)
def test_wrong_results(engine, folder: Path, node: str, message: str) -> None:
    run = execute(engine, evil(node), folder)
    assert {event.message for event in events(run, "failed")} == {message}


@shared
@pytest.mark.usefixtures("short_grace")
def test_programs_that_a_node_starts_end_with_it(engine, folder: Path, tmp_path: Path) -> None:
    numbers(tmp_path / "in", b="broken")  # one item is enough
    note = tmp_path / "pid.txt"
    run = execute(engine, evil("child", note=str(note)), folder, during=stop_when_busy)
    assert run.state == "stopped" and ends(int(note.read_text()))


@shared
def test_a_worker_that_dies_between_two_runs(engine, folder: Path) -> None:
    execute(engine, flow({"a": LOAD}), folder)
    for worker in engine.pool.workers:
        psutil.Process(worker.pid).kill()
    run = execute(engine, flow({"a": LOAD, "b": ("add", {"amount": 77})}, "a.table > b.table"), folder)
    assert run.state == "done"


@shared
def test_a_stop_that_comes_too_late_doesnt_stop_the_next_run(engine, folder: Path) -> None:
    workflow = flow({"a": LOAD, "s": ("slow", {"steps": 2, "pause": 0.0})}, "a.table > s.table")
    first = execute(engine, workflow, folder)
    for task in first.nodes["s"].tasks.values():
        engine.cache.forget(task.key)
        for worker in engine.pool.workers:
            worker.send(Cancel(task=task.key))
    again = execute(engine, workflow, folder)
    assert again.state == "done" and again.nodes["s"].count == {"done": 2}


@shared
def test_one_task_at_a_time_on_the_graphics_card(engine, folder: Path) -> None:
    from nodoscope_sdk import Table

    numbers(folder / "in", c=3, d=4)
    run = execute(engine, flow({"a": LOAD, "g": "accelerated"}, "a.table > g.table"), folder)
    tables = [Table.open(task.outputs["table"][name].artifact.path) for name, task in run.nodes["g"].tasks.items()]
    assert {table["device"][0] for table in tables} == {"cuda:0"}
    times = sorted((table["started"][0], table["ended"][0]) for table in tables)
    assert all(end <= start for (_, end), (start, _) in itertools.pairwise(times))


@shared
def test_tasks_that_use_all_processors_wait_for_each_other(engine, folder: Path) -> None:
    """And they go to the worker that has what they need in memory already."""
    from nodoscope_sdk import Table

    numbers(folder / "in", c=3, d=4)
    execute(engine, flow({"a": LOAD}), folder)
    run = execute(engine, flow({"a": LOAD, "g": "large"}, "a.table > g.table"), folder)
    tables = [Table.open(task.outputs["table"][name].artifact.path) for name, task in run.nodes["g"].tasks.items()]
    times = sorted((table["started"][0], table["ended"][0]) for table in tables)
    assert all(end <= start for (_, end), (start, _) in itertools.pairwise(times))
    assert {table["threads"][0] for table in tables} == {os.cpu_count()}
    assert len({table["process"][0] for table in tables}) == len({table["made"][0] for table in tables}) == 1


def test_who_gets_a_task(tmp_path: Path) -> None:
    pool, made = Pool(tmp_path, 3), pack("fake_pack")
    first, second, third = pool.workers = [LocalWorker(made, at, pool.inbox, tmp_path, 1) for at in (1, 2, 3)]
    for worker in pool.workers:
        worker.ready = True
    large, small, on_gpu = (made.nodes[f"fake_pack.{name}"] for name in ("large", "add", "accelerated"))
    first.holds.add(large.id)
    pool.on_gpu = second
    assert pool.free(made, large) is first and pool.free(made, on_gpu, on_gpu=True) is second
    assert pool.free(made, small) is pool.free(made) is third  # so that the others keep what they have in memory
    first.task = "something small"
    assert pool.free(made, large) is third
    third.task = "something small"
    assert pool.free(made, large) is second


@shared
def test_libraries_dont_tell_anybody_how_they_are_used(engine, folder: Path) -> None:
    """ONNX Runtime writes to its makers from Linux and macOS, unless this is set before it starts."""
    execute(engine, flow({"a": LOAD}), folder)
    for worker in engine.pool.workers:
        assert psutil.Process(worker.pid).environ()["ORT_DISABLE_TELEMETRY"] == "1"


@alone
def test_a_pack_that_doesnt_start(folder: Path, tmp_path: Path) -> None:
    good = pack("fake_pack")
    missing = Pack(pack("evil_pack").catalog, environment=tmp_path / "gone")
    with Engine(tmp_path / "home", [good, missing], workers=1) as engine:
        run = execute(engine, evil("wrong"), folder)
        assert values(run, "good") == {"a": 2, "b": 3}
        assert {event.message for event in events(run, "failed")} == {"The nodes of evil_pack don't start."}


@alone
@pytest.mark.parametrize("unlucky", [{1}, {2, 3, 4, 5, 6, 7, 8}], ids=["the first", "all but the first"])
def test_a_start_that_fails_isnt_the_end(folder: Path, tmp_path: Path, unlucky: set[int]) -> None:
    """Maybe the memory ran out for a moment. If only some workers fit, they have to be enough."""
    starts = itertools.count(1)
    tried = []

    class Unlucky(Worker):
        def _start(self) -> None:
            tried.append(next(starts))
            if tried[-1] in unlucky:
                raise MemoryError("no memory")
            super()._start()

    numbers(folder / "in", c=3, d=4, e=5, f=6)
    workflow = flow({"a": LOAD, "b": ("slow", {"steps": 5, "pause": 0.05})}, "a.table > b.table")
    with Engine(tmp_path / "home", pool=Pool(tmp_path / "logs", 2, make=Unlucky), packs=[pack("fake_pack")]) as engine:
        run = execute(engine, workflow, folder)
    assert run.state == "done" and run.nodes["b"].count == {"done": 6}
    assert len(tried) == 3  # one of them failed and another took its place, or two failed and that was enough


@alone
def test_the_end_of_a_worker_that_was_ready_before_the_server_was(tmp_path: Path, monkeypatch) -> None:
    """On a busy computer, a new process may be quicker than the thread that started it."""
    inbox, ready = SimpleQueue(), threading.Event()

    class Quick(Worker):
        def received(self, data: bytes) -> None:
            super().received(data)
            ready.set()

    class Behind(threading.Thread):
        def start(self) -> None:
            super().start()
            if "_read_messages" in self.name:
                assert ready.wait(30)

    monkeypatch.setattr(threading, "Thread", Behind)
    worker = Quick(pack("evil_pack"), 1, inbox, tmp_path, 1)
    worker.start()
    worker.send(Stop())
    assert [type(inbox.get(timeout=10)[1]) for _ in range(2)] == [Ready, Gone]


@alone
def test_a_start_that_fails_half_way(tmp_path: Path, monkeypatch) -> None:
    """It happens on a thread in the background, so without a message nobody would know."""

    class Broken(threading.Thread):
        def start(self) -> None:
            if "_wait" in self.name:
                raise RuntimeError("can't start new thread")
            super().start()

    monkeypatch.setattr(threading, "Thread", Broken)
    inbox = SimpleQueue()
    worker = Worker(pack("evil_pack"), 1, inbox, tmp_path, 1)
    worker.start()
    assert Gone(None, "RuntimeError: can't start new thread") in [
        inbox.get(timeout=10)[1] for _ in range(inbox.qsize())
    ]
    assert ends(worker.pid)


@alone
def test_a_worker_that_never_answers(folder: Path, tmp_path: Path, monkeypatch) -> None:
    class Over(threading.Timer):
        """The time is over before the worker can say a word."""

        def start(self) -> None:
            self.function()

    monkeypatch.setattr(threading, "Timer", Over)
    with Engine(tmp_path / "home", [pack("fake_pack")], workers=1) as engine:
        run = execute(engine, flow({"a": LOAD}), folder)
    failed = events(run, "failed")
    assert {event.message for event in failed} == {"The nodes of fake_pack don't start."}
    assert "It gave no answer within 120 seconds." in failed[0].hint


def test_versions_of_installed_packages() -> None:
    found = versions(["Scikit.Image", "tifffile", "not-installed"])
    assert "numpy" in found and "tifffile" in found and "not-installed" not in found
    site = next(Path(path) for path in sys.path if (Path(path) / "numpy").is_dir())
    assert versions(["tifffile"], site) == versions(["tifffile"])


# --- the server itself dies ---

SERVER = """
import json, os, sys
from pathlib import Path
sys.path[:0] = [{root!r}, {fixtures!r}]
from nodoscope.contracts import Workflow
from nodoscope.engine import Engine
from tests.engine.tools import pack

workflow, folder, home = json.loads(sys.argv[1])
with Engine(Path(home), [pack("fake_pack"), pack("evil_pack")], workers=2) as engine:
    def tell(event):
        workers = [worker.pid for worker in engine.pool.workers if worker.pid]
        news = {{"server": os.getpid(), "workers": workers, "event": event.event.model_dump(mode="json")}}
        print(json.dumps(news), flush=True)
    engine.run(engine.check(Workflow.model_validate(workflow), Path(folder)), listener=tell).execute()
"""


def server(workflow, folder: Path, home: Path) -> subprocess.Popen:
    root = Path(__file__).parents[2]
    program = SERVER.format(root=str(root), fixtures=str(FIXTURES))
    given = json.dumps([workflow.model_dump(mode="json", by_alias=True), str(folder), str(home)])
    return subprocess.Popen([sys.executable, "-c", program, given], stdout=subprocess.PIPE, text=True)


@alone
@pytest.mark.parametrize("node", ["slow", "stuck"])
def test_when_the_server_dies_no_worker_stays_and_the_next_run_continues(tmp_path: Path, node: str) -> None:
    numbers(tmp_path / "in", **{f"n{number}": number for number in range(8)})
    if node == "slow":
        workflow = flow({"a": LOAD, "bad": ("slow", {"steps": 10, "pause": 0.03})}, "a.table > bad.table")
    else:
        workflow = flow({"a": LOAD, "bad": "evil_pack.stuck"}, "a.table > bad.table")
    process = server(workflow, tmp_path, tmp_path / "home")
    done = 0
    for line in process.stdout:
        found = json.loads(line)
        workers, event = found["workers"], found["event"]
        if event["type"] == "node" and event["node"] == "bad":
            done = event["done"]
        if done >= 2 if node == "slow" else event["type"] == "progress":
            break
    process.kill()
    process.wait()
    process.stdout.close()
    assert workers and all(ends(pid) for pid in workers)
    assert ends(found["server"])  # on Windows, `process` is only the launcher, which ends first
    if node == "slow":
        with Engine(tmp_path / "home", [pack("fake_pack")], workers=2) as engine:
            run = execute(engine, workflow, tmp_path)
            assert run.state == "done" and run.nodes["bad"].count["cached"] >= done
            unfinished = len(list((tmp_path / "home/cache/tasks").glob("*/*"))) - 16
            assert unfinished <= 0  # what the dead server left behind is gone
