# Results and papers

What you get after a run, how to use it in a paper, and how somebody else opens the same workflow from your report.

## Save them

**Save results…** appears when a run has finished. It makes a new folder with everything that the nodes of the category
Output have written:

| File | What is in it |
|---|---|
| `report.pdf`, `report.html` | The numbers, pictures and charts, how good they are, and how they were made. The web page works without the internet |
| `counts per image.xlsx` and others | The tables, for Excel, LibreOffice or Google Sheets |
| `Pictures/` | Each image with what was found in it |
| `….nodoscope.json` | The workflow. Open it with Nodoscope |
| `run.json` | The record: all settings, versions, models, times and warnings, and a fingerprint of each input file, so that anybody can check that they have the same ones |

Until you save them, results stay in [Nodoscope's own folder](install.md#where-it-keeps-its-files), and older ones are
deleted when it gets too large.

## The report

*Report* puts together whatever you connect to it, in this order. Give the nodes good names, because these are the
headings.

- **Is it right?** With counts or marks made by hand, it says how far off the computer is. Without them, it says "Not
  validated".
- **What went wrong?** Images that failed, those that you left out, and what nodes have warned about.
- **How was it made?** A text for the methods section says what was done, with the settings that were used and with
  references. Copy it, and add what the program can't know: what was photographed, where, when and how.
- **With what exactly?** All settings and versions are at the end.

![The beginning of a report. It says first how good the result is](../images/report.webp)

The PDF file follows the standards for archives and for screen readers (PDF/A-3 and PDF/UA-1).

## Open a result again

Drop any of these on the canvas, and the workflow that made it opens: the report, an Excel table, a picture, a chart, a
map or a GeoPackage. If there is something on the canvas already, an Excel table is also a table that you can work with,
so the editor asks. CSV files can't hold a workflow. Keep them together with the workflow file.

So in half a year, you can see how a number was made. And others can repeat it, with your images or with their own. A
workflow holds no folders and no names of yours. [What it holds](privacy.md#what-is-in-the-files-that-you-pass-on)

## Go on in other programs

| Program | Take |
|---|---|
| Excel, LibreOffice, Google Sheets | The `.xlsx` files of *Export table*. If your Excel writes 12,5 instead of 12.5, don't take CSV files |
| R, Python | *Export table* with the format CSV |
| QGIS, ArcGIS | A GeoPackage from *Export objects*, and the map from *Export image* |
| Fiji, napari, CellProfiler | *Export objects* with the format *Label image*, in which each object has a number |
| QuPath | *Export objects* with the format *Outlines (GeoJSON)* |
| Word, PowerPoint, LaTeX | The charts, and the pictures of *Draw objects*. **Picture width** makes the letters in a chart fit the column of a journal |

## In a paper

1. Take the methods text and the references from the report.
2. Say how the result was checked: how many images or plots somebody has counted, and how far off the count was.
3. Put the results folder, or at least the workflow and `run.json`, into the supplement or into an archive such as
   [Zenodo](https://zenodo.org), together with the images.

## Many folders

For the images of the next season, open the workflow, choose the new folder, and run it. For many folders at once, there
is [the command line](command-line.md).
