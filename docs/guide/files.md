# Files that it reads and writes

Which images, maps, tables and models Nodoscope opens, how it knows the size of a pixel, and which files other programs
get.

## Images

| Kind | Endings |
|---|---|
| TIFF, also with many channels, 16 bits or decimals | `.tif`, `.tiff`, `.btf`, `.tf8` |
| Maps from drones, airplanes and satellites | The same. A GeoTIFF knows its place on the ground |
| Photos and pictures | `.jpg`, `.jpeg`, `.png`, `.bmp` |

These don't work yet, and this is what helps:

| Kind | What to do first |
|---|---|
| Files that only the program of a microscope reads, such as CZI, ND2, LIF or OIB | Save them as TIFF there, or with [Fiji](https://fiji.sc). Then the size of a pixel usually comes along |
| Raw photos, such as DNG, CR2, NEF or ARW | Save them as JPEG or TIFF |
| HEIC and WebP | Save them as JPEG or PNG |
| ECW and JPEG 2000 | Save them as GeoTIFF, for example with QGIS |
| Videos | Save single pictures |

**How many, and how large?** Any number of images, and maps of any size. A map of 40,000 × 40,000 pixels needs [1.6 GB
of memory](../benchmarks.md#large-images). Only the disk is a limit.

**Which files?** On the node, choose some files or a whole folder. **Only names with** takes only those with a certain
text in their names, such as one channel. A star stands for anything.

**On a file server?** Type the path of the folder into the dialog, such as `\\server\photos`. From then on, Nodoscope knows
this computer. It [doesn't contact any other](privacy.md#what-others-files-can-do-to-you) that a workflow names.

## The size of a pixel

A length in the results is only right if the size of a pixel is right. Nodoscope takes it from:

- **a map,** which has it in its file,
- **a TIFF file of a microscope or of ImageJ,** if the unit is in it,
- *Set scale*, where you type it, or *Scale from flight height* for drone photos.

Below the picture in the viewer, a bar shows the scale. If it is in pixels, nobody knows the real size. Then all lengths
and areas are in pixels as well, and the tables say so in the names of their columns: `area_px2` instead of `area_um2`.

The size that a camera writes into its photos ("72 dpi" or "300 dpi") is about printing, and says nothing about the
plant or the cell. It is never used.

## Plots and other areas

GeoPackage (`.gpkg`), shapefile (`.shp` with the files beside it, or all of them in a `.zip`), GeoJSON (`.geojson`,
`.json`), KML and KMZ from Google Earth, and FlatGeobuf (`.fgb`). *Load regions* opens them.

## Tables

Excel (`.xlsx`), LibreOffice (`.ods`), CSV and other texts (`.csv`, `.tsv`, `.txt`) and Parquet. *Load table* opens
them. The first row should hold the names of the columns. A title above it and empty rows don't matter, and neither does
a comma as in 12,5.

## Objects that somebody has marked

Boxes, outlines and points from COCO (`.json`), YOLO (`.txt` with `classes.txt`), Pascal VOC (`.xml`), LabelMe
(`.json`), all files for plots, and tables with a row for each object. *Load objects* opens them. Images in which every
object has a number or a colour of its own are for *Load labels*.

## Models

ONNX files (`.onnx`). [How to make one](models.md#add-your-own)

## What travels on the wires

| Type | What it is | From |
|---|---|---|
| **Image** | Pixels, with their size, their channels and, for a map, their place on the ground | *Load images* and all nodes that change images |
| **Labels** | For each pixel, to which object it belongs. 0 is background | *Threshold*, *Segment with a model* |
| **Objects** | A list with one row for each object: place, outline, class, score and measurements | *Measure objects*, *Detect objects* |
| **Regions** | The same for plots, blocks and other areas with names | *Draw regions by hand*, *Load regions* |
| **Table** | Any other table | *Summarise*, *Load table* |
| **Model** | A trained network with its card | You choose it on the node |
| **File** | Something finished: a chart, a table for Excel, a report | The nodes of the category Output |

Objects and regions can go wherever a table is wanted, for example into a chart. *Measure objects* makes objects of
labels.

**On every wire are all images at once,** each with its name. If two inputs of a node have several images, those with
the same name meet: the photo `plot_07.jpg` and the outlines in `plot_07.png`. If a name is missing on one side, the
node says which one. A single plan of plots or a single model is used for all images.

## What comes out

Tables as Excel or CSV files, pictures and charts as PNG, images as TIFF, GeoTIFF, PNG or JPEG, objects as GeoPackage,
GeoJSON or label images, and reports as PDF and web page. [Results and papers](results.md) says which program takes
what. [All formats in detail](../spec/README.md)
