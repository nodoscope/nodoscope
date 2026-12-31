# Artifacts

An artifact is a file plus what it means. Only the reference travels on the wires.

| Type | File | Notes |
|---|---|---|
| Image | The user's own file, or a tiled TIFF in the cache | Rows × columns, or rows × columns × bands |
| Labels | Tiled TIFF, whole numbers | 0 is background. Every object has its own number |
| Objects | Parquet | One row per object |
| Regions | Parquet | One row per region, for example a plot or a well |
| Table | Parquet | |
| Model | ONNX | With its [card](models.md). The user chooses it on a node |
| File | Anything | Reports, charts, exports, files of the user |

**The user's files are never changed,** and nothing is written next to them.

## Pixel size

Stored in metres, for x and y, with the unit in which people want to read it (`nm`, `um`, `mm`, `cm`, `m`). If it isn't known,
the field is missing. No node may assume a value.

## Pixels without data

A map is never a full rectangle, so an image can have pixels without data. A file says it in one of three ways: with a band of
its own (`mask_band`, 0 means no data), with a value that stands for it (`nodata`), or with NaN in images with decimals. If all
channels of a pixel are without data, the pixel is.

A node doesn't have to know which way it is. `image.read()` gives only the channels, with 0 or NaN where there is no data, and
`image.valid()` says where there is some. An image that is made `like` another one takes the pixels without data over.

`valid_pixels` is how many pixels hold data. *Load images* counts them, and labels keep the number of the image they were made
from, so that a density refers to what was photographed.

## Smaller copies

A TIFF file with more than 33 million pixels that a node writes holds the image several times: itself, and copies that are
half as wide and high, a quarter, and so on, until the longest side has at most 1,024 pixels. They follow it as reduced
images in the same file, as in the maps of other programs, so any program finds them. `image.smaller()` gives them, for
showing an image and never for measuring. Each pixel of a copy is the mean of those of its four that hold data, and there
have to be at least two. Labels take every second pixel.

## Number of objects

Labels say how many objects they have, so that nobody has to read all pixels to find out. It is counted if the pixels were
in memory. A node that writes them piece by piece says it: `Labels.writer(like=image, objects=n)`. Otherwise it is missing.

**Objects can be of different classes,** such as crop and weed. Then they are numbered class by class: with 12 plants of the crop
and 30 weeds, the crop has the numbers 1 to 12, and the weeds 13 to 42. So the labels only have to say how many each class has,
as in `Labels.writer(like=image, classes={"crop": 12, "weed": 30})`, and `labels.class_of(numbers)` gives the class of objects or
pixels. A class without any object is listed too, because 0 weeds is a result. A node that makes labels from such labels keeps the
order.

## Coordinates

`x` and `y` are in pixels from the top left corner of the image. The centre of the first pixel is (0.5, 0.5). Map coordinates
follow from `transform`, the six numbers a, b, c, d, e, f of `X = a·x + b·y + c` and `Y = d·x + e·y + f`. They are coordinates of
the projection `crs`, an EPSG code or, if there is none, WKT.

The pixel size of a map is measured on the ground, in the middle of the map. A projection can stretch lengths: in the one that
web maps use, a metre in Madrid is 1.31 m wide. If both agree to 0.5 %, as in the usual projections for surveying, the size in
the file is kept.

## Columns of Objects

| Column | Meaning |
|---|---|
| `object` | Number of the object in its image, from 1. The same as in the labels, if there are any |
| `x`, `y` | Centre, in pixels |
| `left`, `top`, `right`, `bottom` | Box, in pixels |
| `class`, `score` | From a trained model |
| `shape` | Outline as WKB, in pixels. Missing if nobody knows more than the box. Then nodes draw, export and count the box |

*Measure objects* adds, with the unit of the image or `px`:

| Column | Meaning |
|---|---|
| `area_`, `diameter_` | Area, and the diameter of a circle with the same area |
| `length_`, `width_` | Of an ellipse with the same shape |
| `roundness`, `solidity` | 1 is a circle. 1 is a shape without dents |
| `mean_`, `sd_`, `min_`, `max_`, `total_` | Brightness, for each channel |

*Compare with ground truth* adds `result` (matched, extra, missed or not checked), `truth` (number of the partner) and `overlap`.

**A measured column ends in its unit:** `area_um2`, `length_cm`, `area_px`, `density_per_mm2`. A filter on `area_um2` above 50
therefore fails with a clear message on an image without a pixel size, instead of silently comparing pixels. Positions
(`x`, `y`, `left`, `top`, `right`, `bottom`) are always in pixels of the image.

## Columns of Regions

Regions are objects with a name. Everything that takes objects takes them too.

| Column | Meaning |
|---|---|
| `region` | The name. Every region of an image has a different one |
| `area_` | Of the whole region, on the ground |
| `data_pct` | How much of the region the image shows. A plot at the edge of a map can be cut off |
| `x` to `bottom`, `shape` | As for objects |
| Others | What the file said about the region, such as its treatment |

*Load regions* takes places from any projection to pixels of the image. If a column of the file is called like one of ours, it
gets the ending `(file)`. *Count per region* and *Measure cover* add their results after the name, and a column that was there
before under the same name, such as a count by hand, gets the ending `(before)`.

An object belongs to the region that holds its centre. If the centre lies on a border between two, it belongs to the first
one. A pixel belongs to a region if its centre does.

## In the file

Units, labels and the image that the objects belong to are in the Parquet metadata under the key `nodoscope`.
