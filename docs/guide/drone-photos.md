# Drone photos

How high to fly, how large a pixel is on the ground, when a few photos are enough, and how to make one map of a whole
flight.

## A few photos, or one map?

| You want | You need |
|---|---|
| Plants or cover per hectare of a field | A few photos that don't overlap. That takes minutes, on any laptop |
| A number for each plot, or for the whole field | One map, made from all photos of a flight that overlap |
| To compare the same place on several days | One map for each flight, [in the right place](#in-the-right-place) |

A finished map from another program works as well, if it is a GeoTIFF: from WebODM, Pix4D, Agisoft Metashape,
DroneDeploy or DJI Terra.

## How high to fly

The height decides how large a pixel is on the ground, and so what can be seen. With a lens like 24 mm on 35 mm film, as
on many small drones, a pixel is about:

| Height | 12 megapixels (4000 wide) | 20 megapixels (5472 wide) | One photo is |
|---|---|---|---|
| 10 m | 3.6 mm | 2.7 mm | 15 m wide |
| 18 m | 6.5 mm | 4.9 mm | 27 m wide |
| 30 m | 11 mm | 8.2 mm | 45 m wide |
| 50 m | 18 mm | 14 mm | 75 m wide |
| 100 m | 36 mm | 27 mm | 150 m wide |

For another camera: height × 36 mm ÷ focal length on 35 mm film ÷ width of the photo in pixels.

| For | A pixel may be at most |
|---|---|
| *Count young crop plants* | 5 mm. With 10 mm, the count of a photo is off by 14 % instead of 10 % |
| *Count trees in a forest* | 10 cm |
| *Count trees from drone photos* | 10 cm. Less than 2 cm brings nothing, because it makes the pixels that large |
| *Measure green cover* | Much smaller than a leaf. Otherwise plant and soil mix in one pixel, and nobody can say which it is |

## How to fly

- **The camera looks straight down.** Otherwise the size of a pixel changes across the photo.
- **For a map, photos have to overlap,** by about 70 % for fields and 80 % for trees and buildings, to the front and to
  the side.
- **For a few photos, show only the field.** A road or the next field on a photo makes the number per hectare too small.
- **Copy the original files from the card of the drone.** Photos that went through a chat or a photo program have often
  lost where and how high the drone was.

## The size of a pixel, without a map

*Scale from flight height* reads the height and the lens from each photo and calculates how large a pixel is on the
ground. If your drone doesn't write them, type the height into the node.

In a test flight, the size of a pixel was off by 2 %, and so the number per hectare by 4 %. It can be much more on a
slope: a drone measures its height from the place where it has started. If it flies 20 m above that place and the field
lies 5 m lower, every pixel is a quarter larger than it says. So enter the real height if you know it, or measure
something on a photo that you know, such as the distance of ten rows, and type the size into *Set scale*.

## Photos that overlap, without a map

If you have flown for a map but only want to know the number per hectare, *Leave out overlapping photos* keeps a few
photos that show different ground, so that no plant counts twice. In our test flight, 5 of 86 photos stayed. They show
1.8 of 4.3 hectares, and 0.2 % of it is on two photos.

## One map of a whole flight

*Stitch photos* makes one map with real sizes from all photos of a flight. The templates for trees begin with it, and in
*Count young crop plants* you switch it on with <kbd>Ctrl</kbd>+<kbd>B</kbd>.

[OpenDroneMap](https://opendronemap.org) does the work, a free program of its own. The editor says so, and brings it
after a click on **Install**: 245 MB on Windows, without an administrator. On macOS and Linux it runs in
[Docker](https://docs.docker.com/get-started/get-docker/), which you install first.

| Photos, on a laptop with 16 GB of memory | Time | Memory |
|---|---|---|
| 86 with 17 megapixels | 11 minutes | 10 GB |
| 24 with 45 megapixels | 9 minutes | 18 GB. What doesn't fit goes to the disk |

- **Close other large programs.** If you close Nodoscope, the next run goes on where this one was. **Stop** throws the
  unfinished map away.
- **A flight that is too large for the memory?** It is stitched in groups. Where two groups meet, the map can jump by up
  to 40 cm, and the node says so.
- **Is a coarser map enough?** Type a **Pixel size** into the node. With 2 cm, a map of trees is much smaller, and
  everything after it is faster.
- **Trees or buildings with ragged edges?** Set **Method** to *Exact, for trees and buildings*. It needs much more time
  and memory. For counting, we haven't needed it.

## In the right place

Sizes on the map are right to half a percent. But the whole map is as far off as the drone was wrong about its position:
1.1 m in our test flight, and a few metres with many drones. That doesn't matter if you [draw your plots](plots.md) on
this map. It does if your plots come from another map or an earlier flight. Then use **ground control points**:

1. Before the flight, lay out five or more plates that can be seen from above, spread over the whole field. Measure
   their places with a precise GPS (RTK).
2. After the flight, write a text file. Its first line names the projection. Each other line is one plate on one photo:
   x, y and height, then the column and row of its pixel, and the name of the photo. Each plate should be on at least
   three photos.

        EPSG:32630
        341472.21 4589705.13 402.55 2210 1544 DJI_0043.JPG
        341472.21 4589705.13 402.55 2198 402 DJI_0044.JPG

3. Choose this file in **Ground control points** of *Stitch photos*.

With four such plates, the map of our test flight was off by 2 cm instead of 1.1 m. [How we measured
that](../benchmarks.md#maps-from-drone-photos)

## If the map isn't right

| What you see | Why, and what to do |
|---|---|
| "The photos don't say where they were taken" | They were saved by another program. Take the original files. Otherwise the map has no scale and no place |
| Holes in the map | Too little overlap there, or everything looks the same, such as water. Fly the lines closer together, and also over the edge of the field |
| Plants are double or smeared | Wind has moved them between two photos. Fly when it is calm |
| It stops, because the memory isn't enough | Close other programs. If that doesn't help, set **Photos at once** under **More settings** to 40 |
