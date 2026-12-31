# Plots, blocks and wells

A field trial needs a number for each plot, and not one for the whole map. The same holds for blocks of an orchard, or
the wells of a plate. In Nodoscope, all of these are *regions*.

## Draw them

1. Connect the map or the photo to *Draw regions by hand*, and press **Draw** on the node. The templates for drones have
   this node already, as "Plots", "Blocks" or "Areas".
2. Choose **Rectangle**, and click on the corner of the first plot. The second click is at the other end of this side of
   the trial, and the third on the opposite side. So the rectangle can lie at any angle. For a field with another form,
   choose **Other shape**.
3. **Divide into plots:** type how many **Rows** there are, how many **Plots in a row**, and how wide the gaps are. The
   lines move at once, so you see when they fit.
4. **Names** gives them numbers in your way, also **Back and forth**, as somebody walks through a field. **Next corner**
   and **Other end** choose where the first plot is.
5. Press **Done**, and then **Run**.

![The map of an orchard with a rectangle that somebody has drawn at an angle. It is divided into two rows of four plots, A1 to B4. At the right are the settings for that](../images/drawing.webp)

<small>Map: made from photos by [Sergio Vélez and others](https://doi.org/10.5281/zenodo.7271542), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The same holds for the next one.</small>

On a map, plots keep their place on the ground. So the same drawing fits the map of your next flight, whatever its pixel
size, if both maps are in the [right place](drone-photos.md#in-the-right-place). For photos of plates that always lie in
the same place, switch on **On every image**.

## Or open them from a file

If you have the plots in a file already, for example from QGIS, press **File…** on the node instead of **Draw**. Or drop the
file on the page: as long as nothing is drawn, that node takes it. It has become *Load regions* then, and all its wires
stay.

*Load regions* reads GeoPackage, shapefile (also as a zip file), GeoJSON, KML and FlatGeobuf. The coordinates are
converted to those of your map. The names come from a column such as `plot`, `name` or `id`, or from the one that you
choose under **Names from**.

## Count or measure in them

| You want | Node |
|---|---|
| Number of plants, trees or cells in each plot, and per m² or hectare | *Count per region* |
| Share of the ground that is green, or another area | *Measure cover* |

An object belongs to the plot that holds its centre. The viewer shows each one that was counted, so you can see whether
weeds are among them, or whether a plant is missing. The density refers to the part of a plot that the map shows, so it
isn't too low for a plot at the edge.

![The same orchard with seven fields. The table at the right has one row for each field, with its green cover in percent and its area](../images/plots.webp)

## Add the treatment, and compare

*Add columns to regions* takes a table from Excel with one row for each plot: treatment, variety, block, yield. The rows
find their plots by name, and "Plot 01" and "plot-1" are the same. Then a *Bar chart* or a *Scatter plot* can compare
the treatments, and *Draw objects* can show the plots in the colours of a column, by **Colours by**.

For statistics, take the table that *Export table* writes to R, Python or your usual program. It has one row for each
plot, with everything that is known about it.

## Take the results to QGIS

*Export objects* writes a GeoPackage with the plots or with every single tree, and *Export image* the map itself as a
GeoTIFF. Both open in QGIS and ArcGIS in the right place. The plots have all numbers as columns, so you can colour them
there.

A GeoJSON file of a map has longitude and latitude, for Google Earth and websites.

## Work on a small piece first

A large map takes minutes. Add *Crop to regions* after it, and draw a rectangle around a small piece. Find good settings
there. Then bypass that node with <kbd>Ctrl</kbd>+<kbd>B</kbd>, and run the whole map.
