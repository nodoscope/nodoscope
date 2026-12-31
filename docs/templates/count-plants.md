![Three rows of young sunflowers from above, with a yellow box around each plant](../../packages/nodoscope/src/nodoscope/templates/count-plants.webp)

<small>Photo: [Etienne David and others](https://zenodo.org/records/4890370), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).</small>

## What you need

- **Maize, sunflower or sugar beet,** while single plants can still be told apart. They should be at least 10 cm wide.
- **Photos taken straight down, with pixels of 5 mm or less.** With 20 megapixels, that is 18 m above the ground
  ([table](../guide/drone-photos.md#how-high-to-fly)). A map works as well.
- **Two or three photos that you count yourself.** In one field, the count is nearly right without that, and in the next
  a third too low.

It doesn't say which crop a plant is, and it takes some weeds for plants. Once the leaves of neighbours touch, nobody
can count them from above.

## How good is it?

We have tried it on 51 photos of eight fields, with 7,455 plants that people had marked. The count of a photo was off by
10 % on average, from 1 % for sugar beet to 30 % for very small maize. With two counted photos from each field, it was 4
% ([numbers](../benchmarks.md#young-crop-plants-from-a-drone)).

It takes about 3 minutes for 900 m² on a laptop. For the number per hectare, a few photos are enough, and the template
chooses some that don't overlap.

## What you get

- **For each photo or plot:** how many plants, and how many per hectare.
- How far off that is, compared with your counts.
- A picture of each photo with a box around each plant, tables and a report.
