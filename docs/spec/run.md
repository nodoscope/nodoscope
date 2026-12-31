# Runs

## The cache

A task is one node with one item. Its key is the SHA-256 of: node id, node version, hash of the node's code, versions of
the libraries that its pack uses, all settings, the name of the item, the ids of its inputs, and the kind of device. If the
cache has that key, the node doesn't run. If an input takes several wires, their order and the titles of the nodes where
they begin count as well. For a node that tells how its inputs were made, the whole [story](nodes.md) counts.

- The id of an input file is the SHA-256 of its content, plus its name. The hash is remembered by path, size and time of
  change. Moving files to another folder repeats nothing. Renaming them does, because a node may write the name into its
  result.
- The id of a model covers its file, and what its card says about how to use it.
- Some files belong to another one: the table beside a shapefile holds the names of its plots, and a `.tfw` file beside a
  picture says where it is on the ground. A change there counts as a change of the file, and the run record lists them too.
- The id of a result is the key of its task plus the name of the output.
- Every task writes into a folder of its own. The result counts once the index names that folder. So a run that was
  interrupted leaves nothing half finished, and the next one continues where it stopped.
- A result that only passes on an input refers to that input, and isn't a copy.
- What a node said to the user is kept with its result, and said again when the result comes from the cache.
- At the start of a run, the results that weren't used for the longest time are removed until the cache is below its limit
  (20 GB). This waits while another program uses the cache.

## What is there already

The editor asks after every change which results exist, without running anything. The answer uses the same keys as a run,
so it is exact: a node is `cached` if a run would take all its items from the cache, and `stale` if at least one would have
to run. Undoing a change makes the nodes `cached` again. An input file that was never hashed counts as new. The cache holds
no failures, but the server remembers those of the last runs. So a node that failed stays `failed` until something before it
changes or it runs again.

A node for which somebody still has to draw or count something by hand is `open`, together with every node that needs it. The rest
runs without it, also on the command line. So the green cover is measured for the whole map until somebody has drawn plots,
and a report says "Not validated" until somebody has counted. A node with `passes` lets its input through while it waits
(see [nodes.md](nodes.md)).

A node with a problem is `blocked`, together with every node that needs it. The editor runs the rest, because a workflow
that somebody is building is never complete. The command line refuses such a workflow, because nobody would see what is
missing from its results.

## Events

Numbered from 1 in each run. A client that lost the connection asks for everything after the last number it saw.

| Event | |
|---|---|
| `run_started` | The nodes that take part |
| `node` | New state or count of a node: `waiting`, `running`, `done`, `cached`, `failed`, `skipped`, `incomplete`, `muted`, `open`, `blocked` |
| `progress`, `preview`, `say`, `failed` | About one item. `say` is a warning or a line for the log |
| `run_finished` | `done`, `failed`, `incomplete` or `stopped` |

`failed` means that at least one item failed, and that the user didn't choose to go on without it. `incomplete` means that a
node waits for that decision (see [nodes.md](nodes.md)).

**How long will it take?** `node` also says which `share` of its items is done, where an item that is in work counts in part, and
how many seconds the node will probably still need (`left`). It says so again every second while the node works. The estimate goes
by the pace of the latest 60 % of the time, without items from the cache. So a map that was half finished yesterday doesn't look
as if the rest would take a moment. There is no estimate before 20 seconds, nor while the work stands still. It is about this
node, and says nothing about those after it.

**Is something odd?** `node` also counts the finished items about which the node says a warning (`warned`), so that nobody has
to go through 200 images to find the three on which the background was taken for an object.

While a run or a download works, the computer doesn't fall asleep by itself. Its screen may go dark, and whoever closes the lid
still sends it to sleep.

## The results folder

The files of all nodes that are marked with `saves`:

    count-nuclei-results/
        report.pdf                  a node that runs once writes here
        Pictures/photo_01.png       a node that runs for each image has a folder with its title
        Count nuclei.nodoscope.json the workflow
        run.json                    the run record, written last. A folder without it isn't complete

- The folder has to be new or empty. Earlier results in it are replaced only if the user asks for that, and never if one
  of their files was changed since. Other files in the folder always stay.
- An incomplete or stopped run writes nothing. What is finished stays in the cache, so the next run continues from there.
- If two files would have the same name, the second gets a number. Upper and lower case count as the same.

## The run record

`run.json` answers: what went in, what was done, with which versions, on which computer, what came out, and what was left
out. It holds the workflow, every setting including defaults, the hash of every input and output, the versions of all packs
and their libraries, warnings, failures and the user's choices.

If a check looks better than the result is, because a node before it has learned from the same counts, `used_by` names that node.

The models are in the workflow, under `requires.models`, each with its whole [card](models.md): the hash of its file, what it
was given, its licence, and what to cite.

`method` is a text for the methods section of a paper, made of the [sentences of the nodes](nodes.md#sentences-for-a-paper)
with the settings of this run. The numbers in brackets stand for `references`.

It contains names of files, never of folders. Two exceptions: results in a subfolder (`Pictures/photo_01.png`), and items whose
files have the same name in different folders (`flight_1/photo_01` and `flight_2/photo_01`).
