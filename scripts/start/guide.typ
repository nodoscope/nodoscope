// "Read me first.pdf", for whoever gets Nodoscope as a zip file. scripts/kit.py makes it, and fills in what changes.
//
// Names in Nodoscope stand in "ui", and a test compares them with the real ones. Those of other programs stand in "other",
// and what somebody types in "type".

#let given = sys.inputs
#let models = given.models.split(" ")  // that come along in the zip file
#let brand = rgb("#0f766e")
#let soft = rgb("#52605c")
#let faint = rgb("#d5dcd8")
#let paper = rgb("#f3f6f4")

#set document(title: "Nodoscope: read me first", author: "Nodoscope")
#set text(font: ("Libertinus Serif", "DejaVu Sans"), size: 10.5pt, lang: "en")
#set par(leading: 0.6em, spacing: 0.85em)
#set page(
  paper: "a4",
  margin: (x: 18mm, top: 15mm, bottom: 16mm),
  footer: context {
    set text(font: "DejaVu Sans", size: 7pt, fill: soft)
    grid(columns: (1fr, auto), [Nodoscope #given.version], counter(page).display("1 / 1", both: true))
  },
)

#let sans(size, ..more, body) = text(font: "DejaVu Sans", size: size, ..more, body)
#let ui(body) = sans(0.86em, weight: "bold", fill: brand, body)
#let other(body) = sans(0.86em, weight: "bold", body)
#let type(body) = box(fill: paper, stroke: 0.5pt + faint, radius: 2pt, inset: (x: 3pt), outset: (y: 2.5pt), raw(body))

#show title: set text(font: "DejaVu Sans", size: 20pt, fill: brand)
#show heading: set text(font: "DejaVu Sans", size: 11pt)
#show heading: set block(above: 6mm, below: 3mm, sticky: true)
#show heading.where(level: 2): set text(size: 9pt)
#set enum(indent: 0mm, body-indent: 2mm, spacing: 0.75em, numbering: number => sans(8.5pt, weight: "bold", fill: brand, str(number)))
#set list(indent: 0mm, body-indent: 2mm, spacing: 0.65em)

#grid(
  columns: (13mm, 1fr), column-gutter: 4mm, align: horizon,
  image("/frontend/public/icon.svg", width: 13mm, alt: "The sign of Nodoscope"),
  [#title[Read me first] #v(-3.5mm) #sans(8pt, fill: soft)[Nodoscope #given.version, a version for testers]],
)
#v(1mm)

Nodoscope turns folders of drone or microscope images into counts and sizes that others can check. It works on your own
computer. Your images never leave it, and you need no account.

#figure(
  image("/documentation/images/editor.webp", width: 100%, alt: "The editor of Nodoscope: boxes that are joined by lines, each with a picture of what it made, and a large picture of cells with their outlines at the right"),
  caption: none,
)
#sans(7.5pt, fill: soft)[A finished workflow. Each box is one step and shows what it made. At the right is one of the images, with what was found in it.]

= What you need

- Windows 10 or 11, or a Mac with macOS #given.macos or newer. Nobody has to be an administrator, and no graphics card is needed.
- 3 GB of free disk space, and more if you have many or large images.
- The internet, but only for the first start. It downloads up to #given.download MB.

= Start it

#grid(
  columns: (1fr, 1fr), column-gutter: 8mm,
  [
    == On Windows

    + Right-click the zip file and choose #other[Properties]. If you see #other[Unblock] at the bottom, tick it. Press #other[OK]. Without this, Windows may refuse to start Nodoscope.
    + Right-click the zip file again and choose #other[Extract All…].
    + In the new folder, double-click #other[Start Nodoscope].
  ],
  [
    == On a Mac

    + Double-click the zip file. A new folder appears.
    + Open the program #other[Terminal]. Type #type("sh") and a space.
    + Drag the file #other[Start Nodoscope.command] from the new folder into the window of Terminal, and press Enter.
  ],
)

#v(1.5mm)
A window says what is happening. The first start takes some minutes, and later ones take seconds. Then Nodoscope opens in your
browser. *Leave the window open while you work.* Closing it stops Nodoscope.

= If it doesn't start

- *No page opens:* the window shows an address. Copy it into your browser.
- *The download stops:* start it again, and it goes on where it stopped.
- *Your institute blocks it:* show this to its IT department. Nodoscope needs no administrator rights, and everything lies in one folder of the user. The first start needs pypi.org, files.pythonhosted.org, github.com, release-assets.githubusercontent.com and releases.astral.sh. After that, it needs no network.

#pagebreak()

= Try it with sample images

Choose #ui[Count and measure nuclei] and press #ui[Run]. The boxes turn green one after the other. Click the picture in any of them to
see it large. The box #ui[Report] has everything together, and says how often the computer was wrong.

= Count in your own images

+ Press #ui[Templates] at the left, and choose #ui[Use your own images].
+ Choose what you want to do:

// The last part of a row is the model without which the editor doesn't offer the template.
#let rows = (
  ([Count and measure what stands out from its background: cells, spores, seeds, colonies], "Count and measure objects", [Photos or TIFF files. Export the files of a microscope, such as CZI or ND2, as TIFF first]),
  ([Measure how much of the ground plants cover], "Measure green cover", [Photos taken straight from above, or a map from a drone (GeoTIFF)]),
  ([Count young plants of maize, sugar beet or sunflower], "Count young crop plants", [Photos taken straight from above, from 18~m or lower, or a map], "young-crops"),
  ([Count trees in an orchard], "Count trees from drone photos", [A finished map, or all photos of one flight. For photos, it installs OpenDroneMap after a click (#given.stitching MB)]),
  ([Count trees in a forest, also where they touch], "Count trees in a forest", [The same as for an orchard], "deepforest-tree"),
  ([Count animals, people, vehicles and other everyday things (#given.kinds kinds)], "Count animals or other things", [Photos. It downloads a model after a click (#given.model MB)]),
  ([Find out how good a network is that you have trained], "Check your own model", [An ONNX file, and images in which the objects are marked]),
).filter(row => row.len() == 3 or row.at(3) in models)
#block(inset: (left: 5mm), {
  set text(size: 9.5pt)
  set par(leading: 0.5em)
  table(
    columns: (1.15fr, 1fr, 1.25fr), inset: (x: 2mm, y: 1.8mm), stroke: none, align: left,
    table.header(..("You want to", "Choose", "What it needs").map(name => sans(7.5pt, fill: soft, name))),
    table.hline(stroke: 0.7pt + soft),
    ..rows.enumerate().map(((number, (want, name, needs, ..))) => (
      if number > 0 { (table.hline(stroke: 0.4pt + faint),) } else { () }, want, ui(name), needs,
    )).flatten(),
  )
})

#set enum(start: 3)
+ Choose your images, or a folder of them. The first one appears at once, and a guide opens beside the boxes. It says step by step what to look at and what to change. #ui[Try on this image] shows at once what a setting does.
+ Press #ui[Run] for all images. Then #ui[Save results…] makes a folder with tables for Excel, pictures and a report.

= Is the count right?

*Don't trust a number that nobody has checked.* Press #ui[Set points] in the box #ui[Count by hand], click on every object in two or
three images, and run again. The report then says how far off the computer is. If a trained model finds the objects, the counts
of all other images get better, too. A yellow sign on a box means that something about its result looks wrong.

= If something doesn't work

Press #ui[Help]. #ui[Open the manual] leads to guides and to a page for every box. You can read it without the internet.
#ui[Save a problem report] makes a text that says what went wrong. It has no images and no folders. Write into it what you
wanted to do, and send it to us.

= How to remove it

Close the window. On Windows, press the Windows key and R, type #type("%LOCALAPPDATA%"), press Enter, and delete the folder #other[nodoscope]. On a
Mac, it is in #type("~/Library/Application Support"). This folder also has the results that you haven't saved. Then delete the zip file and the
folder that came out of it. If you let Nodoscope install OpenDroneMap, remove that in the settings of Windows, like any other program.

#block(width: 100%, fill: paper, stroke: (left: 2.5pt + brand), inset: (left: 4mm, rest: 3mm), above: 6mm, breakable: false)[
  *Tell us how it went.* Did you get a count from your own images that you would use? Where did you stop or wonder? What was
  missing? #given.contact
]
