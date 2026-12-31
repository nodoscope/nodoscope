"""The routes. Each one only passes on what it gets: the work is in service.py, flows.py and folders.py.

Functions without `async` run on threads, because they read files or the cache. See documentation/spec/http.md.
"""

from __future__ import annotations

import asyncio
import logging
import mimetypes
import shutil
from asyncio import to_thread
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.exceptions import HTTPException

from nodoscope.assistant.setup import ways
from nodoscope.contracts import Event, ModelCard, RunRecord
from nodoscope.contracts.api import (
    AddModel,
    AssistantSetup,
    CheckRequest,
    CheckResult,
    FileEntry,
    FolderView,
    Handover,
    Hello,
    Invitation,
    ItemList,
    ItemView,
    Library,
    LookAtModel,
    ModelDraft,
    ModelInfo,
    ModelTrial,
    OpenedWorkflow,
    PageProblem,
    Place,
    ProgramInfo,
    RunInfo,
    RunRequest,
    RunView,
    SampleInfo,
    SavedResults,
    SaveRequest,
    SaveWorkflow,
    SystemInfo,
    TemplateInfo,
    TryModel,
    Upload,
)
from nodoscope.contracts.base import ProgramName
from nodoscope.errors import Trouble
from nodoscope.server import flows, folders
from nodoscope.server.errors import code_of
from nodoscope.server.guard import Guard, Keys, refuse
from nodoscope.server.manual import MANUAL, read_manual
from nodoscope.server.service import Service

WEB = Path(__file__).parents[1] / "web"
MOST_JSON = 64 * 2**20  # bytes
FOREVER = {"Cache-Control": "private, max-age=31536000, immutable"}  # an id always means the same content

log = logging.getLogger("nodoscope.server")
page_log = logging.getLogger("page")  # only in the file: nobody could do anything with it in the terminal

Id = Annotated[str, Query(description="Of an artifact")]
Size = Annotated[int, Query(ge=16, le=2048)]


def create_app(service: Service, keys: Keys, port: int, web: Path = WEB, manual: Path = MANUAL) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        service.hub.open()
        service.start()
        yield
        service.hub.close()
        await to_thread(service.close)

    app = FastAPI(
        title="Nodoscope",
        version=service.version,
        docs_url=None,  # those pages load scripts from another server
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
        max_body_size=MOST_JSON,
        telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False},
    )
    book = read_manual(manual)
    app.add_middleware(Guard, keys=keys, port=port, scripts=book.scripts)
    _explain_errors(app)
    _runs(app, service, book.pages)
    _pictures(app, service)
    _files(app, service)
    _models(app, service)
    _news(app, service, keys)

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "DELETE"], include_in_schema=False)
    def unknown(path: str) -> Response:
        return refuse(404, "gone", f"There is nothing at /api/{path}.")

    # The registry of Windows often has a wrong type for scripts, and then the page stays white.
    for ending, kind in {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}.items():
        mimetypes.add_type(kind, ending)
    if book.pages:
        app.frontend("/manual", directory=manual, fallback=None)
    else:

        @app.get("/manual/{path:path}", include_in_schema=False)
        def no_manual(path: str) -> Response:
            text = "The manual isn't built. Run uv run python scripts/website.py, and start Nodoscope again."
            return Response(text, 404, media_type="text/plain")

    if (web / "index.html").is_file():
        app.frontend("/", directory=web, fallback="index.html")
    else:

        @app.get("/", include_in_schema=False)
        def not_built() -> Response:
            text = "The editor isn't built. Run npm run build in the folder frontend, and load this page again."
            return Response(text, media_type="text/plain")

    return app


def _explain_errors(app: FastAPI) -> None:
    @app.exception_handler(Trouble)
    async def trouble(_: Request, problem: Trouble) -> Response:
        return refuse(*code_of(problem), problem.message, problem.hint)

    @app.exception_handler(RequestValidationError)
    async def bad_request(_: Request, problem: RequestValidationError) -> Response:
        first = problem.errors()[0]
        place = " → ".join(str(part) for part in first["loc"])
        return refuse(422, "bad_request", f"This request has a mistake at {place}: {first['msg']}.")

    @app.exception_handler(HTTPException)
    async def refused(_: Request, problem: HTTPException) -> Response:
        code = {404: "gone"}.get(problem.status_code, "bad_request")
        return refuse(problem.status_code, code, f"{problem.detail}.")

    @app.exception_handler(Exception)
    async def broken(request: Request, problem: Exception) -> Response:
        """The exception itself goes on to the log after this answer."""
        log.error("A mistake in Nodoscope at %s. Details are in logs/server.log.", request.url.path)
        text = f"A mistake in Nodoscope: {type(problem).__name__}: {problem}"
        return refuse(500, "broken", text, "Details are in logs/server.log. Please report it.")


def _runs(app: FastAPI, service: Service, manual: dict[str, str]) -> None:
    @app.get("/api/nodes")
    def nodes() -> Library:
        return service.library(manual)

    @app.post("/api/check")
    def check(request: CheckRequest) -> CheckResult:
        return service.check(request)

    @app.post("/api/runs", status_code=201)
    def run(request: RunRequest) -> RunInfo:
        return service.run(request)

    @app.get("/api/runs")
    def runs() -> list[RunInfo]:
        return service.runs()

    @app.get("/api/runs/{name}")
    def view_run(name: str) -> RunView:
        return service.view_run(name)

    @app.get("/api/runs/{name}/events")
    def events(name: str, after: int = 0) -> list[Event]:
        return service.events(name, after)

    @app.get("/api/runs/{name}/record")
    def record(name: str) -> RunRecord:
        return service.record(name)

    @app.get("/api/runs/{name}/workflow")
    def workflow_of(name: str) -> OpenedWorkflow:
        return service.workflow_of(name)

    @app.post("/api/runs/{name}/stop")
    def stop(name: str) -> RunInfo:
        return service.stop(name)

    @app.post("/api/runs/{name}/save")
    def save(name: str, request: SaveRequest) -> SavedResults:
        return service.save(name, request)

    @app.get("/api/results/{name}/item")
    def view_item(name: str, key: str | None = None) -> ItemView:
        return service.view_item(name, key)

    @app.get("/api/results/{name}/nodes/{node}/items")
    def list_items(name: str, node: str) -> ItemList:
        return service.list_items(name, node)

    @app.get("/api/results/{name}/nodes/{node}/file")
    def file(name: str, node: str, artifact: str) -> FileResponse:
        path = service.export(name, node, artifact)
        clean = BackgroundTask(shutil.rmtree, path.parent, ignore_errors=True)
        return FileResponse(path, filename=path.name, background=clean)


def _pictures(app: FastAPI, service: Service) -> None:
    async def show(do: str, artifact: str, /, **values: object) -> Response:
        kind, content = await service.show(do, artifact, **values)
        return Response(content, media_type=kind, headers=FOREVER)

    @app.get("/api/artifact/describe")
    async def describe(id: Id) -> Response:
        return await show("describe", id)

    @app.get("/api/artifact/tile")
    async def tile(
        id: Id,
        level: Annotated[int, Query(ge=0, le=30)],
        x: Annotated[int, Query(ge=0)],
        y: Annotated[int, Query(ge=0)],
        channel: Annotated[int | None, Query(ge=0)] = None,
        low: float | None = None,
        high: float | None = None,
        hide: Annotated[str, Query(pattern=r"^(\d{1,5}(,\d{1,5})*)?$", max_length=60_000)] = "",
    ) -> Response:
        hidden = [int(number) for number in hide.split(",") if number]
        return await show("tile", id, level=level, x=x, y=y, channel=channel, low=low, high=high, hide=hidden)

    @app.get("/api/artifact/preview")
    async def preview(id: Id, size: Size = 512, part: str | None = None) -> Response:
        """`part`: left, top, right and bottom, from 0 to 1."""
        sides = numbers(part)
        if sides is not None and not (
            len(sides) == 4 and 0 <= sides[0] < sides[2] <= 1 and 0 <= sides[1] < sides[3] <= 1
        ):
            return refuse(422, "bad_request", "A part has four numbers from 0 to 1: left,top,right,bottom.")
        return await show("preview", id, size=size, part=sides)

    @app.get("/api/artifact/page")
    def page(id: Id) -> FileResponse:
        return FileResponse(service.page(id), media_type="text/html", headers=FOREVER)

    @app.get("/api/artifact/rows")
    async def rows(
        id: Id,
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=1000)] = 100,
        sort: str | None = None,
        down: bool = False,
        around: Annotated[int | None, Query(ge=0)] = None,
    ) -> Response:
        return await show("rows", id, offset=offset, limit=limit, sort=sort, down=down, around=around)

    @app.get("/api/artifact/column")
    async def column(id: Id, name: str) -> Response:
        return await show("column", id, name=name)

    @app.get("/api/artifact/points")
    async def points(id: Id) -> Response:
        return await show("points", id)

    @app.get("/api/artifact/shapes")
    async def shapes(
        id: Id, box: str | None = None, limit: Annotated[int, Query(ge=1, le=100_000)] = 20_000
    ) -> Response:
        sides = numbers(box)
        if sides is not None and len(sides) != 4:
            return refuse(422, "bad_request", "A box has four numbers: left,top,right,bottom.")
        return await show("shapes", id, box=sides, limit=limit)


def numbers(text: str | None) -> list[float] | None:
    """Of an address, with commas between them. An empty list if one of them isn't a number."""
    try:
        return [float(number) for number in text.split(",")] if text else None
    except ValueError:
        return []


def _files(app: FastAPI, service: Service) -> None:
    samples, computers = service.engine.samples, service.engine.computers
    kept, incoming = service.home / "uploads", service.home / "incoming"

    @app.get("/api/places")
    def places() -> list[Place]:
        return folders.places(service.started, samples)

    def listed(endings: str) -> list[str]:
        return [ending.strip().lower() for ending in endings.split(",") if ending.strip()]

    @app.get("/api/files")
    def files(folder: str, endings: str = "", named: bool = False) -> FolderView:
        return folders.look_into(folder, listed(endings), samples, computers, named)

    @app.get("/api/files/first")
    def first_file(of: str, folder: str = "", endings: str = "") -> FileEntry | None:
        start = Path(folder) if folder else service.started
        return folders.first_of(of, start, listed(endings), samples, computers)

    @app.get("/api/files/picture")
    async def picture(path: str, size: Size = 256) -> Response:
        computers.check(Path(path))
        kind, content = await service.view.ask("thumbnail", path=path, size=size)
        return Response(content, media_type=kind, headers=FOREVER)  # the page adds the time of change to the address

    @app.post("/api/uploads", status_code=201)
    def new_upload(keep: bool = True) -> Upload:
        return folders.new_upload(kept if keep else incoming)

    @app.put("/api/uploads/{upload}/{name}", status_code=201, max_body_size=2**40)
    async def receive(upload: str, name: str, request: Request) -> str:
        return str(await folders.receive([kept, incoming], upload, name, request.stream()))

    @app.post("/api/open-folder", status_code=204)
    def open_folder(path: str) -> None:
        folders.show(path, computers)

    @app.put("/api/computers/{name}", status_code=204)
    def name_computer(name: str) -> None:
        computers.add(name)

    @app.get("/api/workflow")
    def open_workflow(path: str) -> OpenedWorkflow:
        return flows.open_file(path, computers)

    @app.put("/api/workflow")
    def save_workflow(request: SaveWorkflow) -> OpenedWorkflow:
        return flows.save_file(request, service.engine, service.started)

    @app.post("/api/workflow/read", max_body_size=2**40)
    async def read_workflow(name: str, request: Request) -> OpenedWorkflow:
        return await flows.read_dropped(name, request.stream(), incoming)

    @app.get("/api/templates")
    def templates(own: bool = False) -> list[TemplateInfo]:
        return flows.list_templates(service.engine, own)

    @app.get("/api/templates/{name}")
    def template(name: str, own: bool = False) -> OpenedWorkflow:
        return flows.open_template(name, own)

    @app.get("/api/templates/{name}/picture")
    def template_picture(name: str) -> FileResponse:
        # The browser asks each time whether it has changed.
        return FileResponse(
            flows.template_picture(name), media_type="image/webp", headers={"Cache-Control": "no-cache"}
        )

    @app.post("/api/handovers", status_code=201)
    def hand_over(handover: Handover) -> str:
        return service.hand_over(handover)

    @app.get("/api/handovers/{name}")
    def handover(name: str) -> Handover:
        return service.handover(name)

    @app.get("/api/samples")
    def list_samples() -> list[SampleInfo]:
        return service.stock.samples()

    @app.post("/api/samples/{name}", status_code=202)
    def get_sample(name: str) -> SampleInfo:
        return service.stock.get_sample(name)

    @app.get("/api/programs/{name}")
    def look_at_program(name: ProgramName) -> ProgramInfo:
        return service.stock.program(name)

    @app.post("/api/programs/{name}", status_code=202)
    def start_program(name: ProgramName) -> ProgramInfo:
        return service.stock.start_program(name)

    @app.get("/api/assistant")
    def assistant() -> AssistantSetup:
        return ways()

    @app.get("/api/system")
    def system() -> SystemInfo:
        return service.system()

    @app.post("/api/end", status_code=204)
    def end() -> None:
        service.end()

    @app.get("/api/problem-report")
    def problem_report(request: Request, results: str = "") -> Response:
        text = service.problem_report(results, request.headers.get("user-agent", "none"))
        name = f"Nodoscope problem {datetime.now():%Y-%m-%d %H.%M}.txt"
        return Response(
            text,
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    @app.post("/api/page-problem", status_code=204)
    def page_problem(problem: PageProblem) -> None:
        page_log.error("%s", problem.text)


def _models(app: FastAPI, service: Service) -> None:
    stock = service.stock

    @app.get("/api/models")
    def models() -> list[ModelInfo]:
        return stock.models()

    @app.post("/api/models", status_code=202)
    def add_model(request: AddModel) -> ModelInfo:
        return stock.add_model(request)

    @app.post("/api/models/{name}", status_code=202)
    def get_model(name: str) -> ModelInfo:
        return stock.get_model(name)

    @app.put("/api/models/{name}")
    def change_model(name: str, card: ModelCard) -> ModelInfo:
        return stock.change_model(name, card)

    @app.delete("/api/models/{name}", status_code=204)
    def remove_model(name: str) -> None:
        stock.remove_model(name)

    @app.post("/api/model/look")
    async def look_at_model(request: LookAtModel) -> ModelDraft:
        return await stock.look_at_model(request)

    @app.post("/api/model/try")
    async def try_model(request: TryModel, page: Request) -> ModelTrial:
        return await while_there(page, service.try_model(request))


async def while_there[T](page: Request, work: Coroutine[Any, Any, T]) -> T:
    """Stops as soon as the page has closed the connection. For work that keeps the whole computer busy."""
    working, gone = asyncio.create_task(work), asyncio.create_task(page.receive())
    try:
        await asyncio.wait((working, gone), return_when=asyncio.FIRST_COMPLETED)
        if not working.done():
            raise Trouble("Nobody waits for this any more.")
        return working.result()
    finally:
        gone.cancel()
        working.cancel()


def _news(app: FastAPI, service: Service, keys: Keys) -> None:
    @app.post("/api/invitations", status_code=201)
    def invite() -> Invitation:
        return Invitation(key=keys.invite(), version=service.version)

    @app.get("/api/state")
    def state() -> Hello:
        return service.hello()

    @app.websocket("/api/events")
    async def news(socket: WebSocket) -> None:
        await socket.accept()
        with service.hub.listen() as queue, suppress(WebSocketDisconnect):
            await socket.send_text(service.hello().model_dump_json(by_alias=True))
            reader = asyncio.create_task(_until_gone(socket))
            try:
                while (text := await _next(queue, reader)) is not None:
                    await socket.send_text(text)
                if not reader.done():
                    await socket.close(1013)  # try again later
            finally:
                reader.cancel()


async def _until_gone(socket: WebSocket) -> None:
    """Clients have nothing to say here, but this is how the server notices that a page was closed."""
    with suppress(WebSocketDisconnect):
        while True:
            await socket.receive_text()


async def _next(queue: asyncio.Queue[str | None], reader: asyncio.Task[None]) -> str | None:
    if queue.empty():
        getter = asyncio.create_task(queue.get())
        await asyncio.wait([getter, reader], return_when=asyncio.FIRST_COMPLETED)
        if getter.done():
            return getter.result()
        getter.cancel()
        return None
    return queue.get_nowait()
