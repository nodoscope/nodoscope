![A herd of elephants. Most have a blue box around them, and some a yellow or an orange one](../../packages/nodoscope/src/nodoscope/templates/check-model.webp)

<small>Blue: found. Yellow: missed. Orange: wrong. Photo: [The herd approaches](https://www.flickr.com/photos/dalangalma/8197453784/) by ben.hollis, [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/).</small>

## What you need

- **A trained network as an ONNX file.** [How to make one, and how to add it](../guide/models.md#add-your-own)
- **Images in which somebody has marked the objects,** in a file of the kind COCO, YOLO, Pascal VOC or LabelMe. Programs
  such as CVAT, Label Studio and Roboflow write them.
- **Images that the network has never seen.** With those of the training, everything looks good.

## How to read the result

- **Precision:** the share of what it found that is real. If it is low, raise **Lowest score**.
- **Recall:** the share of the real objects that it found. If it is low, lower **Lowest score**, or train with more
  examples of what is missing.
- **F1:** high only if both are.
- In the pictures, what was found rightly, what was missed and what isn't real have different colours. A look at ten of
  them says more than any number.

If nearly nothing is right, the network probably gets its images in the wrong way. Open **Change its description…** in
the list of models, and press **Compare all ways**.

## What you get

- These numbers for all images together, for each image and for each class.
- The pictures, the objects as a table, and a report that you can put beside the model.
