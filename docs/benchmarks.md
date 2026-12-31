# How good are the results?

The counts, areas and maps on this page come from the programs in [`benchmarks/`](../benchmarks). They get the images from their
publishers and run the nodes like a user would, so you can repeat them.

**Your images are different.** These numbers say what is possible, not how good your count is. So count some of your own images or
plots by hand. *Compare with manual counts* then says how far the result is off, and
[*Fit to counts by hand*](#what-two-or-three-counts-by-hand-are-worth) makes the count of a model better as well. A report without a
comparison says "Not validated".

## Counts

| Job | Checked with | F1 | The total | Off by, for each image |
|---|---|---|---|---|
| Nuclei under a microscope, without a model | 50 images, 5,720 nuclei outlined by hand | 0.81 (average F1) | 9 % too low | 10 of 114 nuclei |
| Animals, people and everyday things, with D-FINE S | 500 photos, 3,811 things | 0.66 | 2 % too low | 2.1 of 7.6 things |
| Trees from an airplane, with DeepForest | 194 photos, 6,633 trees | 0.72 | 9 % too low | 8.7 of 34 trees |
| Young crop plants from a drone, with our own model | 51 photos of eight fields, 7,455 plants | 0.86 (mean of the fields) | 9 % too low | 10 % of the plants |

**How to read this.** *Precision* is the share of the found objects that are right, *recall* the share of the real objects that were
found, and *F1* is high only if both are. *Off by* is the mean distance between the found and the true number in an image. The
total alone says little: if 20 objects are missed and 20 others are invented, it is right.

**Which images have chosen the settings?** For nuclei and crop plants, others than these. For DeepForest and D-FINE, the lowest score
was chosen with the same photos, so their total may look a little too good. For trees we have tested that: if the score for each
place is chosen without the photos from there, F1 stays at 0.72, and the count is off by 9.1 instead of 8.7. No model was trained
with any of the images. But ours has seen other photos of one of the eight crop fields.

### Nuclei

[BBBC039](https://bbbc.broadinstitute.org/BBBC039), the 50 test images that [Caicedo et al.
(2019)](https://doi.org/10.1002/cyto.a.23863) used. Average F1 is the mean of ten F1 scores, for an overlap of more than 0.50, 0.55,
… 0.95, so it also says how good the outlines are.

| Method | Average F1 |
|---|---|
| U-Net, trained with images of this kind | 0.85 |
| **The template *Count and measure nuclei*** | **0.81** (0.78 to 0.83, 95 %) |
| DeepCell, trained with images of this kind | 0.78 |
| CellProfiler, advanced pipeline | 0.74 |
| CellProfiler, basic pipeline | 0.72 |

Small fragments are what it misses most.

### Trees from an airplane

The [NEON tree benchmark](https://github.com/weecology/NeonTreeEvaluation), with pixels of 10 cm. DeepForest itself reaches a precision
of 0.62 and a recall of 0.77. *Detect objects* gives the same with the same values, and 0.71 and 0.73 with the values on its card,
which count better. It works for crowns of 2 to 6 m. Of smaller crowns, it misses more than half.

### Young crop plants, from a drone

Fields in France and one in the United States ([three crops](https://zenodo.org/records/4890370),
[MatchPlant](https://doi.org/10.5281/zenodo.14856123)), in which people have marked every plant. Seven of the eight are at places that
the model has never seen.

| Field | Photos | Plants | Half of the plants are wider than | F1 | The total | Off by, for each photo |
|---|---|---|---|---|---|---|
| Sugar beet, Bucy, first date | 7 | 634 | 13 cm | 0.98 | right | 0.9 % |
| Sugar beet, Bucy, second date | 6 | 558 | 24 cm | 0.96 | 4 % too low | 4.3 % |
| Sunflower, Rivière | 8 | 634 | 24 cm | 0.94 | 1 % too high | 3.5 % |
| Maize, MatchPlant | 9 | 3,503 | 19 cm | 0.90 | 2 % too high | 2.1 % |
| Maize, Menainville | 6 | 620 | 12 cm | 0.87 | 5 % too low | 5.6 % |
| Sunflower, Terres Inovia | 4 | 385 | 11 cm | 0.80 | 15 % too low | 14.6 % |
| Maize, Blois | 7 | 579 | 12 cm | 0.79 | 19 % too low | 19.6 % |
| Maize, Hermine | 4 | 542 | 8 cm | 0.67 | 30 % too low | 30.3 % |

It finds nine of ten plants that are wider than 10 cm, and half of those with 6 to 8 cm. So the count can be nearly perfect in one
field and a third too low in the next. **Count two or three photos of every field by hand.** The next section says what that is worth.
Photos with pixels of 5 mm, from twice as high up, give almost the same results. With 10 mm, from 36 m, the count of a photo is off
by 14 % on average instead of 10 %.

The network that comes with the photos of MatchPlant has an F1 of 0.92 in its own field, a little more than ours, and its count of a
photo is off by 5.5 %. In the other seven fields it finds next to nothing.

### What two or three counts by hand are worth

*Fit to counts by hand* looks at the photos that somebody has counted, finds the lowest score with which the numbers fit, and uses it
for all photos. We tried that with the crop fields and the trees above. For each place, the program takes a few photos, and what people
have marked in them stands for counts by hand. The table says by how much the count of the *other* photos is off, as a mean of the
places.

| Counted photos | Young crops, before | After | Trees from an airplane, before | After |
|---|---|---|---|---|
| 2 | 10.1 % | **4.2 %** | 24.3 % | **22.6 %** |
| 3 | 5.9 % | **2.8 %** | 26.7 % | **24.0 %** |
| 5 | 6.4 % | **2.4 %** | 23.3 % | **22.2 %** |

It helps where the model is wrong: maize at Hermine gets from 30 to 8 %, and at Blois from 19 to 4 %. Where the model is right, little
changes. For trees it does less, because there the model finds too many in one photo and too few in the next. The node also says how
far a count is off that nobody has made by hand, and that was right within 2 points on average. (Places with few photos aren't in all
rows, so these can't be compared with each other.)

### Trees in an orchard, from drone photos

The template *Count trees from drone photos* makes one map of 86 photos of a [pistachio
orchard](https://doi.org/10.5281/zenodo.7271542) and finds 420 trees on it by their colour, without a model. *Count trees on a map* does
the same with a small map of this orchard, which comes with Nodoscope and has larger pixels. It finds 423. **Nobody has counted the trees
by hand yet.** But they were planted in a pattern, so we know where there should be one:

| 428 places in the pattern | Pixels of 2 cm | Pixels of 10 cm |
|---|---|---|
| With exactly one tree | 410 | 408 |
| With more than one | 0 | 2 |
| Without a tree that was found. In some of them, the tree may have died | 18 | 18 |
| Found where no tree should be, such as weeds | 10 | 11 |

On two other maps of the same photos, with pixels of 2 cm, it finds 422 and 432 trees, and exactly one at 407 and 409 places. The
smallest size of a tree was chosen with this orchard. For yours, look at the picture and choose your own.

Sizes in the settings are real ones, such as 13 cm, so they suit maps with other pixels. With sizes in pixels, chosen for 2 cm, only 372
places have exactly one tree on the small map.

### Everyday things

500 test photos of [COCO](https://cocodataset.org). *Detect objects* finds the same 113 objects in ten of them as the original
program, at most 0.006 pixels apart.

## Areas

**Green cover without a model.** On 1,650 photos of 26 crops from [VegAnn](https://doi.org/10.1038/s41597-023-02098-y), with masks drawn by
hand, *Colour index* and *Threshold* are off by 15 percentage points on average, and by less than 6 in half of the photos. It sees
only what is green, so it is right for young crops and wrong for ripe ones: 5 points for sugar beet, 23 for wheat, and 33 for
sorghum.

## Maps from drone photos

*Stitch photos* makes one map of the same 86 photos with [OpenDroneMap](https://github.com/OpenDroneMap/ODM). The publishers have
measured five plates on the ground to 1 cm, so we can say how far each of them is off on the map.

| | The whole map is off by | Then a plate is still off by | Distances of 42 to 126 m |
|---|---|---|---|
| With the positions of the drone only (four maps) | 1.1 to 1.2 m | 19 to 25 cm | −0.41 to +0.45 % |
| With four of the plates as ground control points (two maps) | 0.02 m | 4 cm | −0.16 to +0.18 % |

The fifth plate, which OpenDroneMap didn't know about, was off by 9 cm. So sizes and counts are right without control points, and
plots from another map need them.

## Large images

A program makes a map of 40,000 × 40,000 pixels: 64 hectares with 11,809 trees, and we know the place of each. Then Nodoscope finds,
measures and counts them in 16 plots, draws them, and saves tables and shapes, on a laptop without its graphics card.

| What | Result |
|---|---|
| Trees that were found | 11,809 |
| Plots with exactly the right number | 13 of 16. The other three are off by one tree |
| Time | 5 minutes. 10 if DeepForest also looks at the whole map |
| Memory | 1.6 GB for all processes together, with DeepForest or without |

The other numbers come from our tests, and from runs with a [map of the publishers](https://doi.org/10.5281/zenodo.7271542) of the
orchard, 24,894 × 21,973 pixels or 2.9 GB.

| What | Result |
|---|---|
| 25,000 rectangles at the edges of the parts in which a large image is looked at | None lost, none counted twice |
| The same scene with pixels of 2, 5 and 10 cm | The same count |
| 12 nodes, from the file with the map to counts and cover for each plot | 65 s |
| Trees on this map, with DeepForest | 80 s, with 0.9 GB of memory |
| Tree cover on this map, with a network that looks at every pixel | 42 s, with 1.6 GB of memory |

## Time

On a laptop with a Ryzen 9 5900HS, 16 GB of memory and Windows 11, without its graphics card.

| What | How long |
|---|---|
| From `uvx nodoscope` on a new computer to the first result | 36 to 63 s, with a fast connection |
| 200 images of nuclei, 696 × 520 pixels, with a picture of each | 51 s |
| The same again, or with another setting at the end | 2 s, because finished work is kept |
| 86 drone photos of 17 megapixels to one map, with OpenDroneMap | 11 to 13 minutes |
| One look of a network at 640 × 640 pixels | 0.08 s for D-FINE N, 0.2 s for D-FINE S |

## How to repeat this

You need the source code, see [CONTRIBUTING.md](../CONTRIBUTING.md). Each program says with `--help` what it does and what it
downloads.

| | Time | Download | It fails if |
|---|---|---|---|
| `uv run python benchmarks/nuclei.py` | 0.5 minutes | 81 MB | average F1 is below 0.72 |
| `uv run python benchmarks/photos.py <folder>` | 2 minutes | 321 MB, and the model | other values than those on the card are much better |
| `uv run python benchmarks/trees.py <folder>` | 4 minutes | 117 MB, and the [model](../training/README.md) | the same, or DeepForest itself is better |
| `uv run python benchmarks/stand_count.py <folder>` | 7 minutes | 0.7 GB, and the [model](../training/README.md) | F1 is below 0.85, another score is much better, or the network of MatchPlant counts its own field better |
| `uv run python benchmarks/by_hand.py <folder> <folder>` | 10 minutes | The two above, with their folders and models | counts by hand help less than they did, or the node promises too much |
| `uv run python benchmarks/orchard.py` | 13 minutes | 630 MB, and OpenDroneMap | a distance is off by more than 1 %, or a tenth of the places has no tree |
| `uv run python benchmarks/orchard.py --small` | 10 seconds | Nothing | a tenth of the places on the small map has no tree |
| `uv run python benchmarks/large.py` | 6 minutes | Nothing, but 15 GB on the disk for a while | it needs more than 2 GB of memory, or a count is off by more than 0.5 % |
| `uv run python benchmarks/assistant.py <model>` | 12 minutes, or 25 without a graphics card | [Ollama](https://ollama.com), and a language model in it | fewer than half of the answers of the language model have the right numbers |
| `uv run python benchmarks/cover.py <folder>` | 4 minutes | [VegAnn](https://doi.org/10.5281/zenodo.7636408), which you unpack yourself | cover is off by more than 16 points |
