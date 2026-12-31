"""The `nodoscope` command. Exit codes: 0 done, 1 something failed, 2 the request has a problem, 130 stopped."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

from nodoscope import __version__
from nodoscope.errors import Trouble

if TYPE_CHECKING:  # the engine is loaded only by the commands that need it, so that the others start fast
    from nodoscope.contracts import ModelCard, ProgramInfo, Workflow
    from nodoscope.engine import Engine, Run
    from nodoscope.engine.graph import Checked
    from nodoscope.engine.models import Models

app = typer.Typer(
    name="nodoscope",
    help="Turn drone and microscope images into counts and measurements you can check.",
    invoke_without_command=True,
    add_completion=False,
    rich_markup_mode=None,
)

WorkflowName = Annotated[
    str,
    typer.Argument(
        metavar="WORKFLOW",
        help="A workflow file, a result that carries its workflow, or a template: count-nuclei, or own/count-nuclei "
        "for your own images",
    ),
]
Settings = Annotated[
    list[str] | None,
    typer.Option(
        "--set",
        metavar="NODE.SETTING=VALUE",
        help="Change a setting for this run. Can be repeated. Empty: the usual value. NODE=run switches a bypassed "
        "node on.",
    ),
]
Muted = Annotated[
    list[str] | None,
    typer.Option("--mute", metavar="NODE", help="Leave out a node, and everything that needs it. Can be repeated."),
]


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"nodoscope {__version__}")
        raise typer.Exit


@app.callback()
def main(
    context: typer.Context,
    version: Annotated[
        bool, typer.Option("--version", callback=_print_version, is_eager=True, help="Show the version and exit.")
    ] = False,
) -> None:
    """Turn drone and microscope images into counts and measurements you can check.

    Without a command, it opens the editor in your browser.
    """
    if context.invoked_subcommand is None:
        edit()


@app.command()
def edit(
    workflow: Annotated[Path | None, typer.Argument(help="Open this workflow, or a result that carries one.")] = None,
    port: Annotated[
        int | None, typer.Option(min=1, max=65535, help="Usually best left out: 8733, or the next free one.")
    ] = None,
    browser: Annotated[bool, typer.Option(help="Open the browser, or only show the link.")] = True,
    workers: Annotated[
        int | None, typer.Option(min=1, max=64, help="How many nodes run at the same time. Usually best left out.")
    ] = None,
    alone: Annotated[
        float | None,
        typer.Option("--end-after", metavar="MINUTES", min=0, hidden=True, help="For programs: without a window."),
    ] = None,
) -> None:
    """Open the editor in your browser. This is also what `nodoscope` does without a command."""
    from nodoscope import terminal
    from nodoscope.server.start import start

    with terminal.explained():
        start(workflow, port=port, browser=browser, workers=workers, alone=alone)


@app.command()
def doctor(as_json: Annotated[bool, typer.Option("--json", help="Print the results as JSON.")] = False) -> None:
    """Check this computer and say what to do about each problem."""
    from nodoscope.doctor import Status, run_checks

    colours = {Status.OK: "green", Status.NOTE: "cyan", Status.WARN: "yellow", Status.FAIL: "red"}
    checks = run_checks(Path.home())
    if as_json:
        typer.echo(json.dumps([check.as_dict() for check in checks], indent=2))
    else:
        for check in checks:
            label = typer.style(f"{check.status:<5}", fg=colours[check.status])
            typer.echo(f"{label} {check.name:<13} {check.found}")
            if check.advice:
                typer.echo(f"      {'':<13} {check.advice}")
    if any(check.status is Status.FAIL for check in checks):
        raise typer.Exit(1)


@app.command()
def mcp(
    setup: Annotated[bool, typer.Option("--setup", help="Show this also where nobody types.")] = False,
) -> None:
    """Show how an AI assistant can work with Nodoscope for you.

    Started by an assistant, it is the server that it talks to: Model Context Protocol, over standard input and output.
    """
    if setup or sys.stdin.isatty():
        from nodoscope import terminal
        from nodoscope.assistant.setup import lines

        for text, style in lines():
            terminal.say(text, style)
        return
    from nodoscope.assistant.tools import serve

    serve()


# --- workflows ---


@app.command()
def run(
    workflow: WorkflowName,
    out: Annotated[
        Path | None,
        typer.Option("--out", "-o", help="Folder for the results. If you leave it out: <workflow>-results, here."),
    ] = None,
    settings: Settings = None,
    mute: Muted = None,
    only: Annotated[
        list[str] | None,
        typer.Option("--only", metavar="ITEM", help="Only this image. Can be repeated. The record says so."),
    ] = None,
    go_on: Annotated[
        bool,
        typer.Option("--continue-without-failed", help="If images fail, finish without them. The record says so."),
    ] = False,
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="Replace earlier results in the folder. Your own files in it stay.")
    ] = False,
    workers: Annotated[
        int | None, typer.Option(min=1, max=64, help="How many nodes run at the same time. Usually best left out.")
    ] = None,
) -> None:
    """Run a workflow, and write its results into a folder."""
    from nodoscope import terminal
    from nodoscope.engine.results import NotEmpty, check_folder, new_folder, save

    with terminal.explained():
        flow, folder, name = _open(workflow)
        out = out or new_folder(Path.cwd(), name)
        try:
            check_folder(out, replace=overwrite)
        except NotEmpty as problem:
            raise Trouble(
                problem.message, "Choose another one, or add --overwrite to replace earlier results."
            ) from None
        with _engine(workers) as engine:
            checked = _check(engine, _change(flow, engine, settings, mute), folder, only)
            terminal.say(f"{flow.name or name}\n", "bold")
            result = _execute(engine, checked, go_on)
            if result.state == "incomplete" and terminal.interactive():
                terminal.show_messages(result)
                if typer.confirm("\nFinish without them?", default=False):
                    result = _execute(engine, checked, True)
            terminal.show_messages(result)
            terminal.say(f"\n{result.state.capitalize()} in {result.seconds:.1f} s.")
            if result.state in ("stopped", "incomplete"):
                terminal.say("No results were written. What is finished is kept, so the next run continues from there.")
                if result.state == "incomplete":
                    terminal.say("To finish without what is missing, add --continue-without-failed.")
                raise typer.Exit(130 if result.state == "stopped" else 1)
            terminal.show_results(save(result, out, replace=overwrite), out)
    if result.state == "failed":
        raise typer.Exit(1)


@app.command()
def check(workflow: WorkflowName, settings: Settings = None, mute: Muted = None) -> None:
    """Look for problems in a workflow without running it."""
    from nodoscope import terminal
    from nodoscope.engine.graph import Files

    with terminal.explained():
        flow, folder, _ = _open(workflow)
        with _engine(1) as engine:
            checked = _check(engine, _change(flow, engine, settings, mute), folder)
    terminal.say(f"Ready to run: {terminal.several(len(checked.steps), 'node')}.")
    for step in checked.steps.values():
        for source in step.sources.values():
            if isinstance(source, Files):
                files = terminal.several(len(source.items), "file")
                about = f"the model {source.model.name}" if source.model else files
                terminal.say(f"  {step.title}: {about}")


def _open(text: str) -> tuple[Workflow, Path, str]:
    """The workflow, the folder where its relative paths start, and a short name."""
    from nodoscope.engine.carry import open_workflow
    from nodoscope.templates import ENDING, templates

    _name_computer(text)
    path, known = Path(text), templates() | {f"own/{name}": path for name, path in templates(own=True).items()}
    if path.is_file():
        name = path.name.removesuffix(ENDING)
        return open_workflow(path), path.absolute().parent, path.stem if name == path.name else name
    if text in known:
        return open_workflow(known[text]), Path.cwd(), text.removeprefix("own/")
    raise Trouble(f'There is no file "{text}", and no template with this name.', f"Templates: {', '.join(known)}")


def _name_computer(typed: str) -> None:
    """Whoever types a path to another computer has named it, and so allowed to ask it."""
    from nodoscope.engine.computers import Computers
    from nodoscope.engine.home import home

    Computers(home()).name(Path(typed.strip()))


def _engine(workers: int | None) -> Engine:
    from nodoscope.engine import Engine
    from nodoscope.engine.home import home, private
    from nodoscope.engine.packs import core_pack

    return Engine(private(home()), [core_pack()], workers=workers)


def _check(engine: Engine, workflow: Workflow, folder: Path, only: list[str] | None = None) -> Checked:
    from nodoscope import terminal
    from nodoscope.engine.samples import SAMPLES, is_there, needed

    if terminal.interactive():
        for name in needed(workflow):
            if name in SAMPLES and not is_there(name, engine.samples):
                _describe_sample(name)
                if typer.confirm("This workflow needs it. Download it now?", default=True):
                    _get_sample(name)
    checked = engine.check(workflow, folder, only or None)
    if terminal.interactive() and _get_missing_models(engine, checked):
        checked = engine.check(workflow, folder, only or None)
    while checked.computers and terminal.interactive():
        (name, *_) = checked.computers
        terminal.say(f"\nThis workflow takes files from another computer: {name}", "bold")
        terminal.say("It hasn't been asked for anything yet. Go on only if you know it.")
        if not typer.confirm("Use the files on it?", default=False):
            break
        engine.computers.add(name)
        checked = engine.check(workflow, folder, only or None)
    terminal.show_problems(checked.problems)
    if not checked.ok:
        raise typer.Exit(2)
    return checked


def _execute(engine: Engine, checked: Checked, go_on: bool) -> Run:
    """The run has a thread of its own, because Ctrl+C reaches only the main thread."""
    from nodoscope import terminal

    with terminal.Board({name: step.title for name, step in checked.steps.items()}) as board:
        run = engine.run(checked, continue_without=go_on, listener=board.hear)
        with ThreadPoolExecutor(1) as thread:
            job = thread.submit(run.execute)
            while not job.done():
                try:
                    wait([job], timeout=0.5)
                except KeyboardInterrupt:
                    run.stop()
            job.result()
    return run


def _change(workflow: Workflow, engine: Engine, settings: list[str] | None, mute: list[str] | None) -> Workflow:
    from nodoscope.settings import change

    changes = {}
    for text in settings or []:
        place, equals, value = text.partition("=")
        if not equals:
            raise Trouble(f'"{text}" isn\'t a setting.', "Write it like this: threshold.adjust=0.9")
        changes[place] = value
        _name_computer(value)
    changes |= dict.fromkeys(mute or [], "mute")
    return change(workflow, lambda kind: (found := engine.packs.find(kind)) and found[1], changes, Path.cwd())


# --- nodes, samples and models ---


@app.command()
def nodes(
    name: Annotated[
        str | None, typer.Argument(metavar="[NODE]", help="For example threshold. Shows its settings.")
    ] = None,
) -> None:
    """List all nodes, or explain one."""
    from nodoscope import about, terminal
    from nodoscope.engine.packs import Packs, core_pack

    groups = Packs([core_pack()]).by_category()
    infos = [info for group in groups.values() for info in group]
    with terminal.explained():
        if name is not None:
            wanted = name.strip().casefold()
            found = [i for i in infos if wanted in (i.id, i.id.partition(".")[2], i.name.casefold())]
            if not found:
                raise Trouble(f'There is no node "{name}".', "See all with: nodoscope nodes")
            for text, style in about.explain(found[0], models="see them with: nodoscope model"):
                terminal.say(text, style)
            return
    width = max(len(info.id) for info in infos) - len("core.") + 2
    for category, group in groups.items():
        terminal.say(f"\n{category}", "bold")
        for info in group:
            terminal.say(f"  {info.id.partition('.')[2]:<{width}}{about.short(info)}")


@app.command()
def sample(
    name: Annotated[str | None, typer.Argument(metavar="[NAME]", help="Download this one, for example nuclei.")] = None,
) -> None:
    """List sample data, or download it from its publisher."""
    from nodoscope import terminal
    from nodoscope.engine.home import home
    from nodoscope.engine.samples import SAMPLES, folder_of

    with terminal.explained():
        if name is None:
            for each in SAMPLES:
                _describe_sample(each)
            return
        if folder := folder_of(name, home() / "samples"):
            terminal.say(f"{folder} is there already.")
            return
        if name not in SAMPLES:
            raise Trouble(f'There is no sample data "{name}".', f"Available: {', '.join(SAMPLES)}")
        _describe_sample(name)
        _get_sample(name)


def _describe_sample(name: str) -> None:
    from nodoscope import terminal
    from nodoscope.engine.home import home
    from nodoscope.engine.samples import SAMPLES, is_there

    about = SAMPLES[name]
    there = "on this computer" if is_there(name, home() / "samples") else f"{about.size / 1e6:.0f} MB to download"
    terminal.say(f"\n{name}: {about.title}", "bold")
    for line in (about.about, f"{about.licence}, {there}. {about.page}", f"Please cite: {about.cite}"):
        terminal.say(f"  {line}")


def _get_sample(name: str) -> None:
    from nodoscope import terminal
    from nodoscope.engine.home import home
    from nodoscope.engine.samples import SAMPLES, get

    terminal.say()
    with terminal.download_bar(SAMPLES[name].size) as bar:
        folder = get(name, home() / "samples", lambda done, total: bar.update(bar.task_ids[0], completed=done))
    terminal.say(f"Downloaded and checked: {folder}")


@app.command()
def program(
    name: Annotated[
        str | None, typer.Argument(metavar="[NAME]", help="Install or start this one, for example opendronemap.")
    ] = None,
) -> None:
    """List the separate programs that some nodes need, or install or start one."""
    from nodoscope import programs, terminal

    with terminal.explained():
        info = programs.look()
        if name is None:
            _describe_program(info)
        elif name != info.id:
            raise Trouble(f'There is no program "{name}".', f"Available: {info.id}")
        elif info.state == "here":
            terminal.say(f"{info.title} is ready already.")
        elif not info.startable:
            raise Trouble(info.message)
        else:
            _describe_program(info)
            _start_program(info)


def _describe_program(info: ProgramInfo) -> None:
    from nodoscope import terminal

    state = "ready" if info.state == "here" else "not installed yet" if info.installs else "not running"
    terminal.say(f"\n{info.id}: {info.title}, {state}", "bold")
    terminal.say(f"  Makes one map of the photos from a drone flight. {info.licence}. {info.page}")
    if info.state != "here":
        way = "It is installed only for you" if info.installs else "It runs in Docker"
        text = f"{way}. The first time, {info.bytes / 1e6:.0f} MB are downloaded."
        terminal.say(f"  {info.message or text}")


def _start_program(info: ProgramInfo) -> None:
    from nodoscope import programs, terminal

    texts = {"docker": "Looking for Docker", "install": "Installing it, which takes a minute or two"}
    texts |= {"unpack": "Unpacking it", "start": "Starting it"}
    terminal.say()
    with terminal.download_bar(info.bytes) as bar:
        (line,) = bar.task_ids

        def hear(step: str | None = None, done: int | None = None) -> None:
            if step:
                bar.update(line, visible=step == "download")
            if step in texts:
                bar.console.print(texts[step])
            if done is not None:
                bar.update(line, completed=done)

        bar.update(line, visible=False)
        programs.start(hear)
    info = programs.look()
    if info.state != "here":
        raise Trouble(info.message)
    terminal.say(f"{info.title} is ready.")


@app.command()
def model(
    name: Annotated[
        str | None,
        typer.Argument(
            metavar="[NAME]", help="Download this one, such as dfine-s. Or add an .onnx file, or a folder of them."
        ),
    ] = None,
    card: Annotated[
        Path | None,
        typer.Option(
            help="For your own file: a JSON file that describes it, see https://nodoscope.github.io/docs/spec/models/"
        ),
    ] = None,
) -> None:
    """List the models that find things in images, download one, or add your own."""
    from nodoscope import terminal
    from nodoscope.engine.home import home
    from nodoscope.engine.models import Models

    with terminal.explained():
        models = Models(home() / "models")
        if name is None:
            for each in models.all().values():
                _describe_model(each, models.is_here(each))
            return
        if name.lower().endswith(".onnx"):
            mine = _read_card(Path(name), card)
            path = models.add(mine, Path(name))
            terminal.say(f'Added as "{mine.id}": {path}')
            return
        found = models.all().get(name)
        if found is None and Path(name).is_dir():
            _add_models(models, Path(name))
            return
        if found is None:
            raise Trouble(f'There is no model "{name}".', f"Available: {', '.join(models.all())}")
        if models.is_here(found):
            terminal.say(f"{models.path_of(found)} is there already.")
            return
        _describe_model(found, here=False)
        _get_model(models, found)


def _add_models(models: Models, folder: Path) -> None:
    """Every one in this folder. A kit for testers brings them like this."""
    from nodoscope import terminal
    from nodoscope.engine.models import SameName

    files = sorted(folder.glob("*.onnx"))
    if not files:
        raise Trouble(f"{folder} has no .onnx file.")
    for file in files:
        if not file.with_suffix(".json").is_file():
            raise Trouble(f"{file.name} has no card.", f"It should be in {file.with_suffix('.json').name} beside it.")
    cards = {file: _read_card(file, file.with_suffix(".json")) for file in files}  # all, before the first is added
    for file, card in cards.items():
        try:
            path = models.add(card, file)
        except SameName as problem:
            terminal.say(f"{file.name} was left out. {problem}")
        else:
            terminal.say(f'Added as "{card.id}": {path}')


def _describe_model(card: ModelCard, here: bool) -> None:
    from nodoscope import terminal

    commercial = {"yes": "commercial use allowed", "no": "not for commercial use"}
    rights = f"{card.licence or 'No licence given'}, {commercial.get(card.commercial, 'commercial use unclear')}"
    place = "on this computer" if here else f"{card.file.bytes / 1e6:.0f} MB to download"
    terminal.say(f"\n{card.id}: {card.name}", "bold")
    for line in (card.about, f"{rights}. {place[0].upper()}{place[1:]}. {card.page}".strip()):
        if line:
            terminal.say(f"  {line}")


def _get_model(models: Models, card: ModelCard) -> None:
    from nodoscope import terminal

    terminal.say()
    with terminal.download_bar(card.file.bytes) as bar:
        path = models.get(card, lambda done: bar.update(bar.task_ids[0], completed=done))
    terminal.say(f"Downloaded and checked: {path}")


def _get_missing_models(engine: Engine, checked: Checked) -> bool:
    """Ask for each model that can be downloaded. True if there is a new one."""
    found = False
    for name in checked.missing_models:
        card = checked.models[name]
        if not card.file.url:
            continue
        _describe_model(card, here=False)
        site = card.file.url.split("/")[2]
        if typer.confirm(f"This workflow needs it. Download it now from {site}?", default=True):
            _get_model(engine.models, card)
            found = True
    return found


def _read_card(file: Path, card: Path | None) -> ModelCard:
    """The card may leave out what the file itself says."""
    from pydantic import ValidationError

    from nodoscope.contracts import ModelCard

    if card is None:
        raise Trouble("Your own model needs a card that says what it finds.", "Add --card with a JSON file.")
    try:
        about = json.loads(card.read_bytes())
        with file.open("rb") as stream:
            content = hashlib.file_digest(stream, "sha256").hexdigest()
        about["file"] = {
            "name": re.sub(r"[^A-Za-z0-9_.-]+", "-", file.name).lstrip(".-"),
            "sha256": content,
            "bytes": file.stat().st_size,
        } | about.get("file", {})
        found = ModelCard.model_validate(about)
    except OSError as problem:
        raise Trouble(f"{problem.filename} can't be read: {problem.strerror}.") from None
    except ValidationError as problem:
        first = problem.errors()[0]
        place = " → ".join(str(part) for part in first["loc"])
        raise Trouble(f"{card.name} has a mistake at {place}: {first['msg'].removeprefix('Value error, ')}.") from None
    except (ValueError, TypeError, AttributeError):
        raise Trouble(
            f"{card.name} isn't the card of a model.", "The format is on https://nodoscope.github.io/docs/spec/models/"
        ) from None
    if found.file.sha256 != content:
        raise Trouble(f"{file.name} isn't the file of {found.name}.", "Its content is different.")
    return found
