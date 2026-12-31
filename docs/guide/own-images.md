# Count in your own images

## 1. Choose what you want to do

Press **Templates** at the left, and choose **Use your own images**. Each template is a finished workflow for one job.

![The window with the templates for one's own images. Each has a picture, a name and a few words on what it does](../images/start.webp)

<small>Photos: [zebras](https://www.flickr.com/photos/davidberkowitz/5699107573/) by David Berkowitz, [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/), and an orchard by [Sergio Vélez and others](https://doi.org/10.5281/zenodo.7271542), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).</small>

| You want to | Choose | What it needs |
|---|---|---|
| Count and measure what stands out from its background: cells, spores, seeds, colonies | *Count and measure objects* | Photos or TIFF files |
| Measure how much of the ground plants cover | *Measure green cover* | Photos taken straight from above, or a map from a drone |
| Count young plants of maize, sugar beet or sunflower | *Count young crop plants* | Photos taken straight from above, from 18 m or lower, or a map |
| Count trees in an orchard | *Count trees from drone photos* | A finished map, or all photos of one flight |
| Count trees in a forest, also where they touch | *Count trees in a forest* | The same as for an orchard |
| Count animals, people, vehicles and other everyday things | *Count animals or other things* | Photos |
| Find out how good a model is that you have trained | *Check your own model* | An ONNX file, and images in which the objects are marked |

Nothing fits? Take the one that is closest, and exchange steps. [The editor](editor.md) explains how.

## 2. Choose your images

The template asks for them. Go to their folder, and press **Use this folder**. Or select some of them, and press the
button with their number. Your files stay where they are and are never changed.

- **Photos and TIFF files work.** Files that only the program of a microscope reads, such as CZI or ND2, have to be
  saved as TIFF first, in that program or with [Fiji](https://fiji.sc). [All kinds of files](files.md)
- **Take the original files.** Pictures from a chat, a slide or a screenshot are smaller, and nobody knows any more how
  large a pixel is.
- **Is each channel a file of its own?** Type a part of the name into **Only names with**, such as `_w1`.
- **Treat all images alike.** One threshold can only fit all of them if they were taken with the same light, exposure
  and magnification, or from the same height.

The first image appears at once, and a guide opens beside the canvas. It says step by step what to look at and what to
change.

![The editor with a template, right after somebody has chosen images. At the left is the guide with numbered steps, in the middle the workflow, and at the right the first image](../images/guide.webp)

## 3. Find good settings with one image

1. Press **Run**, and look at the result in the viewer.
2. Change one setting, as the guide says. **Try on this image** shows at once what it does.
3. Look at other images, too: the darkest and the brightest one, one that is nearly empty, and one that is full.

**A yellow sign on a node is a warning.** Click on it to read what looks wrong, for example that the background was
taken for an object. Then click on the name of the image above the picture: the list of all images can show only those
with a warning.

## 4. Run all of them

Press **Run**. The node that works says how many images are done and, after a while, how many minutes are left. You can
go on with other things. The computer doesn't fall asleep in the meantime, as long as its lid is open. **Stop** keeps
what is finished, and the next run goes on from there.

If an image can't be read, the others go on. The results wait until you say **Continue without it**, and then the report
names it.

## 5. Find out whether the count is right

**Don't trust a number that nobody has checked.** Press **Set points** in *Count by hand*, and click on every object in
two or three images. Then run again. [Is the count right?](count-by-hand.md) says how many to count, and what the
numbers mean.

## 6. Save the results

**Save results…** makes a folder with tables, pictures, a report and a record. [Results and papers](results.md) says
what is in it.

Save the workflow, too, with <kbd>Ctrl</kbd>+<kbd>S</kbd>. The next time, open it, choose the new images, and run it.
With the same settings, the results can be compared.
