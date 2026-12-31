# Workflow file

JSON in UTF-8, ending in `.nodoscope.json`. The first field is the format number.

```json
{
  "nodoscope": 1,
  "name": "Count nuclei",
  "requires": { "packs": { "core": "0.1.0" } },
  "nodes": {
    "n1": { "type": "core.load_images", "version": "1.0.0", "params": { "source": "sample:nuclei/images" } },
    "n2": { "type": "core.threshold", "version": "1.0.0", "params": { "adjust": 0.9 }, "ui": { "x": 320, "y": 0 } }
  },
  "wires": [{ "from": ["n1", "image"], "to": ["n2", "image"] }]
}
```

- **`params`** holds only settings that the user changed. Everything else has the default of that node version.
- **`version`** is the version of the node when the file was saved. If the installed node is newer, the check says so.
- **`mode`** is `run`, `mute` (doesn't run, nor does anything that needs it) or `bypass` (passes its input on unchanged).
- **`ui`, `groups` and `notes`** never change a result.
- **`python_nodes`** holds the source code and hash of nodes written by the user. It doesn't run before the user trusts that hash.
- **File settings** hold a path, a list of paths, a folder, a pattern such as `flight/*.tif`, or `sample:<name>`. A relative path
  starts at the folder of the workflow file. In a pattern, small and capital letters are the same on every computer.
- **`requires.models`** holds the whole [card](models.md) of every model that the workflow uses. The settings of the nodes
  name the models by their `id`.
- **Unknown fields are errors.** A file with a higher format number is refused with a request to update.

## Results that carry their workflow

A result holds a copy of its workflow, so dropping it on the canvas opens the workflow again.

| Result | Where the copy is |
|---|---|
| PNG | `iTXt` chunk with the keyword `nodoscope` |
| TIFF | XMP (tag 700), in the field `workflow` whose namespace is the address of this page with a `#`. The packet and a new list of tags for the first page are at the end of the file |
| JPEG | The same XMP, in an `APP1` segment, if the workflow has less than 64 kB |
| HTML | `<script type="application/json" id="nodoscope-workflow">` at the end of the body. Browsers don't show or run it |
| PDF | Attachment `workflow.nodoscope.json`, added as an incremental update. PDF readers can save it. A PDF/A-3 stays one |
| GeoJSON | Field `nodoscope` at the top level, after the features |
| GeoPackage | Table `gpkg_metadata`, in the row whose `md_standard_uri` is the address of this page. QGIS and GDAL show it as a description of the file |
| Excel | A part `customXml/item1.xml` with one element, `workflow`, whose namespace is the address of this page. It is still there when somebody changes the table in Excel and saves it. So look in every `customXml/item….xml` |
| CSV and everything else | In the same results folder: `run.json`, and the workflow file itself |

Everything else in the file stays as it is: pixels, pages, coordinates, what a camera or another program has written. A TIFF or
JPEG file that has XMP already, a TIFF file for reading over the web (COG), a PDF file with attachments, and files that are
built in an unusual way are copied without a workflow. It is still in `run.json`.

**The copy never contains folders, user names or keys.** File settings hold only the names of files, and long lists are cut.
In other settings, only the last part of every path stays. The versions are those of the nodes that ran. A test looks for
folder names and the user name in every result.

**It does say where a field is** if somebody drew plots or points on a map, because these are settings with coordinates.
Exported maps and tables with places say it too.
