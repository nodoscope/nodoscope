# Making models

Nodoscope runs ONNX files, and never needs PyTorch. This folder is where such files come from. It has an environment of its
own (about 2 GB), it is no part of the package, and nobody needs it to work on the rest.

    uv run --project training training/export.py dfine-n             # or deepforest-tree, or young-crops

In about a minute, the command

1. downloads the weights from their makers (or takes those of our own training, see below), checks them, and gets the original
   program as it was when this was written,
2. writes an ONNX file that takes and gives the same as all our models,
3. shows the same photos to the original program in PyTorch and to *Detect objects*, and fails if they don't find the same
   objects, to 1 pixel and 0.01 of the score,
4. measures time and memory,
5. puts the file and its card into `.cache/exports/<model>`, and says how to add them to your Nodoscope.

The same weights give the same file each time, byte by byte. So the card already has its SHA-256, and a file from another
computer can be checked with it.

| Model | Photos | Objects | Missing or extra | Largest difference of a box | Of a score | One picture | Memory | File |
|---|---|---|---|---|---|---|---|---|
| D-FINE N | 17 | 85 | 0 | 0.0006 px | 0.00004 | 0.08 s | 104 MB | 15.5 MB |
| DeepForest trees | 13 | 384 | 0 | under 0.0001 px | under 0.00001 | 0.85 s | 283 MB | 130.9 MB |
| Young crop plants | 10 | 208 | 0 | 0.0002 px | 0.00005 | 0.26 s | 148 MB | 41.6 MB |

Measured with a Ryzen 9 5900HS and 8 threads, without a graphics card.

**How good a model is** is another question, because this check only says that nothing was lost on the way. For an answer,
`benchmarks/photos.py`, `trees.py` and `stand_count.py` compare what the nodes find with what people have marked. `find.py` writes a
table with what the original program finds in a folder of photos, and these benchmarks score it in the same way with `--table`.

## Our own model for young crop plants

    uv run training/train.py .cache/data/crops --one-kind --steps 6000

downloads 2 GB of photos and trains the network for young crop plants in about an hour and a
half. It needs a graphics card from NVIDIA with 4 GB of memory, and an environment of its own (4.4 GB), which uv makes. If it
is stopped, the same command goes on where it was. Then `training/export.py young-crops` makes the file. A new training gives slightly
other weights, so its file has another SHA-256 than our card. Put the new one into the card, and score it with
`benchmarks/stand_count.py` before anybody uses it.

`--choose` keeps seven more fields back and tries the network with them. **Choose settings only with these.** The eight fields of
`stand_count.py` are for the test, and who chooses with them has no test any more.

## Another model

**To add a model,** write in `originals.py` how to load it and what it finds in a photo, and describe it in
`cards/<model>.json`. Then choose the lowest score with data that it hasn't seen, as these benchmarks do.

**Who may use it** is part of the work: read the licence of the weights and of the photos behind them, and write on the card what
you found, also if it isn't clear. What the licence wants to be passed on with the file goes into `cards/<model>.txt`.
`scripts/kit.py --model` puts it into the zip file for labs, and `hub.py` next to the published file.

**So that everybody can download it,** write its page `cards/<model>.md`. `uv run python training/hub.py <model>` puts all that belongs
to it into one folder, which then goes to [huggingface.co/nodoscope](https://huggingface.co/nodoscope). After that, the card moves to
`packages/nodoscope/src/nodoscope/models/`, with the address of the file. The address has the commit in it, so it always means
the same file.
