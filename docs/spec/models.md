# Models

A model is an ONNX file with a trained network, and a **card**: a JSON file that says what the network needs, what it finds,
and who may use it. Without the card, nobody can use the network rightly, because the file says nothing about colours, sizes
or names.

```json
{
  "nodoscope_model": 1,
  "id": "wheat-heads",
  "name": "Wheat heads",
  "about": "Finds the heads of ripe and green wheat in photos from 2 to 3 m above the ground.",
  "task": "detect",
  "file": {
    "name": "wheat-heads.onnx",
    "sha256": "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
    "bytes": 12233445
  },
  "classes": ["wheat head"],
  "input": { "width": 640, "height": 640 },
  "output": { "layout": "table", "boxes": "output0", "corners": "centre", "unit": "px" },
  "looks_at": "tiles",
  "pixel_size": 0.0005,
  "unit": "mm",
  "score": 0.35,
  "overlap": 0.5,
  "licence": "CC-BY-4.0",
  "commercial": "yes"
}
```

All fields are in [schema.json](schema.json) under `ModelCard`. What has its default can be left out.
`nodoscope model wheat-heads.onnx --card card.json` adds a model of your own. There, `file` can be left out too.

`nodoscope model <folder>` adds every model in a folder: each `.onnx` file with the `.json` file of the same name as its card.
If a card or a file is wrong, nothing is added. If a name already belongs to another model on this computer, that model stays, the
new one is left out, and the command says so. The zip file for people without a terminal can bring models in this way.

**Most people don't have to write a card.** The editor reads the file, tries the network with an image, and shows what it finds.

- **The file says:** how large its input is, and often the names of its classes. Files from the programs of Ultralytics say
  everything. Files from Hugging Face often have settings next to them, and those are read too.
- **The program guesses:** what the answers mean, from their names, shapes and numbers. For this, it lets the network look at
  grey noise.
- **The program can find out:** which brightness and which order of colours the network needs. It shows the network up to eight
  images, and their mirror images. In the right way, the network finds the same things in both. In a wrong way it finds
  little, or hundreds of things that are different each time.
- **The image says** whether the network sees all of it at once. If it is a map, or larger than any photo, it is shown in parts.
- **The user decides,** with the boxes on the image in front of them. Nothing is guessed while a workflow runs.

If the network is in two files, as PyTorch writes them, they are joined, and the model is the joined file. The same two files
always give the same one. Files of PyTorch itself (`.pt`, `.pth`) are never opened, because they can run any program. The
message says how to turn one into an ONNX file.

## Where models are

| | Card | File |
|---|---|---|
| Those that come with Nodoscope | In the package | Downloaded from its publisher when the user asks for it, into `models/<id>/` in Nodoscope's folder |
| Those that the user adds | `models/own/<id>/card.json` | Copied to the same folder |

A file is used only if its SHA-256 is the one on the card. **A model with another file gets another id,** so a workflow that
names a model always means the same network.

**In a workflow,** the setting holds the `id`, and `requires.models` holds the whole card as it was when the workflow was saved.
So whoever gets the workflow needs only the file, and doesn't have to describe the model again.

| On this computer | What happens |
|---|---|
| A model with this `id` and the same file | It is used. If its card says something else that can change results, the check says so |
| Another file with this `id`, or none | If there is a model with the same file under another name, its file is used with the card of the workflow. Otherwise the node can't run until the user has downloaded or added the file |

**What changes a result.** The file, the classes, `input`, `output`, `looks_at`, `pixel_size`, `score`, `overlap` and `largest` are part
of the cache key. Everything else is written for people, so a better description doesn't repeat any work.

## What the network gets

`input` describes one image, as decimals: N × channels × height × width. It is prepared in this order:

1. The channels are put in the order of `channels`. They are found by their names, so an image can have them in another
   order. If a name is missing, the node says so and doesn't guess. An image with one channel is used for all of them, and
   `grey` is the brightness of red, green and blue.
2. The image gets the size of the input. With `looks_at: "tiles"`, a part of the image is cut out that has the pixel size with
   which the network was trained. A new pixel is the mean of the old ones that it covers. With `"image"`, the whole image is
   made that small, and `fit` says what happens to its shape.
3. Black becomes 0, and the largest value becomes `white`. In images with 8 bits, these are 0 and 255. In all others, black is
   the darkest value of the image and white its brightest, without the 0.2 % at both ends. They are the same for all channels.
4. `mean` is taken away, and the rest is divided by `sd`.

Pixels without data get the mean colour of all others that the network sees. Black would look like a shadow, and a network that
sees much of it can go wrong everywhere in the picture. Gaps that are narrower than 16
pixels get the colours next to them, because some files call every white pixel "no data". If an
image is smaller than the input, the rest gets the mean colour of the image too, unless `fill` names a brightness, because the
network has learned it so.

The input can also be N × height × width × channels, as in networks from Keras, and take decimals with 16, 32 or 64 bits, or whole
numbers with 8. The file says which.

## Where the answers are

| `layout` | What the file gives | Who writes it |
|---|---|---|
| `boxes` | Two outputs: K × 4 numbers for the boxes, and K × classes scores | D-FINE, RT-DETR and others from Hugging Face; RF-DETR; the models that we export |
| `table` | One output with a line for each candidate: the box, a score for each class, and with `masks` some numbers for its outline. Lines and columns may be swapped | YOLO models, as their programs export them |
| `list` | Finished objects: boxes, scores and numbers of classes in three outputs, or in the columns of one, which are the box, the score, the class and what `masks` needs | D-FINE and RT-DETR from their own programs; torchvision; YOLO models that remove overlaps themselves |
| `pixels` | Classes × height × width, or the number of the class for each pixel | U-Net, DeepLab, SegFormer and others that say of every pixel what it is |

- `corners` and `unit` say how a box is written.
- `finish` says what is left to do if the scores aren't between 0 and 1 yet: `sigmoid` if each class was trained by itself, as in
  D-FINE and RT-DETR, or `softmax` if only one of all classes can be true, as in the original DETR and most U-Nets.
- **A candidate is one object.** If it could be several things, only its best class counts, among those that the user wants.
- `overlap` is there if the network finds the same object several times. The better one stays, for each class by itself.
- `largest` is there if the network sometimes draws a box around all that it sees. DETR and its relatives do that where there is
  nothing, such as bare soil. Boxes with a longer side than this, in pixels of the input, don't count, and are no less sure objects
  either.
- `masks` names the output with the outlines, if the network gives more than boxes. An object is where its outline is above 0,
  or above 0.5 if the network gives shares from 0 to 1, which it does if `finish` is `none`. Only what is inside of its box
  counts.
- Some networks have a second input for the size of the image, with two whole numbers. They get the width and height of
  their first input, so that their boxes are in its pixels.
- **If an answer isn't made of numbers, the image fails,** with a message that says so. That happens if something went wrong in
  a training or an export, sometimes only for a few places. The image would look empty there, and the count would be too small
  without a word. Candidates that don't count anyway may have such a box.
- **Models that we export** have the layout `boxes` with corners from 0 to 1 and scores from 0 to 1, whatever they were before.

## Large images

With `looks_at: "tiles"`, the image is divided into tiles that overlap by a quarter, unless the user wants another share.

- **The pixel size counts.** A network that was trained with pixels of 10 cm gets pixels of 10 cm. If the image has finer ones,
  they are averaged. If it has coarser ones, the image is enlarged, and the node says that small objects will be missed. More
  than four times coarser ones are an error. If they differ by less than a tenth, or if nobody knows the pixel size of the
  image, it is used as it is, and in the second case the node says so.
- **A network can manage with larger pixels.** `pixel_size` is the size that it gets, and `coarsest` the largest one of an image
  with which it is still as good, because it has learned such images or was tested with them. The node warns only if the pixels of
  an image are larger than that, and it is an error only if they are more than four times as large as that.
- **Every object counts once.** Every place belongs to one tile, the one in which it is farthest from the edge, and a tile
  counts the objects that have their middle there. Boxes close to the line between two tiles can move over it, so there both
  tiles count, and boxes that share more than 0.4 of their joint area are one object (more than `overlap`, if that is less).
- **Objects larger than the overlap** are cut by the edge of every tile that sees them. Two pieces are one object if they agree
  about the part that both tiles see. If a tile sees all of it, its box counts, and otherwise one around all pieces.
- Tiles without data are left out, and so are objects that have no data in more than half of their box.

**Less sure objects.** *Detect objects* has a second output with what has a lower score than the user wants, down to half of it. *Fit
to counts by hand* needs them. They change nothing about the others: where two tiles have seen the same object, or two boxes are the
same one, the sure ones come first. A less sure box that shares more than half of its joint area with a better one of any class is
left out. Networks often draw an object twice, and of such boxes only 2 to 13 % were plants of their own.

## A class for each pixel

*Segment with a model* makes a label image from the answers of a network with the layout `pixels`.

1. **The answers are enlarged first, and compared then.** Most networks answer with larger pixels than they get. So the numbers
   of each class are mixed from the four around a place, depending on how close they are, as in the programs that train such
   networks. Only those count that show the image, and not those of what was filled around it. If a network gives only the
   number of a class for each pixel, the nearest one counts, because there is nothing between class 3 and class 7.
2. **The class with the largest number wins,** among all that the network knows. If it is one without a name, such as the
   background, the pixel is nothing. The user can choose some classes, and this doesn't change what the other pixels are.
3. If its score is lower than `score`, the pixel is nothing. With 0, the most likely class always counts. That is usual if
   only one of all classes can be true, because such networks are trained and tested in this way. A network with a single class
   needs a number, usually 0.5.
4. Pixels without data are nothing. If the network answers with something that isn't a number, the image fails. Infinite numbers
   are fine: many networks rule out a class with minus infinity.
5. Pixels of one class that touch each other, at least at a corner, become one object. Objects are numbered class by class, see
   [artifacts](artifacts.md).

Of large images, every pixel belongs to the one tile in which it is farthest from the edge. Close to the edge of a tile, a
network can't see what is around a pixel. If a network looks farther than half of the overlap, you can see the edges of the
tiles in the result, and more overlap helps.
