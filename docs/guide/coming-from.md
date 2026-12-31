# If you know another program

You work with CellProfiler, Fiji, ImageJ, QGIS or ComfyUI. This page says what your steps are called in Nodoscope, and
when the other program is the better choice.

## CellProfiler

A *pipeline* is a workflow here, a *module* is a node, and an *image set* is an image with its name. Instead of a list,
you see how the steps depend on each other. *Test mode* is **Try on this image**.

| CellProfiler | Here |
|---|---|
| Images, NamesAndTypes | *Load images*, with **Only names with** for one channel |
| CorrectIlluminationCalculate, CorrectIlluminationApply | *Subtract background* evens out each image by itself |
| Smooth | *Smooth* |
| IdentifyPrimaryObjects | *Threshold*, *Clean up* and *Split touching objects* |
| MeasureObjectSizeShape, MeasureObjectIntensity | *Measure objects* |
| FilterObjects | *Filter objects* |
| MeasureImageAreaOccupied | *Measure cover* |
| ExportToSpreadsheet, OverlayOutlines | *Export table*, *Draw objects* |

**Not here:** cells around nuclei (IdentifySecondaryObjects), texture and many other features, tracking, and thousands
of images on a cluster. If you need these, stay with CellProfiler. On the test images of BBBC039, the average F1 of our
template for nuclei is 0.81, and that of a basic pipeline of CellProfiler 0.72 ([details](../benchmarks.md#nuclei)).

## Fiji and ImageJ

Instead of a macro, you build a workflow once, and it does the same with one image or with a thousand. Every value that
you have chosen stays visible.

| Fiji | Here |
|---|---|
| Analyze › Set Scale… | *Set scale*. It isn't needed if the file knows the size of a pixel |
| Image › Adjust › Brightness/Contrast… | **Brightness** in the viewer. It never changes a measurement |
| Process › Subtract Background… | *Subtract background* |
| Process › Filters › Gaussian Blur…, Median… | *Smooth* |
| Image › Adjust › Threshold… | *Threshold* |
| Process › Binary › Watershed | *Split touching objects* |
| Analyze › Analyze Particles… | *Clean up* and *Measure objects* |
| Multi-point tool | *Count by hand* |
| ROI Manager | *Draw regions by hand* |
| Process › Batch, macros | A folder in *Load images* |

**Not here:** stacks and time series, correcting an outline by hand, plugins. Save what Fiji does better as a TIFF file,
and go on from there. *Load labels* opens masks, also those of Cellpose and StarDist.

## QGIS

QGIS remains the place for maps, layouts and everything about coordinates. Nodoscope finds and counts what is on a map,
and gives you a layer.

| QGIS | Here |
|---|---|
| Raster calculator with an index such as ExG | *Colour index* and *Threshold* |
| Zonal statistics | *Measure cover* |
| Count points in polygon | *Count per region* |
| Create grid, for plots | *Draw regions by hand*, with **Divide into plots** |
| Join attributes by field value | *Add columns to regions* |
| Clip raster by mask layer | *Crop to regions* |
| Graduated symbology by a column | *Draw objects*, with **Colours by** |

*Load regions* opens your layers. *Export objects* writes a GeoPackage, which you drag into QGIS. [Plots, blocks and
wells](plots.md)

## ComfyUI

The canvas works in the same way: double-click to search, drop a wire to see what fits, <kbd>Ctrl</kbd>+<kbd>Enter</kbd>
to run, <kbd>Ctrl</kbd>+<kbd>B</kbd> to bypass,
<kbd>Ctrl</kbd>+<kbd>M</kbd> to mute. Nodes light up while they work, those that haven't changed are skipped, and a result carries its workflow.

This is different, because the purpose is to measure:

- Nothing is made up. A model says where something is, and all numbers are calculated from pixels.
- An image is a file on the disk and not a tensor in memory. So its size is hardly limited, and pixels have a size in
  the real world.
- One node runs for each image. You don't need batches or lists.
- Models are chosen on the node that uses them, with a card that says what they need.

Nodoscope is a project of its own, and not affiliated with Comfy Org. Nodes of ComfyUI don't work here.
