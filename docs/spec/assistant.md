# The tools of an assistant

`nodoscope mcp` lets a program with a language model use Nodoscope. It speaks the [Model Context
Protocol](https://modelcontextprotocol.io) over standard input and output, so it works with every program and every
model that knows this protocol, also with models on the user's own computer. How to set it up is in [the
guide](../guide/assistant.md).

## The way of a request

    assistant ── standard input and output ── nodoscope mcp ── HTTP, 127.0.0.1 ── the server ── workers

`nodoscope mcp` is a client of [the server](http.md), as the editor is. So both have the same nodes, the same checks,
the same results in memory and the same list of runs, and one can go on where the other has stopped.

- **It starts nothing before the first call of a tool.** Many programs start all their assistants' servers together with
  themselves.
- **It looks for a running server** in `server.json` in Nodoscope's folder. If there is none, it starts one without a
  window. If a server of another version is running, the answer says so. The key is in the same file, and is only sent
  after the server has [proved](http.md#who-may-use-it) that it is ours.
- **It asks no other computer** that the user hasn't [named](http.md#files-on-other-computers). An assistant may have read
  such a path in a text of a stranger, and can't agree to it for the user.
- **When the assistant leaves, that server ends too,** unless a page is open, or something is running or being
  downloaded. Then it goes on, and [ends by itself](http.md#a-server-without-a-window) when nobody has needed it for 30
  minutes. A server that the user has started is never ended.
- **Relative paths** begin in the folder in which the assistant works: `CLAUDE_PROJECT_DIR` if that is set, and
  otherwise the current folder. If that is a folder of the system, they begin in the user's own folder. If a path isn't
  there, but its end is in this folder, the answer says so, because models like to put `C:/` in front of a name.

## The tools

| Tool | What it does | Changes something |
|---|---|---|
| `list_workflows` | Templates, workflow files in the folder of the assistant, and the last runs | no |
| `look_at_workflow` | The nodes with their settings, what is wrong or missing, and the guide of a template | no |
| `explain_node` | One node with all its settings. If no node has this name, those that it could mean. Without a name: all nodes, and how to write a workflow | no |
| `save_workflow` | Writes a workflow file for the user | a file |
| `run_workflow` | Runs a workflow, and answers with its results | a run |
| `wait_for_run` | The results of a run, or how far it is. Also of one that the user has started in the editor | no |
| `stop_run` | Stops a run. What is finished stays | a run |
| `show_result` | One picture, table or report of a run | no |
| `save_results` | Writes the [results folder](run.md#the-results-folder) | files |
| `open_editor` | Shows a workflow or a run in the user's browser | no |

Each tool has a description and annotations for the program (`readOnlyHint`, `destructiveHint`), which may ask the user
before it calls one that writes. `tools/list` is the exact list with all parameters. A parameter with `null` counts as
left out, and one that the tool doesn't have is refused.

## Naming a workflow

Wherever a tool takes a `workflow`, that is one of these:

- a template, such as `own/count-nuclei` for the user's own images, or `count-nuclei` with its samples,
- a file: a workflow, or a result that [carries one](workflow.md#results-that-carry-their-workflow),
- the id of a run,
- a new workflow as JSON, in a shorter form than [in a file](workflow.md):

```json
{
  "from": "own/count-nuclei",
  "nodes": { "smooth": { "type": "core.smooth", "params": { "size": 2 } } },
  "wires": ["background.image > smooth.image", "smooth.image > threshold.image"],
  "remove": ["sizes"]
}
```

- **`from`** names a workflow in one of the ways above. The rest changes it. Without `from`, this is the whole workflow.
- **`nodes`** are new ones. One with the name of an old one takes its place. `type` may leave out `core.`, and no
  version is needed.
- **`wires`** run from an output to an input. A new one takes the place of an old one with the same end, unless several
  can end there.
- **`remove`** names nodes that have to go, together with their wires.

## Settings

`settings` changes a workflow for this call, as [`--set`](../guide/command-line.md#run-a-workflow) does:

| | |
|---|---|
| `{"threshold.adjust": 0.9}` | A setting of a node. Names from the editor work as well, `{"Threshold.Adjust": 0.9}`, and so does the type of a node if there is only one of it |
| `{"threshold": {"adjust": 0.9}}` | The same |
| `{"threshold.adjust": null}` | The usual value again |
| `{"scale": "run"}` | Switches a node on. `"bypass"` passes its input on, and `"mute"` leaves it out together with all that needs it |
| `{"plots.areas": "plots.gpkg"}` | Plots from a file, where the workflow waits for a person to draw them. The node becomes *Load regions*, and its wires stay |
| `{"plots": {"type": "load_regions", "params": {…}}}` | Another node in the place of this one |

**New settings switch their node on** if it is switched off, unless the same call says something else about it. The
answer says so.

## What only the user knows

Two things need new nodes in most workflows, and small models fail if they have to put these together. So `run_workflow`
takes them as parameters, and the nodes come by themselves. Both may also stand in `settings`.

**`pixel_size`**, such as `0.65 um`, as the user has said it. It goes to all *Set scale* nodes and switches them on. If
there is none, one comes right behind each node that loads images. What can mean two sizes, such as `1,200 nm` or
`0.65 x 0.7 um`, is refused.

**`ground_truth`**: a file, a folder or a list of files in which a person has marked or counted the objects. The endings
say what they are:

| Files | What comes into the workflow |
|---|---|
| Label images or masks | *Load labels*, *Measure objects* and *Compare with ground truth*. If the workflow measures an area and no objects, *Load labels* and *Compare areas* |
| Objects marked in another program: COCO, YOLO, Pascal VOC, LabelMe, map files, or a CSV file with places | *Load objects* and *Compare with ground truth* |
| A table with a count for each image or plot | *Load table* and *Compare with manual counts*. *Fit to counts by hand* takes them as well, if it is there |

If the workflow has such a comparison already, it gets the new files instead of the old ones, and *Count by hand* isn't
needed any more. The report shows the comparison, and so do the pictures of *Draw objects*. The nodes are called `truth`,
`outlines` and `check`, so `{"truth.objects": "values"}` in `settings` is about them.

## Answers

All answers are text, except for pictures (PNG or JPEG). Refusals say what is wrong and what to do about it.

- **Every number is there that somebody may ask for.** Models calculate badly, so a table comes with the sums, means and
  extremes of all its rows, also for each group, such as a treatment. Numbers have four digits. The files have all of
  them.
- **An answer about a run says how good it is:** *Validated* or *Not validated*, and how somebody could check it. It
  says how large a pixel is and who says so, repeats all warnings, names the images that failed, and says what to do
  about it.
- **What a check says about each image is part of the answer,** and not only the sums. A model that saw only these made
  up the rest.
- **Words are explained where they stand,** such as `count_bias` below the numbers of a check.
- **Answers are short.** At most 6,000 characters, 10 rows of a table with more than 15 that nobody has asked for, and
  pictures with 1,024 pixels. `show_result` shows other rows, sorts, and enlarges a part of a picture.
- **An answer comes after 45 seconds at the latest,** unless the assistant asks for more time, because some programs
  give up after a minute. If a run needs longer, the answer says how far it is, and `wait_for_run` goes on waiting.
  Programs that show progress get it in between.
- **If the program cancels a call of `run_workflow`,** the run is stopped.

## What an assistant can't do

- **Count by hand, or draw plots.** Only a person can, in the editor. Points and areas in a workflow that an assistant
  writes are refused, so nothing is called validated because a language model has looked at a picture. If the plots are
  in a file already, nobody has to draw them. So wherever a node waits for a drawing, the answer has the setting that
  takes them from a file.
- **Download or install something.** The user does that with a click in the editor, which says how large it is and which
  licence it has.
- **Replace files by the way.** Results go into a new or empty folder, and a workflow into a new file. With `replace`,
  they can take the place of earlier results or of another workflow, and never of any other file.
- **Run code.** A workflow is data.

It can open every image and table that the user can open, and what it looks at goes to its model. The [page about
privacy](../guide/privacy.md#if-you-connect-an-ai-assistant) says so to the user.
