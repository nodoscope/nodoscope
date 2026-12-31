---
license: mit
library_name: onnx
pipeline_tag: object-detection
base_model: weecology/deepforest-tree
base_model_relation: quantized
tags:
- nodoscope
- onnx
- deepforest
- trees
- tree-crowns
- forestry
- ecology
- drone
- remote-sensing
---

# DeepForest trees, as an ONNX file

**This is the tree model of [DeepForest](https://github.com/weecology/DeepForest), by Ben Weinstein and others.** Nodoscope has only
turned [their weights](https://huggingface.co/weecology/deepforest-tree) into an ONNX file, so that they run without PyTorch.
Nothing was trained or made smaller. The makers of DeepForest have nothing to do with this file, so please send questions about it
to [Nodoscope](https://github.com/nodoscope/nodoscope/issues).

It finds single trees from above, in photos from drones and airplanes. It needs no graphics card: 0.9 s for a picture of 400 × 400
pixels on a laptop (Ryzen 9 5900HS), with 290 MB of memory.

## The same trees as the original

We have shown 13 photos to DeepForest 2.1.0 and to this file. Both found the same 384 objects. The boxes differ by less than 0.0001
pixels, and the scores by less than 0.00001.

## What it can do, and what it can't

- It works best where crowns are 2 to 6 m wide. It misses more than half of the smaller ones, and where they are larger it finds about
  a quarter too many.
- It wants pixels of 10 cm. Make photos with smaller pixels coarser first.
- It was trained with forests and woodland in North America. In orchards and in other forests it can be far less good, so count some
  places by hand.

On the 194 photos of the [NEON tree benchmark](https://github.com/weecology/NeonTreeEvaluation), with 6,633 trees:

| Lowest score | Precision | Recall |
|---|---|---|
| 0.1, as in DeepForest | 0.62 | 0.77 |
| 0.2, as in Nodoscope. It counts better: the total is 9 % too low | 0.71 | 0.73 |

[How we have measured this](https://nodoscope.github.io/docs/benchmarks/), with programs that repeat it.

## Use it

**In [Nodoscope](https://github.com/nodoscope/nodoscope),** choose the template [*Count trees in a
forest*](https://nodoscope.github.io/docs/templates/count-crowns/). It finds the size of a pixel, cuts photos and maps into parts,
counts each tree once, and compares the result with your own counts.

**In Python,** for one square of 40 m of a photo:

```python
import cv2
import numpy as np
import onnxruntime
from PIL import Image

cm_per_pixel = 10  # of your photo
photo = Image.open("photo.tif").convert("RGB")
side = round(400 * 10 / cm_per_pixel)  # the network wants 400 pixels of 10 cm
part = photo.crop((0, 0, side, side)).resize((400, 400))
image = np.asarray(part, dtype="float32").transpose(2, 0, 1)[None] / 255

network = onnxruntime.InferenceSession("deepforest-tree.onnx")
boxes, scores = network.run(None, {"images": image})
boxes, scores = boxes[0] * side, scores[0, :, 0]  # left, top, right and bottom, in pixels of the photo
corners = np.hstack([boxes[:, :2], boxes[:, 2:] - boxes[:, :2]])
best = cv2.dnn.NMSBoxes(corners.tolist(), scores.tolist(), score_threshold=0.2, nms_threshold=0.05)
trees = boxes[best]  # of boxes that overlap, only the one with the highest score
print(len(trees), "trees")
```

`deepforest-tree.json` says the same in the form that Nodoscope reads.

## Licence

MIT, Copyright (c) 2019, Ben Weinstein, also for commercial use. The text is in `LICENSE`. If you use it for a paper, cite its
authors: [Weinstein et al. 2020](https://doi.org/10.1111/2041-210X.13472) and [Weinstein et al.
2019](https://doi.org/10.3390/rs11111309).
