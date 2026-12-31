# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions follow
[Semantic Versioning](https://semver.org/). Before 1.0, a minor version may change file formats, always with a migration.

## Unreleased

### Since 0.1.0a1, the first version for testers

- If something fails, the terminal also says what to do about it, as the editor does.
- If only some images of a folder have a pixel size, charts and reports name the others, and say what to do.

### Added

- **The editor:** a canvas with nodes, wires that offer only what fits, undo, copy and paste, frames and notes. Nodes light up
  while they work, show what they make, and say when a result is older than the settings. *Try on this image* shows at once
  what a setting does. What takes long says which step it is at, and about how many minutes are left, and the computer doesn't
  fall asleep meanwhile.
- **A short way to a count of your own images.** The first dialog asks whether you want to try sample images or use your own. A
  guide beside the canvas says what to check and what to change, and its links lead to the nodes. The first image appears as
  soon as you have chosen some. If Nodoscope can't read a file, such as that of a microscope or a raw photo, it says what to do
  about it. Whole folders can be dropped on the page.
- **Every node explains itself.** Right-click it and choose *What it does*, or press I: what it is for, when to choose which method,
  what each setting changes, and what it needs. The text goes along with the selection, and names of other nodes lead to them.
- **A manual** with guides, and a page for each node and each template, which are made from the nodes and workflows themselves. It says
  what to photograph and how, how good each template is, and how to find out whether a count is right. F1 opens it, also without the
  internet, and nodes, templates and the wizard for models lead to their page.
- **Nodes say when a result looks wrong,** for example if a threshold has marked the background and not the objects. A yellow
  sign on the node shows it, a line above the picture leads to the setting, and a filter finds the images that it is about.
- **Help for whoever helps you.** *Save a problem report* writes a text with what went wrong, the workflow, the last runs and what
  kind of computer it is, but without images and folders. If a part of the page breaks, the rest goes on, and no work is lost.
- **An AI assistant can do the work.** *Connect an AI assistant* in the menu *File* shows how to do that with Claude, Codex, or a language
  model on your own computer, and `nodoscope mcp` does the same in a terminal. The assistant chooses a workflow, changes settings, looks
  at the pictures and tells you the counts. Every number comes from Nodoscope, with a word on whether anybody has checked it. If you
  have marked or counted something in files already, it says how good the result is. What only a person can do, such as counting by
  hand, stays with you, and the assistant opens the editor for it. It sees the same runs as you do.
- **Care with files from strangers.** A workflow of somebody else can't run programs, and Nodoscope asks before it looks for files on another
  computer. [What files can do, and what stays possible](SECURITY.md)
- **A viewer** for images of any size, with outlines, points and a linked table, a scale bar, a ruler, channels and brightness.
  Classes have the same colours in every image, and a click hides one or shows it alone. Plots show every plant or tree that was
  counted in them.
- **Drone maps:** GeoTIFF files of several gigabytes on an ordinary laptop. A map of 40,000 × 40,000 pixels needs less than 2 GB of
  memory. Parts without data don't count, and sizes are measured on the ground, whatever the projection. *Colour index*, *Measure
  cover*, *Resize to pixel size*, *Crop to regions*.
- **Maps from your own photos:** *Stitch photos* makes one straight map out of the overlapping photos of a drone, with
  OpenDroneMap, a separate free program. One click installs it on Windows. On macOS and Linux, it runs in Docker, and one click
  downloads and starts it. The node shows how far the work is, goes on after a break, stitches large flights in groups that fit
  into the memory, and says in plain words what is wrong if there can't be a map. A map that is finished already goes through,
  so the same workflow works with both.
- **Drone photos without a map,** for a number per hectare in minutes. *Scale from flight height* finds out from the height that the
  drone has written into a photo how large its pixels are. *Leave out overlapping photos* keeps those that show different ground, so
  no plant counts twice.
- **Plots:** from GeoPackage, GeoJSON, shapefile and KML, or drawn on the map and divided into rows and columns. Where a workflow waits
  for a drawing, a file does as well. Counts, cover and averages per plot, also as colours and names on the map.
- **Models:** *Detect objects* finds things with a trained network, in photos and on maps of any size, and counts each of them
  once. A model for everyday things can be downloaded in the editor, which shows its licence and whether it fits this computer.
- *Segment with a model* does the same with networks that say of every pixel what it is, for example crop, weed or soil.
  *Measure cover* gives the share of each class.
- **Your own network:** drop an ONNX file on the page. A wizard finds out how it wants its images, shows what it finds, and asks
  only for what nobody can know. It says so if there were too few images to be sure. If only a person can see which way is
  right, it shows small pictures of all of them. A workflow carries the description of its model, and only the right file fits
  to it. If a network fails in some part of an image, the node says so, and the place doesn't look empty.
- **A model knows what it has learned.** Its card can say how coarse the pixels of an image may be, and how large the largest object
  is. Photos with pixels up to four times coarser still work, with a warning.
- **Better counts for all images from two or three counts by hand.** No lowest score of a model is right for every field. *Fit to counts
  by hand* finds the one with which your counts fit, and uses it for all images. It checks itself with counts that it hasn't used, says
  how far the result is off, and changes nothing if that isn't better. If the same counts are used twice, to fit a result and to check
  it, the editor warns, and the report doesn't call the result checked.
- **Marks from other programs:** *Load objects* opens boxes, outlines and points from COCO, YOLO, Pascal VOC, LabelMe, map files
  and tables. *Compare with ground truth* gives a score for each class. Dropped on the page together with their images, they
  become two connected nodes.
- **Five templates with samples.** *Count and measure nuclei*, *Count trees on a map* and *Measure green cover* run at once, with
  images that are part of the package. *Count animals in photos* has twelve photos and the marks of 67 animals, and needs a model of
  42 MB. *Count trees from drone photos* goes from 86 photos of an orchard to a map and the trees in each block.
- **Seven templates for your own images,** with a guide each: count and measure objects, measure green cover, count animals or
  other things, count trees from drone photos or on a finished map, and *Check your own model*, which says how good your network
  is. *Count young crop plants* and *Count trees in a forest* download their models after a click, 42 and 131 MB, from
  [huggingface.co/nodoscope](https://huggingface.co/nodoscope).
- **Sizes in settings can be real ones,** such as 2 µm, 13 cm or 0.4 m², in *Smooth*, *Subtract background* and *Clean up*. So the same
  workflow suits images with other pixels.
- *Summarise* and *Count per region* can count each class, or each value of another column, by itself. On maps they also give the
  density per hectare.
- **A report,** as a web page and as a PDF file: the most important numbers, pictures, charts, tables, and how the results were made.
  It begins with how good the result is, compared with what a person has counted or marked. Without such a comparison, it says
  "Not validated", and which node waits for your counts. If there are fewer than five, it says that they can be right by chance. It
  also says what failed, what is missing, and which settings, versions and files were used. One input takes the wires of as many
  nodes as you like.
- **Tables** from CSV, Excel, OpenDocument and Parquet. *Add columns to regions* brings treatments and varieties to plots.
- **Counts by hand,** made in the viewer or brought as a table. *Compare with manual counts* says how far the result is off.
  *Compare areas* does the same for masks that were made by hand. Points on images that aren't there any more change nothing, and
  the node names these images. It also names a count that is much further off than the others, as after one click by mistake.
- **Nobody has to finish before the computer starts.** A node for which somebody still has to draw plots or count by hand shows a
  hand and says so. Everything that doesn't need it runs meanwhile.
- Exports open where they belong in QGIS and similar programs: GeoPackage, GeoJSON, label images, and with *Export image* also
  maps and images with all their channels.
- Tables are saved as Excel files, in which 12.5 stays a number on every computer, or as CSV files for other programs.
- Three charts: histogram, bar chart and scatter plot.
- Pictures of results, with a scale bar and a legend: *Draw objects* has outlines, numbers and plots. *Draw labels* colours
  everything that was marked, so anybody sees at once what counted as a plant.
- Everything works with the keyboard alone, in light, dark and high-contrast themes. Whoever dictates text can switch off the keys
  that are only a letter.
- Nodoscope starts on any Python. If it can't use the one that it finds, it gets another one by itself. Whoever doesn't use a
  terminal starts it with a double click: a small file for Windows or macOS brings all that it needs into one folder. Models can
  come along in the same zip file.
- `nodoscope run` runs a workflow and writes a results folder with a record of every setting, version and input. Finished
  work is kept, so a second run or a changed setting repeats only what is needed.
- The record of every run has a text for the methods section of a paper, with the settings that were used and numbered
  references.
- `nodoscope` starts a server on this computer and opens the editor in the browser. Only this computer can reach it, and only
  with its key.
- `--set` understands the names of the file and those of the editor, and switches nodes on and off.
- `nodoscope check`, `nodes`, `sample`, `model` and `program` look for problems, explain the nodes, and bring sample data, models
  and OpenDroneMap.
- 41 nodes. For microscopy and other images: load, scale, channels, smooth, background, threshold, clean up, split, measure,
  filter, summarise, compare with ground truth, draw, export, charts.
- Sample data to download: 200 images of nuclei, on which the template reaches an average F1 of 0.81, and 86 drone photos of an
  orchard. A download goes on by itself if the line breaks.
- Results carry the workflow that made them: reports, tables, pictures, maps, GeoJSON and GeoPackage files. Drop one on the page to
  open it.
- `nodoscope doctor` checks whether this computer is ready: Python, memory, disk space, graphics card and OpenDroneMap.
