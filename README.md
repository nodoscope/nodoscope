<p align="center"><img src="frontend/public/icon.svg" width="88" height="88" alt=""></p>
<h1 align="center">Nodoscope</h1>
<p align="center"><b>Turn drone and microscope images into counts, sizes and maps that someone else can check.</b></p>
<p align="center">
  <a href="https://nodoscope.github.io/docs/guide/first-result/">A first result</a> ·
  <a href="https://nodoscope.github.io/docs/">Documentation</a> ·
  <a href="https://nodoscope.github.io/docs/benchmarks/">How good are the counts?</a> ·
  <a href="CHANGELOG.md">Changelog</a> ·
  <a href="CONTRIBUTING.md">Contribute</a>
</p>

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="https://nodoscope.github.io/docs/images/editor.webp">
  <img src=".github/images/film.webp" alt="A film of the editor. Somebody chooses the workflow Count trees on a map and presses Run. One step after the other lights up and shows its result. Then a map shows every tree that was counted in each block of an orchard. In a microscope image, a setting is changed until nearly all nuclei are found. The report says how good the count is. Dropped on an empty canvas, it opens the whole workflow again.">
</picture>

<sub>In real time, on a laptop. The map was made from photos by [Sergio Vélez and others](https://doi.org/10.5281/zenodo.7271542),
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).</sub>

Nodoscope is a visual editor for image measurement. You join steps on a canvas, press **Run** and watch them work: load the photos,
stitch them into a map, find the plants, count them in each plot, compare with a count by hand, write the report. The same canvas
counts nuclei under a microscope. Everything runs on your own computer, without an account and without a graphics card.

> **Status: early development.** There is no release yet, but you can already [start it from the source](#try-it). Microscope images,
> photos, maps and whole drone flights work from loading to a report with charts, tables and a count per plot, also with a trained
> model of your own. [The changelog](CHANGELOG.md) lists what already works. Is something wrong or missing? [Open an
> issue](https://github.com/nodoscope/nodoscope/issues).

## What it can do

Each of these is a finished workflow with a guide. Take one, choose your own images, and change any step.

| | | |
|---|---|---|
| [![An orchard from above, with a yellow outline around each tree](packages/nodoscope/src/nodoscope/templates/count-trees.webp)](https://nodoscope.github.io/docs/templates/count-trees/) | [![Three rows of young sunflowers from above, with a yellow box around each plant](packages/nodoscope/src/nodoscope/templates/count-plants.webp)](https://nodoscope.github.io/docs/templates/count-plants/) | [![Cell nuclei, with an outline around each one](packages/nodoscope/src/nodoscope/templates/count-nuclei.webp)](https://nodoscope.github.io/docs/templates/count-nuclei/) |
| **Trees in each block,** from all photos of a drone flight or from a map | **Young crop plants** per hectare, from a few photos | **Nuclei, spores, seeds, colonies:** how many, how large, how bright |
| [![An orchard and the fields around it from above. The darker a field, the more of it is green](packages/nodoscope/src/nodoscope/templates/green-cover.webp)](https://nodoscope.github.io/docs/templates/green-cover/) | [![A forest from above, with a yellow box around the crown of each tree](packages/nodoscope/src/nodoscope/templates/count-crowns.webp)](https://nodoscope.github.io/docs/templates/count-crowns/) | [![Zebras on a plain, near and far. Most have a blue box around them](packages/nodoscope/src/nodoscope/templates/count-animals.webp)](https://nodoscope.github.io/docs/templates/count-animals/) |
| **Green cover** of each plot, without a model | **Crowns in a forest,** also where they touch | **Animals, people, vehicles** and other everyday things |

The models for young crop plants and for crowns in a forest can't be downloaded yet. They come with the first release.
<sub>[Who has taken these photos](https://nodoscope.github.io/docs/credits/)</sub>

## Why you can trust a number

- **It says how good the count is.** Click on the objects in a few images yourself, and the report says how far off the computer is.
  Without that, it says "Not validated".
- **Sizes are real.** The size of a pixel travels with every image. If nobody knows it, you get pixels, and never a guess.
- **Others can repeat it.** Every report, chart, table and map holds the workflow that made it. Drop one on the canvas, and it opens.
  The report also has a text for the methods section of your paper, with every setting and version.
- **Your images stay with you.** Nothing is sent anywhere, and your files are never changed. [Privacy](https://nodoscope.github.io/docs/guide/privacy/)

We have measured how good the counts are, with images in which people had marked every object:

| | Checked with | F1 | Off by, for each image |
|---|---|---|---|
| Nuclei under a microscope, without a model | 50 images, 5,720 nuclei | 0.81 | 10 of 114 nuclei |
| Young crop plants from a drone, with our own model | 51 photos of eight fields, 7,455 plants | 0.86 | 10 % of the plants. After two photos of a field were counted by hand, 4 % |
| Trees from an airplane, with DeepForest | 194 photos, 6,633 trees | 0.72 | 8.7 of 34 trees |

[The benchmark page](https://nodoscope.github.io/docs/benchmarks/) explains these numbers, compares them with other programs, and says how to repeat them.

## Try it

You need [uv](https://docs.astral.sh/uv/) and, until there is a release, [Node](https://nodejs.org/) 22.12 or newer to build the
editor:

    git clone --recurse-submodules https://github.com/nodoscope/nodoscope
    cd nodoscope
    uv sync
    cd frontend && npm ci && npm run build && cd ..
    uv run python scripts/website.py
    uv run nodoscope

The editor opens in your browser. Choose *Count trees on a map* or *Count and measure nuclei*, and press Run. Their images are part of
the package. [A first result](https://nodoscope.github.io/docs/guide/first-result/) goes on from there.

- **Your own images:** press *Templates* and choose *Use your own images*. Each workflow asks for your images first, and has a guide
  that says what to check and what to change.
- **Raw photos of a drone:** *Count trees from drone photos* makes one map of 86 photos, and counts the trees in every block. That takes
  about twelve minutes on a laptop with 16 GB of memory. [OpenDroneMap](https://opendronemap.org) does the stitching, a free program of
  its own. On Windows, the editor installs it after a click. On macOS and Linux, it runs in
  [Docker](https://docs.docker.com/get-started/get-docker/).
- **A model that you have trained:** drop the ONNX file on the page. It can find objects, or say of every pixel what it is.
- **Without the editor,** for one folder or for many: `uv run nodoscope run own/count-nuclei --set images.source="my images"`
- **With an AI assistant:** `uv run nodoscope mcp` says how to connect Claude, Codex, or a language model on your own computer. Every
  number comes from Nodoscope, and each result opens in the editor ([the guide](https://nodoscope.github.io/docs/guide/assistant/)).

All guides are on [nodoscope.github.io/docs](https://nodoscope.github.io/docs/). *Help* in the editor opens them as well, also
without the internet. Do you know [CellProfiler, Fiji or QGIS](https://nodoscope.github.io/docs/guide/coming-from/)?

## How it works

- **A server on your own computer runs the workflow,** and the editor in the browser shows it. No other computer can reach it.
- **A node is a Python function** with typed inputs and settings. It runs outside of the server, so if one breaks, it turns red, and
  the rest goes on.
- **Images stay on the disk.** A map of 40,000 × 40,000 pixels takes [5 minutes and 1.6 GB of memory](https://nodoscope.github.io/docs/benchmarks/#large-images),
  without a graphics card.
- **Finished work is kept.** After a change, only what depends on it runs again.

[CONTRIBUTING.md](CONTRIBUTING.md) explains how to work on it, and [the specification](https://nodoscope.github.io/docs/spec/) describes files and
messages.

## Licence

Code and [documentation](https://github.com/nodoscope/docs): [GPL-3.0](LICENSE). Example workflows: [CC0](https://creativecommons.org/publicdomain/zero/1.0/).
Models and datasets have their own licences, and [NOTICE](NOTICE) names the work of others in the package.

Nodoscope is an independent project, not affiliated with Comfy Org, OpenDroneMap or any other project named here.
