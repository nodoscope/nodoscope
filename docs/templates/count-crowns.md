![A forest from above, with a yellow box around the crown of each tree](../../packages/nodoscope/src/nodoscope/templates/count-crowns.webp)

<small>Photo: [NEON tree benchmark](https://github.com/weecology/NeonTreeEvaluation), public domain.</small>

## What you need

- **A map, or all photos of one flight,** with pixels of 10 cm or less, taken straight down.
- **Crowns of 2 to 6 m.** Of smaller ones it misses more than half, and in larger ones it often sees several.
- **Two or three areas in which you count the trees yourself.** The model has learned from forests in North America, and
  elsewhere it can be much worse.

## How good is it?

On 194 photos from an airplane, with 6,633 trees that people had marked, 71 % of what it found was a tree, and it found
73 % of all trees. The count of a photo was off by 9 of 34 trees, and the total was 9 % too low
([numbers](../benchmarks.md#trees-from-an-airplane)). Counts by hand improve that only a little, because the model finds
too many trees in one photo and too few in the next. So look at the picture before you use the number.

The model is [DeepForest](https://github.com/weecology/DeepForest). If you use the result in a paper, cite its authors.
The report has the reference.

## What you get

- **For each area:** how many trees, and how many per hectare.
- A box around each tree, as a picture and as a file for QGIS.
- How far off the count is, compared with yours, and a report.
