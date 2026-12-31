![The map of an orchard and the fields around it. The orchard is light, and the other fields are dark orange](../../packages/nodoscope/src/nodoscope/templates/green-cover.webp)

<small>The darker a field, the more of it is green. Map: made from photos by [Sergio Vélez and others](https://doi.org/10.5281/zenodo.7271542), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).</small>

## What you need

- **Photos taken straight from above,** or a map from a drone. Any camera for colours will do.
- **Pixels much smaller than a leaf.** Otherwise plant and soil mix in one pixel.
- **Green plants.** It goes by the colour, so dry leaves, flowers and ears don't count, and a weed counts like the crop.

## How good is it?

On 1,650 photos of 26 crops, the cover was off by 15 percentage points on average, and by less than 6 in half of the
photos. It is good for young crops, such as 5 points for sugar beet, and bad for ripe ones, such as 23 for wheat
([numbers](../benchmarks.md#areas)). A shift like this is often the same in all plots, so comparing them works better
than the number itself.

## What you get

- **For each photo or plot:** the share of the ground that is green, and its area.
- A chart, a picture in which everything that counts as a plant is blue, a table, a file for QGIS and a report.
