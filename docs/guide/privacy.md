# Privacy

**Nodoscope never sends your images anywhere.** It has no account, no cloud, and nothing that reports what you do. There
is no exception to that, and nothing to switch off.

## When it uses the internet

| When | What | From |
|---|---|---|
| At the first start, and for a newer version | Nodoscope itself, Python and libraries | pypi.org, github.com, astral.sh |
| After you have clicked on **Download** or **Install** | A model, sample images or OpenDroneMap | Their publishers, such as huggingface.co, zenodo.org and github.com. The button says how large it is, and what licence it has |

That is all. Some libraries inside would like to tell their makers that somebody uses them. They are kept from it.

Models, sample images and OpenDroneMap have to be exactly the files that we have tested. Otherwise they aren't used. The
zip file checks the libraries in the same way. With `uvx`, you get exactly the versions that we have tested.

## Who can open the editor

The editor is a page in your browser, but its server runs on your computer and answers only to it (127.0.0.1). Other
computers in your network can't reach it. Other websites in your browser and other users of the same computer can't
either, because it asks for a key that only you have, and that is new each time. If you share a computer with people whom
you don't trust, read [what stays possible](../../SECURITY.md).

## If you connect an AI assistant

Nobody has to, and Nodoscope never does it by itself. But if you [let an assistant work with it](assistant.md), then
what the assistant sees goes to its language model: names of files, tables, and the pictures that it looks at. With
Claude or Codex, the model runs on the computers of its maker. With a model on your own computer, nothing leaves it.

An assistant can open all images and tables that you can open.

## What is in the files that you pass on

A report, a chart, a table or a map holds the workflow that made it. So others can repeat your work. That workflow has:

- the steps and all their settings, also notes and texts that you have typed,
- the names of your images, but never the folders in which they are,
- plots and points that you have drawn. **On a map, these are coordinates of your field.**

`run.json` also lists the names of all files, the versions of the program and what kind of computer you have. A map, a
GeoPackage and a GeoJSON file of a map say where the field is. If that is a secret, pass on the tables and charts only,
or draw on a photo instead of a map.

A problem report has no images and no folders either. It is a text that you can read before you send it.

## What others' files can do to you

- **A workflow of somebody else:** it can't run programs, and can't send your images anywhere, because it is only a
  description of steps.
- **Files on other computers:** a workflow can name a folder on any computer, such as `\\server\photos`. If Nodoscope looked
  there, Windows would introduce you with a proof of your password. So it asks you first, above the workflow. Choose
  **I know it** only for a computer that you know, such as the file server of your lab.
- **A table:** a text that begins with `=` would be a formula in Excel. In CSV files, Nodoscope puts a `'` in front of it.
- **A map:** it can name addresses on the internet that a program would open. Nodoscope doesn't follow them.
- **A model:** an ONNX file is data. Files of PyTorch can run any program, and are never opened. The same goes for a
  network that keeps its numbers in other files.

## Delete everything

Results, models and logs are in [one folder](install.md#where-it-keeps-its-files). Your own images are never copied
there, unless you have dropped them on the page instead of choosing them on a node.

Have you found a hole? [SECURITY.md](../../SECURITY.md) says how to tell us.
