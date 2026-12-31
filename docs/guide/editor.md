# The editor

A workflow is a drawing of what happens to your images. Each box, a *node*, is one step. The lines, or *wires*, say
which result goes where. If you know ComfyUI, you know most of this already, and also most of the keys.

![Three nodes that are joined by wires: Load images, Threshold and Clean up. Each has its settings, and below them a picture of what it made. Every object has a colour of its own](../images/nodes.webp)

## Build a workflow

- **Add a node:** double-click the canvas and type what you want to get, such as "count" or "Excel". The panel **Nodes**
  at the left lists [all of them](https://nodoscope.github.io/nodoscope/nodes/).
- **Join two nodes:** drag from the point at the right of one to a point at the left of the other. Those that fit grow,
  and the others fade. [What travels on the wires](files.md#what-travels-on-the-wires)
- **Find what fits:** drop a wire on the empty canvas. You get a list of the nodes that can use it.
- **Put a node in between:** right-click a wire and choose **Put a node in between**.
- **Go back:** <kbd>Ctrl</kbd>+<kbd>Z</kbd> undoes everything, as often as you like.

![The search for nodes. Somebody has typed count. At the left is a list of nodes, and at the right is what the first one needs, gives and does](../images/search.webp)

**What does this node do?** Right-click it and choose **What it does**, or press <kbd>I</kbd>. **More about it in the
manual** at the end leads to [its page here](https://nodoscope.github.io/nodoscope/nodes/).

![The panel at the left explains the node Threshold: first what it does, and then each of its settings](../images/what-it-does.webp)

**One workflow fits one image or thousands.** A node runs once for each image that you have chosen. Some need all of
them together, such as *Summarise*, which makes one table with a row for each image. You don't have to set anything for
that.

## What the signs mean

| Sign | What it means |
|---|---|
| **Running** | It works. A bar shows how many images are done |
| **Done** | The result is there. With the note "Nothing has changed since", it is from an earlier run |
| **Done, with a warning** | Click on the sign to read what looks wrong |
| **Will run next time** | Something before it has changed, so its result is old |
| **Waits for you** | Somebody has to draw or count something there. The rest runs without it |
| **Can't run yet** | A wire or a setting is missing. Click on the sign to read which one |
| **Failed** | The message says for which image, why, and what to do. The other images go on |
| **Skipped** | A node before it has failed |

**Only what has changed runs.** If you change a setting in the middle of a workflow, everything before it keeps its
result. That is still so tomorrow, and if you undo the change, the old results are back at once.

## Leave a step out

Right-click a node, or press the button with the three dots.

- **Bypass** passes on what comes in, as if the node weren't there. Good for steps that not all images need, such as
  *Subtract background*.
- **Mute** switches a node off, together with everything that needs it.
- **Collapse** makes it small. So a large workflow stays clear.

Select several nodes and press <kbd>Ctrl</kbd>+<kbd>G</kbd> to put a frame around them, with a title. **Add a note**
writes a text on the canvas. Notes also appear in the panel **Guide**, for whoever uses your workflow after you.

## The viewer

It shows what a node has made: the image, what was found in it, and the table with all values. Click the picture in a
node to open it.

- Click an object in the picture, and its row is marked. Click a row, and you see the object.
- The colours below the picture are the classes. Click on one to hide it.
- **Brightness** makes dark images visible. It changes only what you see, and no measurement.
- **Measure a length** says how long something is.
- <kbd>H</kbd> hides what was found, and shows it again. That is the quickest way to see whether an outline is right.

The panel **Runs** has your earlier runs. **Open the workflow as it was then** brings one of them back, with its
results.

## Keys

On a Mac, <kbd>Ctrl</kbd> is <kbd>⌘</kbd> and <kbd>Alt</kbd> is <kbd>⌥</kbd>. The same list is in the editor, under
**Help** or with <kbd>F1</kbd>, and so is this manual. You can read it without the internet.

<!-- keys -->

Everything works without a mouse. The arrow keys go from node to node, <kbd>Enter</kbd> selects one, and
<kbd>Shift</kbd>+<kbd>F10</kbd> shows what you can do with it. <kbd>F6</kbd> goes from one part of the window to the
next.

Do you dictate text, or press keys by mistake? A switch in **Help** takes away all keys that are only a letter or a
sign. Each of them also has a button.
