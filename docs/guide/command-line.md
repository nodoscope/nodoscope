# Without the editor

Build a workflow in the editor, and run it for any number of folders with one line each. Everything on this page works
in PowerShell and in the terminal of macOS and Linux. If you have installed nothing but uv, type `uvx nodoscope` instead
of `nodoscope`.

## Run a workflow

    nodoscope run "Count seeds.nodoscope.json" --set images.source="field 1" --out "field 1 results"

- The workflow can be a file, a result that [carries its workflow](results.md#open-a-result-again), or a template:
  `count-nuclei` with its samples, or `own/count-nuclei` for your own images. The page of each
  [template](https://nodoscope.github.io/nodoscope/templates/) has its line.
- `--set` changes a setting for this run: the name of the node in the file, a dot, and the name of the setting. The
  [page of a node](https://nodoscope.github.io/nodoscope/nodes/) lists its settings at the end. The names of the nodes
  are in the workflow file, below `"nodes"`. Names from the editor work as well: `--set "Threshold.Adjust=0.9"`.
- `--set scale=run` switches on a node that is switched off, and `--set scale=bypass` switches it off. A new setting
  switches its node on as well.
- `--set plots.areas=plots.gpkg` takes plots from a file, where a workflow waits for somebody to draw them.
- `--out` names the folder for the results. It has to be new or empty, or you add `--overwrite`.

More that you may need:

| Option | What it does |
|---|---|
| `--only photo_7` | Only this image. The record says so |
| `--mute report` | Leave out a node, and everything that needs it |
| `--continue-without-failed` | If images can't be read, finish without them. The record names them |

What was calculated before isn't calculated again, whether in the editor or here.

## Many folders

In PowerShell:

    foreach ($folder in Get-ChildItem "C:\photos" -Directory) {
        nodoscope run count.nodoscope.json --set images.source="$($folder.FullName)" --out "results\$($folder.Name)"
    }

On macOS and Linux:

    for folder in ~/photos/*/; do
        nodoscope run count.nodoscope.json --set images.source="$folder" --out "results/$(basename "$folder")"
    done

A program sees from the exit code how it went: 0 is good, 1 means that something failed, 2 that the workflow or a
setting has a problem, and 130 that somebody has stopped it.

## Other commands

| Command | What it does |
|---|---|
| `nodoscope` | Opens the editor. With `--no-browser`, it only shows the link |
| `nodoscope edit "Count seeds.nodoscope.json"` | Opens the editor with this workflow, or with a result that carries one |
| `nodoscope check <workflow>` | Looks for problems, and runs nothing |
| `nodoscope nodes` | Lists all nodes. `nodoscope nodes threshold` explains one |
| `nodoscope model` | Lists the models, downloads one, or adds your own |
| `nodoscope sample` | Lists the sample data, or downloads it |
| `nodoscope program` | Lists other programs that nodes need, such as OpenDroneMap, or installs one |
| `nodoscope doctor` | Checks this computer, and says what to do about each problem |
| `nodoscope mcp` | Says how an [AI assistant](assistant.md) can work with Nodoscope for you |

`--help` after any of them says more.

## Settings of the computer

| Variable | What it does |
|---|---|
| `NODOSCOPE_HOME` | Another folder for results, models, samples and logs |
| `NODOSCOPE_NODEODM` | The address of an OpenDroneMap service that runs already, such as `http://127.0.0.1:3000` |
| `DOCKER_HOST` | Another Docker than the usual one |

## From other programs

A workflow is a JSON file that [is described here](../spec/workflow.md), and so is
[`run.json`](../spec/run.md#the-run-record), the record of a run. The editor talks to a server on your computer, and
[scripts can do that too](../spec/http.md).
