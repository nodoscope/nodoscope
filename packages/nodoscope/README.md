# Nodoscope

**Turn drone and microscope images into counts, sizes and maps that someone else can check.**

Nodoscope is a visual editor for image measurement. You connect steps on a canvas, press Run and watch them work: load
the photos, stitch them into a map, find the plants, count them per plot, compare with a count by hand, write the report.
The same canvas counts nuclei under a microscope. Everything runs on your own computer, without an account and without a
graphics card.

![The editor: nodes with previews, a chart, and an image with the outlines of the nuclei that were found](https://nodoscope.github.io/nodoscope/images/editor.webp)

## Start

With [uv](https://docs.astral.sh/uv/getting-started/installation/), one line is enough:

    uvx nodoscope

The first time, it downloads what it needs. Then the editor opens in your browser. Choose *Count trees on a map* or
*Count and measure nuclei*, and press Run. Their images are part of the package. There is also a way
[without a terminal](https://nodoscope.github.io/nodoscope/guide/install/).

## More

- [Try it in the browser](https://nodoscope.github.io/nodoscope/demo/), without installing anything
- [A first result](https://nodoscope.github.io/nodoscope/guide/first-result/), and then
  [your own images](https://nodoscope.github.io/nodoscope/guide/own-images/)
- [How good are the counts?](https://nodoscope.github.io/nodoscope/benchmarks/) Measured with published test images
- [What each node does](https://nodoscope.github.io/nodoscope/nodes/)
- [Let an AI assistant do it](https://nodoscope.github.io/nodoscope/guide/assistant/), also one on your own computer
- [The source, and a place for questions and problems](https://github.com/nodoscope/nodoscope)

The code is under the GPL-3.0 licence. Libraries, samples and models have their own, which are listed in `NOTICE`.
Nodoscope is an independent project, not affiliated with Comfy Org, OpenDroneMap or any other project named here.
