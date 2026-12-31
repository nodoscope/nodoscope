# The server

`nodoscope` starts a server on the user's own computer. The editor is one of its clients, and scripts can be others. All
routes speak JSON, except those that return a picture or a file. The formats are in [schema.json](schema.json).

## Who may use it

The server listens on 127.0.0.1 only. That isn't enough, because every website can send requests to this address, and
several people may work on one computer. So every request passes three checks:

| Check | Against | If it fails |
|---|---|---|
| `Host` is `127.0.0.1`, `localhost` or `[::1]`, with any port | Websites whose name suddenly points to this computer (DNS rebinding) | 403 `stranger` |
| `Origin` is the server itself, and `Sec-Fetch-Site` is `same-origin`. For pages, it may also be `none`: somebody has typed the address, or clicked it in a mail. Programs send neither header | Other websites, and links in mails and PDF files | 403 `stranger` |
| The key, as the cookie `nodoscope-<port>` or as `Authorization: Bearer <key>`. Only for `/api/` | Other users of this computer | 401 `locked` |

The key is new at each start. It is in the file `server.json` in Nodoscope's folder, together with the port and the number of
the process, and only the user can read this file. `/?key=<key>` turns it into the cookie. The program opens the browser with an
*invitation* instead, which works once and for two minutes, because other users can see the arguments of running programs.

**Is this server ours?** Another user could wait at the port where a server was before, and collect keys. So a program sends no key before
`GET /api/proof?of=<any text>` has given the right answer. That needs no key, and the answer is an HMAC with SHA-256 over the port and
the text. Only somebody who knows the key can calculate it. `Client.is_server()` does this.

**No address names a file.** Every website can send somebody to an address on this computer. So the page knows only `?run=<id>` and
`?handover=<id>`, and forgets them at once.

`/` is the editor, and `/manual/` the documentation. Both need no key, because they hold nothing of the user. The browser may
run only scripts that come with Nodoscope. The manual has some inside its pages, which are allowed one by one by their
SHA-256, and its scripts may load files of the manual but can't ask `/api/`.

## Errors

Everything that isn't a success has a body with `message`, `hint` and `code`. Message and hint are written for the user.

| Status | Code | |
|---|---|---|
| 400 | `trouble` | The user can solve it. The message says how |
| 400 | `cannot_run` | Nothing in this workflow can run |
| 400 | `another_computer` | The path leads to a computer that the user hasn't named yet. [See below](#files-on-other-computers) |
| 400 | `bad_file` | The file holds no workflow that this version can read |
| 401 | `locked` | The key is missing or wrong |
| 403 | `stranger` | Another website sent this |
| 404 | `gone` | Unknown, or forgotten: the server keeps the results of a few runs in memory |
| 409 | `exists` | A file with this name is there already. Repeat with `replace` to replace it. Or another model has this name |
| 409 | `not_empty` | The folder isn't empty. Repeat with `replace` to replace earlier results in it |
| 409 | `outdated` | A newer check of the same client has replaced this one |
| 409 | `busy` | The server goes on, because somebody needs it |
| 422 | `bad_request` | The request doesn't have the expected format |
| 413 | | The body is over 64 MB. This one is plain text, because it is refused before anybody reads it |
| 500 | `broken` | A mistake in Nodoscope. Details are in `logs/server.log` |

## Checks, runs and results

| Route | |
|---|---|
| `GET /api/nodes` | All nodes, their categories, which types can be connected, and where the manual has its pages |
| `POST /api/check` | Problems of a workflow, and the state of every node: what the cache has, what would have to run |
| `POST /api/runs` | Put a run into the queue. Blocked nodes are left out. The history forgets a `quiet` one |
| `GET /api/runs` | The queue and the last 100 runs, newest first |
| `GET /api/runs/{id}` | A run and the state of its nodes |
| `GET /api/runs/{id}/events?after=N` | What happened after event N |
| `GET /api/runs/{id}/record` | What the [run record](run.md#the-run-record) of a finished run would say, without the files that it made |
| `GET /api/runs/{id}/workflow` | The workflow as it was when the run was started |
| `POST /api/runs/{id}/stop` | Stop it, or take it out of the queue |
| `POST /api/runs/{id}/save` | Write the results folder ([run.md](run.md)) |
| `GET /api/results/{id}/item?key=` | What every node made of one item. `id` is a run or the `results` of a check |
| `GET /api/results/{id}/nodes/{node}/items` | Names and states of all items of a node, and which nodes warn about them |
| `GET /api/results/{id}/nodes/{node}/file?artifact=` | Download a file. Most kinds [carry the workflow](workflow.md#results-that-carry-their-workflow) |

**Which check is the newest.** A newer check of the same `client` ends the older one, which then answers `outdated`. Requests
can overtake each other, so a page counts its checks, and the one with the highest `number` counts, whenever it arrives.
Without a number, a check is newer than all that arrived before it.

**What is kept.** The results of a check stay in memory until the same `client` checks again. A page names the check that it
shows now in `after`, so this one stays until the page has the newer one.

**Older results.** A changed setting makes results out of date, but they are still good for comparison. So for every item
without a result, a check looks at those in `after`, takes over what a node with the same name and type had made there,
or had taken over itself, and gives it as `older`. A run belongs in `after` if the workflow was changed while it was
working: no check has seen its results. When such an older result is downloaded, it carries the workflow that made it.

**Quiet runs.** When somebody has chosen files, the editor runs the node that reads them, so that the first image can be seen at
once. Nobody asked for this run, so it has the mark `quiet`: the history doesn't keep it, and the editor says nothing when it is
done, only if a file can't be read.

**Which item.** `key` finds the item with this name. Without a key, or if no node has it any more, the answer is about the
first item and names it. A node with only one item shows it for every key, such as a table for all images, but not if it is what was
left of several. If the item was cut into several (`photo_01/tile_003`), the first of them counts, and for a piece the whole
counts where a node knows no pieces. A node that takes all items can have something for some of them only, as *Load objects*
does if there is no file for one. Its output is then empty for the others.

**The items of a node** are those that it ran for. If it ran once and made several, such as the pieces of a map or the photos
that it has left, they are what it made.

## Pictures and tables

`id` is the id of an artifact that the server has mentioned before. The same id always means the same content, so the
browser keeps the answers for good. A new version of Nodoscope may draw them differently, so the editor adds
`v=<pictures>` from the `hello` message to every address. Pictures are made in a process of their own.

| Route | |
|---|---|
| `GET /api/artifact/describe?id=` | Size, number of levels, channels and their brightness, whether there are gaps, of maps the longitude and latitude of some places, and of labels with several classes their names, colours and numbers of objects |
| `GET /api/artifact/tile?id=&level=&x=&y=` | 512 × 512 pixels. Also `channel`, `low` and `high`, and for labels `hide=1,3`, the numbers of classes that aren't shown. In level n, one pixel covers 2ⁿ pixels of the image |
| `GET /api/artifact/preview?id=&size=&part=` | The whole image, at most `size` pixels wide and high. Or only the part `left,top,right,bottom`, given as shares of its width and height from 0 to 1 |
| `GET /api/artifact/page?id=` | A web page that a node has made, for a frame. It can't run scripts or load anything. Its links may open a new tab |
| `GET /api/artifact/rows?id=&offset=&limit=` | A part of a table. Also `sort` and `down`. `around=<number of a row>` instead of `offset` gives the page that this row is on |
| `GET /api/artifact/column?id=&name=` | All values of one column |
| `GET /api/artifact/points?id=` | x and y of every object, in pixels: 32-bit floats, little-endian |
| `GET /api/artifact/shapes?id=&box=&limit=` | Outlines that touch the box `left,top,right,bottom` |

**The format of outlines.** One line of JSON, `{"rings", "points", "more"}`, padded with spaces so that its length including the line
break is a multiple of 4. Then, little-endian: for each ring the number of its row (32-bit), `rings + 1` numbers that say
where the points of each ring begin and the last one ends (32-bit), and x and y of all points (32-bit floats). An object
with holes or in several pieces has several rings.

## Files and workflows

| Route | |
|---|---|
| `GET /api/places` | Folders to start from: desktop, pictures, drives, samples |
| `GET /api/files?folder=&endings=.tif,.png` | What is in a folder, and how many files of which other kinds. `named=true` if the user has typed this path: then its computer is known from now on |
| `PUT /api/computers/{name}` | The user knows this computer |
| `GET /api/files/first?of=&folder=&endings=` | The first file that a setting of a node means: a file, a folder, a pattern or sample data. `folder` is where relative paths begin. `null` if there is none |
| `GET /api/files/picture?path=&size=` | A small picture of an image file |
| `POST /api/uploads` | A new folder for files that were dropped on the page. With `keep=false`, it is deleted when the server starts again, or when its model has been added |
| `PUT /api/uploads/{id}/{name}` | One file. The body is its content |
| `POST /api/open-folder?path=` | Show a folder in the file manager |
| `POST /api/invitations` | A key that opens one page, once. `nodoscope` uses it when the server is running already |
| `GET /api/workflow?path=` | Open a workflow file, or a result that carries one |
| `PUT /api/workflow` | Save. Paths of chosen files are rewritten so that they still lead to the same files: relative if they are below the workflow, otherwise absolute |
| `POST /api/workflow/read?name=` | Read the workflow in a dropped file. The body is its content |
| `GET /api/templates`, `GET /api/templates/{id}` | The workflows with sample images that come with Nodoscope, first those without a download. `download`: how many bytes of models and sample data are missing |
| The same with `?own=true` | Those for somebody's own images. None is chosen yet, and the notes say what to do. A workflow whose model has no address is left out until somebody has added the model on this computer |
| `GET /api/templates/{id}/picture` | A small picture of the result of one |
| `POST /api/handovers`, `GET /api/handovers/{id}` | A workflow that another program has ready for a page. The answer to the first is its id, and `/?handover=<id>` opens it. The last 20 stay in memory |
| `GET /api/samples`, `POST /api/samples/{id}` | Sample data, and start a download |
| `GET /api/assistant` | What programs with an AI assistant want to be told, so that they can use Nodoscope ([assistant.md](assistant.md)) |
| `GET /api/system` | This computer, the cache, and the folder where the server was started |

## Files on other computers

One look at a path such as `\\server\photos` is enough, and Windows introduces the user to that server, with a proof of the password that
a stranger can attack. On macOS and some Linux computers, `/net/server/` does something similar. A workflow can come from a stranger.
So nothing looks at a path that came from outside before `Computers.check` (`engine/computers.py`) has read its text:

- A path on this computer, or on a drive with a letter, is fine. The user has connected the drive.
- So is one on a computer that the user has named: by typing a path into the dialog for files or into a terminal, or with **I know it**
  above the workflow. These names are kept in `computers.json` in Nodoscope's folder.
- And one on a computer where Nodoscope's own folder, the user's folder, or the folder is in which `nodoscope` was started.
- For everything else, the answer is `another_computer`. `POST /api/check` lists these computers in `computers`, and the editor asks.

An assistant can't name a computer. Only the user can.

## A server without a window

`nodoscope mcp` starts a server for an assistant if none is running ([assistant.md](assistant.md)). Nobody sees it, so it ends by
itself when nobody has needed it for 30 minutes: no page was open, nothing was running or being downloaded, and no request came.

| Route | |
|---|---|
| `POST /api/end` | End such a server now, if nobody needs it. A server that somebody has started in a window is never ended like this. Both cases answer `busy` |

## When something goes wrong

| Route | |
|---|---|
| `GET /api/problem-report?results=` | A text for whoever helps the user, as a download: the workflow of this check or run with the state of its nodes and why they failed, the last runs, this computer, and the end of the logs. Without `results`, the newest check. It holds no folders |
| `POST /api/page-problem` | A mistake of the page itself. It goes into `logs/server.log`, and so into the text above |

## Models

See [models.md](models.md).

| Route | |
|---|---|
| `GET /api/models` | Those that come with Nodoscope, those of the user, and those that are on their way |
| `POST /api/models/{id}` | Download one |
| `POST /api/models` | Add one: a card, and the path of its file, which is copied. Without a path, the file is downloaded from where the card says. So a page can get a model that a workflow brings along |
| `PUT /api/models/{id}` | Describe a model of the user in another way |
| `DELETE /api/models/{id}` | Delete its file, and its card if the user has added it |
| `POST /api/model/look` | What is in a file, and a card for it, which the user has to check |
| `POST /api/model/try` | What a network with this card finds in an image or in a part of it: objects, or the class of every pixel. With `search`, first find out how it wants its images. With `map_in_parts`, a map is looked at in parts, whatever the card says |

A page shows the answers of the last two to the user, who corrects the card until the result is right, and then adds the model.
Both open the network in the process that makes the pictures, one question after the other. If a page closes the connection
before it has the answer, the work stops, so that the next question doesn't have to wait.

The classes and scores of all pixels come as numbers, not as a picture. So the page can paint them again at once if the user
changes a name or the lowest score. After a search, a network for pixels also has a small answer for each usual way to prepare
the image (`tried.ways`), because often only a person can see which one is right.

A check names the models that a workflow needs and that aren't on this computer. Their cards are in the workflow, or in the
list above.

## Programs

Some nodes need a separate program. So far there is one: OpenDroneMap. On Windows, it is installed (`installs`), and a node
starts it whenever it needs it. Elsewhere, it is a service that runs in Docker. That is also the case on Windows for ARM
processors, and if `NODOSCOPE_NODEODM` or `DOCKER_HOST` is set.

| Route | |
|---|---|
| `GET /api/programs/{name}` | Is it ready? The name is `opendronemap` |
| `POST /api/programs/{name}` | Install it, or start its service. The first time, it is downloaded. Docker Desktop is opened as well, if it is there |

Both answer at once, with the state `missing`, `loading`, `here` or `failed`. While it is loading, `step` says what happens:
`download` with the number of bytes in `done`, and `install`. Or `docker`, `download`, `unpack`, and `start`. A check names the
programs that a workflow needs, without those of nodes that have nothing to do. That is also the case if nobody has chosen files
for them yet, or if the files that are there don't need it, such as one finished map.

Nothing is installed or started without this request, and nothing in a workflow has an influence on it: the program is the one
with the hash in `installer.py` or `programs.py`, and only this computer can reach the port of a service. Where a service is, is
a setting of the computer (`NODOSCOPE_NODEODM`). Otherwise, the workflow of a stranger could send photos to that stranger.

## What the server tells by itself

`WS /api/events` sends messages, and expects none. The first is `hello`: the version, all runs, and the state of the current
run up to event `n`. Then come `event` (see [run.md](run.md)), `runs` when the queue or a run changes, `sample` while sample data
is downloaded, `program` while one of the programs is installed or starts, and `model` or `model_gone` when a model changes. Events with a
number up to `n` may arrive again and can be ignored. A client that reads too slowly loses the connection, and gets a new
`hello` when it comes back.

Where WebSockets don't work, `GET /api/state` returns the `hello`, and `/api/runs/{id}/events` returns the events.
