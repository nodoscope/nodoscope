# Counts and sizes from your images, checked

Nodoscope turns folders of drone or microscope images into counts, sizes and maps that someone else can check. You join
steps on a canvas, press **Run** and watch them work. It runs on your own computer, without an account and without a
graphics card.

![The editor of Nodoscope. Steps are joined by lines, and each shows a picture of what it made. At the right is one of the images with the outlines of the nuclei that were found, and a table](images/editor.webp)

!!! warning "Version 0.1 isn't released yet"

    Everything on these pages works already. [How to start it](guide/install.md), and [whom to
    tell](guide/help.md#ask-somebody) if something doesn't work.

<!-- demo -->

**[Install it](guide/install.md)** · **[See a first result](guide/first-result.md)** · **[Count in your own
images](guide/own-images.md)**

## What it can do for you

| You have | You get | Begin with |
|---|---|---|
| Images from a microscope, a scanner or a camera, with cells, spores, seeds or colonies | How many there are, how large and how bright each one is | *Count and measure objects* |
| Photos of a field with young plants | Plants per hectare | *Count young crop plants* |
| Photos or a map of a trial | How much of each plot is green | *Measure green cover* |
| All photos of a flight over an orchard | One map, and the number of trees in each block | *Count trees from drone photos* |
| Photos or a map of a forest | The crowns, also where they touch | *Count trees in a forest* |
| Photos with animals, people or vehicles | How many of each kind | *Count animals or other things* |
| A model that you have trained yourself | How often it is right, and its counts | *Check your own model* |

Each of these is a finished workflow with a guide. You can change every step, and join [the steps](guide/editor.md) in
your own way. Or [let an AI assistant do it](guide/assistant.md), and look at the results in the editor.

## Why people can trust the result

- **It says how good the count is.** Click on the objects in a few images yourself, and the report says how far off the
  computer is. Without that, it says "Not validated". If a trained model finds the objects, your counts also [make it
  better](guide/count-by-hand.md#let-your-counts-correct-the-model).
- **Sizes are real.** The size of a pixel travels with every image. If nobody knows it, you get pixels, and never a
  guess.
- **Others can repeat it.** Every report, chart, table and map holds the workflow that made it. Drop one on the canvas,
  and it opens. The report also has a text for the methods section of your paper.
- **We have measured it,** with images in which people had marked every object. [How good is it?](benchmarks.md)
- **Your images stay with you.** Nothing is sent anywhere, and your files are never changed. [Privacy](guide/privacy.md)

## What it is not for

- **Marking images and training models.** It uses models that are trained already. Marks from other programs can be
  read.
- **Videos, stacks of focus planes and moving things.** It looks at single images.
- **Making maps for printing.** Use QGIS for that. It opens [all results on a
  map](guide/plots.md#take-the-results-to-qgis) in the right place.
