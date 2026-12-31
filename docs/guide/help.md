# If something isn't right

## The page

| What you see | What to do |
|---|---|
| Nothing opens in the browser | The window in which you have started Nodoscope shows an address. Copy it into the browser |
| "Nodoscope doesn't answer" | Is that window still open? If not, start Nodoscope again. The page connects by itself, and your workflow is still there |
| "This page may not use Nodoscope any more" | Open the page with the address in the window of Nodoscope |
| "This page has stopped" | Load the page again. Your workflow is kept |
| "This browser draws without the graphics chip" | Pictures move slowly. In the settings of the browser, switch on *Use graphics acceleration when available* |

## The result

| What you see | Why, and what to do |
|---|---|
| The background is marked, and not the objects | They are darker than the background. In *Threshold*, set **Objects** to *Darker* |
| Something is found in an empty image | An automatic threshold always finds something. Set a **Limit** in *Threshold* |
| Several objects count as one, or one as several | Move **Narrower by** in *Split touching objects* |
| Sizes are in pixels | The file doesn't say how large a pixel is. Add *Set scale*, or *Scale from flight height* for drone photos |
| Sizes are wrong by a factor of 10 or 1000 | Look at the scale bar in the viewer. Correct the size of a pixel with *Set scale* |
| A model finds next to nothing | Are your images like those of its training? Look at its card. For photos from above, the pixel size has to be known and small enough |
| A model finds the same thing in one field and misses it in the next | That is normal. [Two or three counts by hand](count-by-hand.md#let-your-counts-correct-the-model) correct it |
| There are far too many plants per hectare | The photos overlap, so plants count several times. Add *Leave out overlapping photos*, or make a map |
| The plots are beside the plants | Plots and map come from different sources. Use [ground control points](drone-photos.md#in-the-right-place), or draw the plots on this map |
| Excel shows dates instead of numbers | It has read a CSV file in the wrong way. Choose *Excel* in *Export table* |
| Two numbers that should be equal differ | Look at the yellow signs, and at the end of the report. It lists all settings and what was left out |

## The time and the memory

- **Try a small piece first.** **Try on this image** runs one image, and *Crop to regions* a part of a map.
- **Fewer pixels are faster.** *Resize to pixel size* makes them larger. If plants are 30 pixels wide, 15 are often
  enough. Compare both results on one image.
- **"Close other programs before you process large images"** means that less than 2 GB of memory are free.
- **The disk is full:** results of earlier runs take up to 20 GB. `NODOSCOPE_HOME` [moves
  them](install.md#where-it-keeps-its-files) to another disk.

## Ask somebody

Press **Help** in the editor, and then **Save a problem report**. You get a text that says what went wrong, in which
workflow, and on what kind of computer. It has no images and no folders. Write into it what you wanted to do, and send
it to whoever helps you.

You can also open [an issue on GitHub](https://github.com/nodoscope/nodoscope/issues). Everybody can read what you write
there. So read the problem report before you attach it, because it has the names of your files.
