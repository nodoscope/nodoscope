![Zebras on a plain, near and far. Most have a blue box around them](../../packages/nodoscope/src/nodoscope/templates/count-animals.webp)

<small>Blue: found. Yellow: missed. Orange: wrong. Photo: [Zebra - Serengeti National Park safari - Tanzania, Africa](https://www.flickr.com/photos/davidberkowitz/5699107573/) by David Berkowitz, [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/).</small>

## What you need

- **Ordinary photos,** from a camera, a telephone or a camera trap. It downloads a model once (42 MB).
- **Something that it knows:** 80 kinds of everyday things. The animals are bird, cat, dog, horse, sheep, cow, elephant,
  bear, zebra and giraffe. The rest are people, vehicles, fruit, dishes, furniture and more.

It has no word for other animals, so it may call a goat a sheep, or miss it. It doesn't know how animals look from high
above. For these you need [a model of your own](../guide/models.md#add-your-own).

## How good is it?

On 500 photos with 3,811 things, the count of a photo was off by 2 of 8 on average, and the total was 2 % too low
([numbers](../benchmarks.md#counts)). It misses mostly what is small, far away or hidden behind something else.

## What you get

- **For each photo:** how many of each kind.
- A chart of all kinds, the photos with a box around each object, tables and a report.
