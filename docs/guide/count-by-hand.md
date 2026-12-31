# Is the count right?

The same settings can be nearly perfect for one field and miss every third plant in the next. In our own tests with
young crop plants, the count of a photo was off by 1 % in one field and by 30 % in another
([numbers](../benchmarks.md#young-crop-plants-from-a-drone)). Nobody can see that in the number itself. So count a few
images by hand. It takes minutes, and it is what others will ask you first.

## Click on every object

1. Press **Set points** in the node *Count by hand*. The viewer opens.
2. Click on every object that you see. A click on a point takes it away again. If there is nothing in the image, press
   **Nothing on this image**, because that is a count too.
3. Go to the next image that you want to count. You don't have to do all of them.
4. Press **Done**, and then **Run**.

![The viewer with a photo of a herd of elephants. Each animal has a yellow point, and the viewer says that there are 8 points](../images/counting.webp)

<small>Photo: [The herd approaches](https://www.flickr.com/photos/dalangalma/8197453784/) by ben.hollis, [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/).</small>

If plots or other regions are connected to the node, you count in some of them, and the others stay out.

**How many?** Two or three images with many objects are enough to see whether something is badly wrong, and to correct a
model. For a number in a paper, count five or more, because two can be right by chance.

**Which ones?** Take any, and not those that look wrong. Otherwise your numbers say how good the computer is on the
worst images, or on the best. Hide what the computer has found with <kbd>H</kbd> while you count, so that it doesn't
lead you.

**How to be sure of yourself?** Ask a second person to count the same images. The computer can't agree with both of you
better than you agree with each other.

## What the report says then

*Compare with manual counts* puts both numbers side by side, as a chart and as a table.

![The beginning of a report. A blue box says: 5 counts, 525 found, 565 by hand, 7.1 % too few. In the chart below, each image is a point, and all of them are a little below the line on which both counts are the same](../images/compared.webp)

| Column | What it says |
|---|---|
| `error` | By how much a count is off on average, whether too high or too low |
| `error_pct` | The same, as a share of the mean count by hand |
| `bias` | The same with a sign: below zero, there are too few. If only this is small, the total is right, but not the count of a single plot |
| `agreement` | 1 means that all counts are right |

In a paper, write the error and how many images or plots you have counted, for example: "Compared with counts by hand in
6 plots, the count of a plot was off by 7 % on average." The text for the methods section already says how it was done.

## Let your counts correct the model

A trained model gives every object a score from 0 to 1, and only those above the lowest score count. No score is right
for all fields. *Fit to counts by hand* looks at the images that you have counted, finds the score with which the
numbers fit, and uses it for all images.

With two counted photos of each field, the error of the other photos went from 10.1 to 4.2 % for young crops, and from
24.3 to 22.6 % for trees ([how we know](../benchmarks.md#what-two-or-three-counts-by-hand-are-worth)). It helps where a
model finds too few or too many everywhere, and not where it is wrong in a different way in each photo.

The node checks itself: every image is compared with a score that was chosen without it. If the new score isn't better
than the usual one, nothing changes. If one of your counts doesn't fit the others at all, it asks you to look again,
because a single click by mistake counts as "one object in this image".

The templates *Count young crop plants*, *Count trees in a forest* and *Count animals or other things* have this node
already.

## If you have counted already

**Numbers in Excel:** the first row holds the names of the columns, such as `plot` and `count`. The names of the plots
or images have to be the same as in Nodoscope, but "Plot 01" and "plot-1" are the same. Open the file with *Load table*
and connect it to **By hand** of *Compare with manual counts*.

**Marked objects,** for example from CVAT, Label Studio, Roboflow, LabelMe or QGIS: open them with *Load objects*, and
connect them to *Compare with ground truth*. This says more than two numbers can: which share of the found objects is
real (*precision*), and which share of the real ones was found (*recall*). Outlines from Cellpose, Fiji or QuPath are
opened with *Load labels*.

**Areas,** such as green plants that somebody has painted: *Compare areas* says by how many percentage points the cover
is off.

## Don't fool yourself

- **Choose the settings with some images, and report the result for others.** Whoever turns a knob until five images are
  right has only shown that five images can be made right. If the same counts are used to correct a model and then to
  check it, the editor says so.
- **Look at each image, and not at the total.** Ten plants too many in one plot and ten too few in the next give a
  perfect total.
- **Check again if something changes:** another field, another growth stage, another camera or height.
- **Say it if nobody has counted.** The report does that by itself: "Not validated".
