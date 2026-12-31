# Specifications

The formats that other programs may rely on. The Python models in `packages/nodoscope/src/nodoscope/contracts/` are the
source. [schema.json](schema.json) and the types of the editor are generated from them, and a test fails if they differ.

| | |
|---|---|
| [workflow.md](workflow.md) | The workflow file, and how results carry it |
| [nodes.md](nodes.md) | How a node describes itself, and how items reach it |
| [artifacts.md](artifacts.md) | Images, labels, objects, regions and tables on disk |
| [models.md](models.md) | The card of a model: what a trained network needs, what it finds, and who may use it |
| [worker.md](worker.md) | Messages between the server and a worker |
| [run.md](run.md) | The cache, the events of a run, and the run record |
| [http.md](http.md) | The routes of the server, who may use them, and what it tells by itself |
| [assistant.md](assistant.md) | The tools with which an AI assistant works |

**To change a format:** change the model, then the page here, then run `uv run python scripts/generate.py`, then the
code. A change to the workflow file also needs a higher format number, a function in `MIGRATIONS`, and a test with an old file.
