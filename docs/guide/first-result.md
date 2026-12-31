# See a first result

This takes five minutes and needs no images of your own. Five images of cell nuclei come with Nodoscope. In each of
them, a person has drawn the outline of every nucleus, so we can see how often the computer is right.

## Run it

1. [Start Nodoscope](install.md). In the window **Welcome to Nodoscope**, choose *Count and measure nuclei* below **Try
   with sample images**. If you don't see this window, press **Templates** at the left.
2. Press **Run**. One node after the other turns green, and each shows a picture of what it made. On a laptop, this
   takes about ten seconds.

A node is one step. The lines between them say what goes where: the images go from *Load images* to *Threshold*, which
finds everything that is brighter than its background. *Clean up* removes specks, and *Split touching objects* cuts
nuclei apart that touch. Then *Measure objects* measures each of them.

![The editor after the run. Every node has a green sign and a picture of its result. The viewer at the right shows an image with an outline around each nucleus](../images/editor.webp)

## Look at it

1. Click the picture in **Measure the nuclei**. It opens large at the right, in the viewer, with an outline around each
   nucleus. The wheel of the mouse zooms.
2. Click on a nucleus. Its row in the table below is marked. Click on a row, and the picture shows that nucleus.
3. The two arrows above the picture go to the next image, and so do the keys <kbd>[</kbd> and <kbd>]</kbd>.
4. Click the picture in **Report**. It has everything together: the counts, the sizes, some pictures, and how good the
   result is.

![The report. A blue box at the top says how many nuclei were found, and how many of them are right. Below are the counts, and a chart with the sizes of the nuclei](../images/report.webp)

**Is it right?** People have marked 565 nuclei in these five images. The computer has found 525, and 508 of them are
real. So 97 % of what it found is right (the *precision*), and it found 90 % of what there is (the *recall*).

## Change something

1. In **Threshold**, move **Adjust** from 0.85 to 1.2. That node and all after it now say that they **will run next
   time**, because their results are from before the change. The others are still right.
2. Press **Try on this image**, beside **Run**, or <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>Enter</kbd>. Only the image in
   the viewer is counted again, which takes a moment. The outlines are too narrow now, because only the bright middle of
   each nucleus is above the threshold.
3. Press <kbd>Ctrl</kbd>+<kbd>Z</kbd>. The setting goes back, and so do the results. Whatever was calculated once is
   kept, and nothing runs twice.

This is how you find good settings: change one thing, try it on one image, look, and run all of them at the end.

## Take the results with you

1. Press **Save results…** and choose a folder. It gets tables for Excel, pictures, the report as a PDF file and as a
   web page, and a record of how everything was made.
2. Press **Templates** and choose **Empty canvas**. Then drag `report.pdf` from the new folder onto it. The workflow
   opens again, just as it was. That works for everybody who gets this file from you.

## Would you rather see a map?

*Count trees on a map* works in the same way with a small map of an orchard, which also comes with Nodoscope. It finds
the trees by their colour, and counts them in each of six blocks.

Now [do the same with your own images](own-images.md).
