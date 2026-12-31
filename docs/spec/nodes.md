# Nodes

`python -m nodoscope_sdk.inspect <package>` imports a pack in its own environment and writes `nodes.json`. The server and the
editor read only that file. They never import the pack.

Inputs, outputs and settings come from the Python function:

| In the code | Means |
|---|---|
| `image: Image` | Input. The node runs once per item |
| `images: Collection[Image]` | Input. The node runs once and gets every item |
| `tables: Several[Table]` | Input for any number of wires. The node runs once and gets what each of them brings |
| `image: Image \| None = None` | Optional input. Works with `Collection` and `Several` too |
| `file: Annotated[File, Picker(".tif", ".png")]` | Input that can also be chosen on the node |
| `model: Annotated[Model, Models("detect")]` | A trained network, which the user chooses on the node. See [models.md](models.md) |
| `sigma: float = 1.0` | Setting with a default |
| `width: float` | Setting that the user has to set. Without it, the check fails |
| `most: float \| None = None` | Setting that can stay empty |
| `sigma: Annotated[float, Slider(0, 20, unit="px")] = 1.0` | Setting with limits and a unit |
| `method: Literal["otsu", "li"] = "otsu"` | Choice |
| `column: Annotated[str, Column("objects")] = "area_px"` | A column of the input `objects`. With `Column("objects", numbers=True)` only one that holds numbers |
| `kinds: Annotated[list[str], Classes("model")] = ()` | Some of what the model of the input `model` can find |
| `score: Annotated[float \| None, OnCard("model", "score")] = None` | As long as it is empty, `score` on the card of this model counts. The editor shows it |
| `areas: Annotated[list, Draw("areas", on="image")]` | Areas that the user draws on the image of the input `image` |
| `points: Annotated[list, Draw("points", on="image")]` | Points that the user sets there |
| `story: Story` | No input: the node is told [how its inputs were made](#a-node-that-tells-how-a-result-was-made) |
| `-> Labels` | One output, named `labels` |
| `-> Expand[Image]` | One item in, several out |
| `-> Result`, a `NamedTuple` | One output per field |

The docstring becomes the help text. Its first paragraph describes the node, wherever there is little space. The editor shows the
rest on *What it does*, and the documentation has a page for each node. Both know paragraphs, points that begin with `- `, and words
in `**bold**`. The name of another node becomes a link to it. Lines under `Args:` describe the settings and inputs.

`@node(..., saves=True)` puts the outputs of type `File` into the results folder. `device="gpu"` asks for the graphics card.
`cite=(...)` and `method=(...)` hold what a paper should say about the node, see [below](#sentences-for-a-paper).
`program="opendronemap"` says that the node needs this program, so the editor offers to install or start it. With conditions in
front, such as `"[photos!=1] opendronemap"`, it is only needed then. `ctx.program` says where it is: the `address` of its
service, or the `folder` where it is installed, together with a folder for unfinished `work`. Packs can't bring their own.

**Nodes that use all processors,** or much memory, say how many of their tasks may run at the same time: `@node(..., at_once=2)`.
All nodes with such a limit wait for each other and share the processors. `ctx.threads` says how many threads a task should use.

**Nodes that wait for somebody who draws or counts** stop those after them, because there is nothing yet that these could work
with. A node that only makes its input better can let it pass until then: `@node(..., passes=True)`. As long as something is missing
that a person has to draw or count, the nodes after it get its first input of the same type, as if it were bypassed. So a map shows the
trees that a model has found, and their number gets better once somebody has counted a few.

**Nodes that learn from what a person has counted or marked** say from which input: `@node(..., learns=("manual",))`. Who learns
from ten counts gets these ten right, and a comparison with the same ten would say that all is well. So the editor warns if a node of
the category "Check" comes after such a node and uses the same data, also if these have gone through other nodes first. A report
doesn't call such a result checked: in the [story](#a-node-that-tells-how-a-result-was-made), the step of the check has the name of
the other node in `used_by`.

**What takes long to load** can stay in memory for the next task: `ctx.keep(key, make)` calls `make()` only if nothing is there
under this key. It is let go after a minute without use, if a worker keeps more than two things, or if another worker needs the
graphics card. The next tasks of such a node go to the worker that has it.

## How items reach a node

Every wire carries a collection: items, each with a key such as `photo_01`.

1. **Per item.** A node that asks for `Image` runs once per key.
2. **All at once.** A node that asks for `Collection[Image]` runs once. Its result has the key `all`. That stays so if it also
   has an optional file, chosen on the node, such as the ground control points for a map.
3. **Two inputs or more** are matched by key: the image `photo_01` meets the labels `photo_01`.
4. **A single item is reused.** If a collection has exactly one item, it meets every key of the others: a file with all plots,
   for example, whatever it is called. But what is left of several items stays what it is. If somebody has counted only
   `photo_03`, the points meet only `photo_03`, and so does a single mask with this name.
5. **A key without a partner is an error** for that key, and the message names it.
6. **Expanding.** A node that returns `Expand` gives its results the keys `photo_01/<name>`. If it gets everything at once, the
   keys are just the names. So it can leave some of its items out and give on the others under their own names, as *Leave
   out overlapping photos* does.

An item runs as soon as its inputs exist. Nothing waits for the whole collection unless rule 2 or 4 needs it.

**An input of the type `Several`** follows rule 2 for each of its wires. `for wire in tables:` gives one collection after
the other, which also knows the `title` of the node where the wire begins, and the `label` of its output if the node has more
than one. They come in the order in which the user connected them, which is the order in the workflow file. The same wire
twice counts once. A wire from a node that is muted or `open` ([run.md](run.md)) isn't there.

## What the user draws

The value of a setting of the kind `areas` or `points` is a list of sheets (`Sheet` in [schema.json](schema.json)). The node
gets them as plain JSON, but only those for its item. So a drawing on one image doesn't make the others run again.

```json
[
  { "crs": "EPSG:25830", "areas": [
    { "name": "Block 1", "corners": [[449301.2, 4094872.9], [449361.0, 4094880.1], [449358.8, 4094898.7], [449299.0, 4094891.6]],
      "plots": { "rows": 4, "columns": 16, "between_rows": 1.0, "names": "101" } } ] },
  { "item": "photo_07", "size": [4000, 3000], "points": [[812.5, 1290.0], [1077.0, 1311.5]] }
]
```

- **Places** are map coordinates if the sheet has a `crs`. They stay on the same spot of the ground on another map, such as
  that of the next flight, whatever its projection and pixel size. Otherwise they are pixels of an image with the given `size`.
  An image of another size is an error, because nobody knows where the places are on it.
- **`item`** names the image that a sheet belongs to. Without it, the sheet belongs to every image.
- **Nothing yet**: as long as nobody has drawn anything, the node is `open`, unless the setting is optional.
- **Areas**: otherwise the node runs for every image, and has to say what it does if nothing is drawn on one.
- **Points**: the node runs only for images with a sheet. An empty sheet means that somebody has looked and found nothing. No
  sheet means that nobody has looked. The same goes for regions: those without a point count as nothing only if `none` has
  their name. Points on images that the node doesn't get any more aren't used. The check says so (`points_unused`), or the
  run if the names are known only then.
- **Plots.** The corners of a divided area go around it. The first row lies between the first corner and the second one, and
  the first plot is at the first corner. The lines between the plots divide opposite sides evenly, so an area that is a bit
  skewed keeps its shape. `tests/shared/plots.json` holds examples that the nodes and the editor are both tested with.

## Sentences for a paper

`method=(...)` holds sentences for the methods section of a paper, in English and in the past tense. `cite=(...)` holds the
DOIs of what the node is based on, or the address of a page if there is no DOI.

```python
@node(
    id="mypack.smooth", version="1.0.0", name="Smooth", category="Prepare",
    method=(
        "[kind=median] Images were smoothed with a median filter ({size}).",
        "[kind=mean] Images were smoothed with a mean filter ({size}).",
        "[mask] Pixels outside of the given areas stayed as they were.",
    ),
    cite=("[kind=median] 10.1109/TASSP.1979.1163188",),
)
def smooth(ctx: Context, image: Image, mask: Labels | None = None, kind: Literal["median", "mean"] = "median",
           size: Annotated[int, Number(1, 99, unit="px")] = 5) -> Image:
```

- **Conditions** stand in front, and all of them have to be true: `[size=5]`, `[size!=5]`, `[size]` if the setting has a value
  or the input a wire, and `[!size]` if not. `inspect` refuses names and choices that the node doesn't have.
- **`{size}`** is replaced by the value as people read it: the label of a choice, a number with its unit, the name of a model.
  `{count}` is the number of items that the node ran for. A sentence that shows something without a value is left out.
- **An input that takes all items at once** (`photos: Collection[Image]`) stands for their number: `{photos}` and `[photos!=1]`.
- A setting that is empty because the card of a model has a value (`OnCard`) has that value here, too.
- A node without sentences appears as "Name (id version) was used.", unless its category is `Output`.

The run record holds the text of all nodes with numbered references. Nodoscope itself is the first of them, and the cards of
the models and the sample data have theirs as well. The program puts the text together. No language model takes part.

## A node that tells how a result was made

A node with an argument of the type `Story` gets everything that happened before it: for each node its settings, warnings,
failed and left out items, and its sentences for a paper, and also the input files with their hashes, the versions and the
computer. This is meant for reports. Such a node waits until every node before it has finished with all of its items, and
runs again if any of this changes, for example the title of a node. The story holds no folders. In `waiting` are the checks that are
connected to the node, but can't run before somebody draws or counts, and what has to be pressed on which node for that.

## When an item fails

The other items go on. What depends on the failed item is skipped, and names the node where the trouble began, which may be
several nodes before. A node that needs every item (rule 2) then doesn't run and is marked *incomplete*, with the names of
the missing items, until the user chooses to continue without them. That choice is about these items, not about a node: it
holds for every node that lacks them, and if another item gets lost, the user is asked again. The run record keeps the
choice, and the node says what it was made without. If none of its items exist, there is nothing to continue with, and the
node is skipped.
