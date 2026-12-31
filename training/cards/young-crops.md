---
license: apache-2.0
library_name: onnx
pipeline_tag: object-detection
base_model: ustc-community/dfine-small-coco
base_model_relation: finetune
tags:
- nodoscope
- onnx
- d-fine
- agriculture
- plant-counting
- stand-count
- drone
- maize
- sugar-beet
- sunflower
---

# Young crop plants

Finds young plants of maize, sugar beet and sunflower in photos from above, and so counts the plants in a field. It is an ONNX
file that needs no graphics card: 0.2 s for a picture of 640 × 640 pixels on a laptop (Ryzen 9 5900HS), with 150 MB of memory.

**Count two or three photos of each field by hand before you trust a number.** In a field that the model hasn't seen, its count can
be nearly perfect, or a third too low.

## What it can do, and what it can't

- It works as long as single plants can be told apart, and for plants that are wider than about 10 cm. Of those with 6 to 8 cm it finds
  only half.
- It wants pixels of 2 mm, and has been tested with 2.5 to 5 mm. The photos have to be taken straight from above.
- It doesn't say which crop a plant is, and it takes some weeds for plants.
- It has seen fields in France and one in the United States, and no other crops than these three.

## How good it is

51 photos of eight fields, in which people have marked 7,455 plants. The network wasn't trained with any of them. Seven of the
fields are at places that it doesn't know. The eighth is another part of a field that it knows.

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

The mean F1 of the fields is 0.86, and the count of a photo is off by 10 % on average. With two photos of each field counted by
hand, *Fit to counts by hand* in Nodoscope brings that down to 4 %. [How we have measured
this](https://nodoscope.github.io/docs/benchmarks/), with programs that repeat it.

## Use it

**In [Nodoscope](https://github.com/nodoscope/nodoscope),** choose the template [*Count young crop
plants*](https://nodoscope.github.io/docs/templates/count-plants/). It finds the size of a pixel, cuts photos and maps into parts,
counts each plant once, and compares the result with your own counts.

**In Python,** for one square of 1.28 m of a photo:

```python
import numpy as np
import onnxruntime
from PIL import Image

mm_per_pixel = 2.5  # of your photo
photo = Image.open("photo.jpg").convert("RGB")
side = round(640 * 2 / mm_per_pixel)  # the network wants 640 pixels of 2 mm
part = photo.crop((0, 0, side, side)).resize((640, 640))
image = np.asarray(part, dtype="float32").transpose(2, 0, 1)[None] / 255

network = onnxruntime.InferenceSession("young-crops.onnx")
boxes, scores = network.run(None, {"images": image})
plants = boxes[0][scores[0, :, 0] >= 0.6] * side  # left, top, right and bottom, in pixels of the photo
print(len(plants), "plants")
```

`young-crops.json` says the same in the form that Nodoscope reads.

## How it was made

It began with [D-FINE S](https://github.com/Peterande/D-FINE) and its weights for the photos of COCO. Then it learned from
17,368 plants that people have marked in 165 photos of 22 fields, with pixels of 2.5 and 3 mm:

- [Plant detection and counting from high-resolution RGB images acquired from UAVs](https://zenodo.org/records/4890370), by
  Etienne David and others, CC BY 4.0
- [MatchPlant](https://doi.org/10.5281/zenodo.14856123), by Worasit Sangjan, Piyush Pandey, Norman Best and Jacob Washburn,
  CC BY 4.0

The programs for this are in [`training/`](https://github.com/nodoscope/nodoscope/tree/main/training) of the source code.

## Licence

Apache-2.0, also for commercial use. `NOTICE` names everybody whose work is in it. If you use it for a paper, cite
[D-FINE](https://doi.org/10.48550/arXiv.2410.13842), the [three crops](https://doi.org/10.1101/2021.04.27.441631) and
[MatchPlant](https://doi.org/10.1016/j.atech.2026.102421).
