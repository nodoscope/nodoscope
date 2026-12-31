![Cell nuclei in a microscope image. Nearly all have a blue outline, a few a yellow or an orange one](../../packages/nodoscope/src/nodoscope/templates/count-nuclei.webp)

<small>Blue: found. Yellow: missed. Orange: wrong. Image: [BBBC039](https://bbbc.broadinstitute.org/BBBC039), public domain.</small>

## What you need

- **Images in which the objects stand out,** because they are brighter or darker than everything around them: nuclei or
  cells under a fluorescence microscope, spores, seeds on a dark tray, colonies on a plate.
- **The same light and magnification,** for all images. Then the same settings fit all of them.
- **The size of a pixel,** if you want sizes in µm or mm. Files of microscopes often know it.

It isn't for objects that are as bright as what is around them, or for long and branched ones that touch, such as roots.
These need [a model](../guide/models.md).

## How good is it?

On 50 test images of cell nuclei, the count of an image was off by 10 of 114 nuclei on average. The outlines are better
than those of a basic pipeline of CellProfiler, and not quite as good as those of a network that was trained with such
images ([numbers](../benchmarks.md#nuclei)). For other objects, that depends on your images. So count some of them.

## What you get

- **For each image:** how many objects, how many per mm², how much they cover, and their mean size.
- **For each object:** area, diameter, length, width, roundness, solidity and brightness.
- A chart of the sizes, a picture of each image with the outlines, and a report.
