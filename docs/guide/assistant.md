# Let an AI assistant do it

Claude, Codex and many other assistants can work with Nodoscope for you, and so can a language model on your own
computer. You say what you want to know. The assistant chooses a workflow, changes settings, looks at the pictures and
tells you the counts.

- **Every number comes from Nodoscope.** The assistant uses the same program as you do, and only passes on what it says.
- **You can look at everything.** Each result opens in the editor, with its workflow and all pictures.
- **Only a person can check a count.** The assistant can't count by hand for you, so it has to say that a result isn't
  validated, until you or somebody else has [counted a few images](count-by-hand.md).

## Connect it once

1. In the editor, choose **Connect an AI assistant…** in the menu **File**.
2. Choose your program. You see what to copy, already with the right places on your computer.
3. Copy it to where your program wants it, as in this table.
4. Start the program again, and ask: "What can you do with Nodoscope?"

| Program | What you do |
|---|---|
| Claude Code, Codex | Copy the line into a terminal, and press Enter |
| VS Code | Press <kbd>F1</kbd>, choose "MCP: Add Server" and then "Command (stdio)", and enter the line |
| LM Studio | Click **Add to LM Studio**. Or choose "Install" and then "Edit mcp.json" in its tab "Program", and copy the text into this file |
| Claude Desktop | In the settings, choose "Developer" and then "Edit Config", and copy the text into this file |

Every other program works as well if it knows the [Model Context Protocol](https://modelcontextprotocol.io) (MCP).

`nodoscope mcp` prints the same in a terminal, or `uvx nodoscope mcp` if you start Nodoscope with `uvx nodoscope`.

## What to ask

Say where the images are, what you want to count, and how large a pixel is, if your files don't say it.

> How many seeds are in each photo in C:\photos\seeds? Show me two photos with the outlines.

> The folder cells has images of cell nuclei. A colleague has marked every nucleus by hand, as label images in the
> folder marks. How good is the automatic count?

> I have counted some of these photos myself, see counts.xlsx. How far off is the automatic count?

> How green is each plot in field.tif? The plots are in plots.gpkg, and trial.xlsx says which plot had which treatment.

> Leave out everything that is smaller than 50 µm². One pixel is 0.65 µm wide.

> Open this in the editor, so that I can count some images by hand.

> Save the results in the folder "results July".

What the assistant has run is also in the editor, in the panel **Runs**. And it can go on with what you have run there.

## Look at it yourself

- **Look at some pictures before you use a count.** Ask the assistant to open the result in the editor, and go through
  your images. You see at once whether the outlines are right, and the assistant may not.
- **Take the numbers for a paper from the report or the tables,** and not from the talk. Language models make mistakes
  when they put numbers into sentences of their own. In one of our trials, a small one wrote that 11 % of the nuclei
  were missed. The table in front of it said 57 of 565, which is 10 %.
- **Read what it says about the size of a pixel.** Nodoscope tells it which size was used, and whether your files or
  somebody else has said so. All lengths and areas depend on it.

## A model on your own computer

With a program such as LM Studio, the language model runs on your computer, and nothing leaves it. The model has to be
able to use tools.

We tried a small one, Qwen 3.5 with 4 billion parameters, on a laptop with 16 GB of memory. Besides the memory for
Nodoscope, it needs 4 GB, and one to three minutes for a question. In our last test, seven of its eight answers had the
right numbers. But we had improved Nodoscope with most of these questions. Of those that were new, it had two of four
right at the first try. Once it used another size of a pixel than the user had told it, and once it read a size from a
chart, although it is told not to. So ask simple questions, one after the other, and look at the pictures.

## What leaves your computer

Nodoscope sends your images nowhere. But whatever the assistant sees goes to its language model, and with Claude or
Codex that runs on the computers of its maker. That is your question, the names of files, tables, and every picture that
it looks at. An assistant can open all images and tables that you can open.

If your images are confidential, ask whoever is responsible for them first, or use a model on your own computer.

## If something is wrong

- **The assistant doesn't know Nodoscope:** start its program again. If Nodoscope is in another folder now, or if you
  have a newer version from a zip file, connect it once more.
- **Two versions:** if the assistant says that another Nodoscope is still running, close that one first.
- **It doesn't find your images:** give it the whole path of the folder.
- **You use `NODOSCOPE_HOME`:** set it before you type `nodoscope mcp`. Then the lines have it in them.
- **Something else:** what went wrong is in `logs/assistant.log` and `logs/server.log` in [Nodoscope's
  folder](install.md#where-it-keeps-its-files).

To take the connection away, type `claude mcp remove nodoscope`, or delete the part with the name `nodoscope` from the
file of your program. For Codex, that is `config.toml` in the folder `.codex`.

Which tools the assistant has, and how they work, is [described here](../spec/assistant.md).
