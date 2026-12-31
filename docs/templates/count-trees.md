![An orchard from above, divided into blocks. Each tree has a yellow outline](../../packages/nodoscope/src/nodoscope/templates/count-trees.webp)

<small>Map: made from photos by [Sergio Vélez and others](https://doi.org/10.5281/zenodo.7271542), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).</small>

## What you need

- **All photos of one flight,** taken straight down, with an overlap of about 80 % ([how to
  fly](../guide/drone-photos.md#how-to-fly)). Or a finished map, a GeoTIFF.
- **Green trees on ground that isn't green.** It goes by the colour, without a trained model. If there is grass between
  the rows, *Count trees in a forest* is the better choice.
- **For photos: a computer with 16 GB of memory,** and OpenDroneMap, which the editor brings after a click.

## How good is it?

In an orchard with 428 places for a tree, it found exactly one tree at 410 of them, none at 18, and 10 things between
the rows that aren't trees. On a coarser map of the same orchard, with pixels of 10 cm instead of 2 cm, it was right at
409 places. Nobody has counted that orchard by hand yet, and in some of the 18 places the tree may have died
([numbers](../benchmarks.md#trees-in-an-orchard-from-drone-photos)).

From 86 photos to the report, it takes 12 minutes on a laptop. From a finished map, it takes less than a minute.

## What you get

- **For each block:** how many trees, and how many per hectare.
- **For each tree:** its place, and the area of its crown.
- The map, with sizes that are right to half a percent, for QGIS. A picture with all trees, tables, a chart and a
  report.
