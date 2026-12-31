# Models that find things

Some objects don't stand out from their background: a plant among weeds, a bird in a tree. For these you need a *model*,
a network that has seen many marked examples. *Detect objects* draws a box around each object, and *Segment with a
model* says of every pixel what it is.

## The ones we know

<!-- models -->

**They know only what they were trained with.** A model for trees of a forest finds little in an orchard. So [count some
images by hand](count-by-hand.md), and let these counts correct it.

Choose one on the node, under **Model**. Its card says what it finds, how large it is, and who may use it. If it isn't
on your computer yet, a button downloads it from its publisher, and checks that it is the right file.

![The card of a model: what it finds, its licence, how it was trained, how good it is, how long it takes, and how large it is](../images/models.webp)

## Add your own

You have trained a network, or somebody has given you one? Nodoscope runs it on your computer, without the program that
made it.

1. **Save it as an ONNX file.** That is a common format for trained networks. The program that has trained it can write
   one:

    | From | How |
    |---|---|
    | Ultralytics (YOLO) | `yolo export model=best.pt format=onnx` |
    | Hugging Face Transformers | `optimum-cli export onnx --model my-model onnx/` |
    | Keras and TensorFlow | `python -m tf2onnx.convert --keras model.keras --output model.onnx` |
    | PyTorch | `torch.onnx.export(...)`, see [its documentation](https://docs.pytorch.org/docs/stable/onnx.html) |

2. **Drop the file on the editor,** or choose **Add your own…** in the list of models. Nodoscope reads what the network
   wants, and asks for what the file doesn't say, such as the names of the classes.
3. **Choose an image that shows what it should find,** from a folder with some more of them. You see at once what it
   finds there. An ONNX file doesn't say how a network wants its images, so Nodoscope tries all usual ways. With eight
   images, it chose the right one in 99.5 % of our tries, and with a single one in 78 %.
4. **Are boxes wrong, missing or double?** Then the network wants its images in another way, such as blue before red.
   **Find out by trying** shows it several images in all usual ways, and keeps the best one. **Compare all ways** lets
   you choose with your own eyes.
5. **Say how large a pixel was in the training,** if you know it. Then every image gets pixels of this size. That
   matters most for photos from above: a network that has learned plants with 20 pixels doesn't find those with 5.
6. Press **Add and use it**.

![Somebody adds a model. At the left are its name and what it finds. At the right is a photo of cows with a box around each of them, also around the small ones far away. Below it, Nodoscope says in which way the model wants its images](../images/wizard.webp)

<small>Photo: [Two Aberdeen Angus Cows](https://www.flickr.com/photos/simmysphotos/7442803416/) by Simmy's Photography, [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/).</small>

Files of PyTorch itself (`.pt`, `.pth`) are never opened, because such a file can run any program on your computer.

## Is it any good?

The template *Check your own model* takes images in which somebody has marked the objects. It says how many the model
finds, misses and invents, for each class. Use images that weren't part of the training, best from another field or
another day.

## The lowest score

A model gives everything that it finds a score from 0 to 1. What has less than the lowest score doesn't count. A higher
one finds less and is wrong less often. The value on the card counts best on average. For your images, [two or three
counts by hand](count-by-hand.md#let-your-counts-correct-the-model) find a better one.

**Less sure** at *Detect objects* has what was just below it. Connect it to *Draw objects*, and you see what a lower
score would bring.

## Who may use a model

The card names the licence of a model, and whether commercial use is allowed. **Unclear** means that the publisher
doesn't say it, or that the images of the training had a stricter licence than the model. Then ask the publisher first.

A workflow holds the card of its model, but not the file. If you give the workflow to somebody, their editor downloads
the model. If you have made the model yourself, give them the file as well, and the editor asks for it. Nobody has to
describe it again.
