// Written by `uv run python -m nodoscope.contracts.export` from the Python models. Don't edit.

export type AddModel = {
  card: ModelCard
  /** The user's file, which is copied. Missing: get it from where the card says */
  path?: string | null
}

export type Area = {
  /** If it is divided, it stands before the names of the plots */
  name?: string
  corners: [number, number][]
  plots?: Plots | null
}

export type Artifact = {
  /** "<task key>/<output>/<number>", or "file:<sha256>/<name>" for a file of the user. If others belong to it, such as the table of a shapefile, "+" and a second hash follow the first one. "model:<fingerprint of its card>" for a model */
  id: string
  type: WireType
  /** Where the file is on this computer. Never part of anything that is shared */
  path: string
  /** Name for people, usually the original file name without folder */
  name: string
  raster: Raster | null
  rows: Rows | null
  model: ModelCard | null
}

/** What programs with an AI assistant want to be told, so that they start `nodoscope mcp`. With whole paths of this computer. */
export type AssistantSetup = {
  /** The command itself, as somebody types it */
  line: string
  /** A command that adds it to Claude Code */
  claude_code: string
  /** A command that adds it to Codex */
  codex: string
  /** JSON for the file in which many programs list their servers, such as Claude Desktop */
  file: string
  /** A link with which LM Studio asks the user whether to add it */
  lm_studio: string
}

/** What one of several wires brings to the same input. */
export type Bundle = {
  /** Where the wire begins */
  node: string
  output: string
  /** Of this node, as the user sees it */
  title: string
  /** Of this output, as the user sees it. Empty if the node has only one */
  label: string
  items: Item[]
}

export type Cancel = {
  type: 'cancel'
  task: string
}

/** All nodes of one pack, as written to its nodes.json. */
export type Catalog = {
  protocol: 1
  pack: string
  version: string
  sdk: string
  /** Installed packages that the code imports. The server looks up their versions */
  uses: string[]
  nodes: NodeInfo[]
}

/** The brightness of one band, so that a dim image can be shown bright. Measurements don't change. */
export type Channel = {
  name: string
  least: number
  most: number
  /** Shown as black, unless the user changes it */
  low: number
  /** Shown as white */
  high: number
  /** How many pixels have which brightness, from least to most */
  counts: number[]
}

export type CheckRequest = {
  workflow: Workflow
  /** Where relative paths in the workflow start */
  folder?: string | null
  /** Limit it to these items. The results are partial */
  only?: string[] | null
  /** Go on although items are missing. True, or the names of the items that the user gave up */
  continue_without?: boolean | string[]
  /** Any name for a page. Its newer check ends its older one */
  client?: string
  /** Counts the checks of a client, because one can overtake another on the way. 0 stands for the next */
  number?: number
  /** The check, or also the run, whose results the page shows now. The most important one comes first */
  after?: string[]
}

export type CheckResult = {
  /** Id of the results that exist already */
  results: string
  problems: Problem[]
  nodes: NodeChanged[]
  /** Sample data that the workflow needs and that isn't on this computer */
  samples: string[]
  /** Models that the workflow needs and that aren't on this computer */
  models: string[]
  /** Other computers that hold chosen files, and that nobody has named yet. They haven't been asked */
  computers: string[]
  /** Programs that nodes need which have something to do. They may be running, or not */
  programs: ProgramName[]
}

export type Choice = {
  value: string
  label: string
}

export type Column = {
  /** A measured column ends in its unit, for example area_um2 or area_px */
  name: string
  /** "number", "whole", "text", "switch" or "shape" */
  kind: string
  unit: string | null
  label: string
}

export type Device = 'cpu' | 'gpu'

export type Done = {
  type: 'done'
  task: string
  /** An output that doesn't expand has one item, and its key is empty */
  outputs: Record<string, Item[]>
  seconds: number
}

/** Numbered, so that a client that lost the connection can ask for what it missed. */
export type Event = {
  run: string
  n: number
  /** Time in UTC, ISO 8601 */
  at: string
  event: RunStarted | NodeChanged | TaskProgress | TaskPreview | TaskSays | TaskFailed | RunFinished
}

export type Failed = {
  type: 'failed'
  task: string
  /** error: raised by the node. memory: not enough. result: not what the node says it returns */
  kind: 'error' | 'cancelled' | 'memory' | 'result'
  /** One or two sentences for the user */
  message: string
  hint: string
  traceback: string
}

export type FileEntry = {
  name: string
  path: string
  bytes: number
  /** Seconds since 1970 */
  changed: number
}

/** A file that went in or came out. */
export type FileRecord = {
  node: string
  key: string
  /** Without its folder. A result may be in a subfolder: Pictures/photo_01.png */
  name: string
  sha256: string
  bytes: number
}

export type FolderView = {
  path: string
  name: string
  /** From the drive to the folder above this one */
  parents: Place[]
  folders: Place[]
  files: FileEntry[]
  /** So many files could be used as well, but the list would be too long */
  more: number
  /** How many files can't be used here, by the end of their names: ".czi". The most frequent is first */
  others: Record<string, number>
  /** If it belongs to sample data: its name in a workflow, "sample:nuclei/images" */
  sample: string | null
}

export type FoundObject = {
  name: string
  score: number
  /** Left, top, right, bottom, as shares of the picture */
  box: [number, number, number, number]
  /** Rings of x, y, x, y ... as shares of the picture */
  outline: number[][]
}

export type Group = {
  title: string
  ui?: Look
}

/** A workflow that a program has ready for the next page, such as one that an assistant has set up. */
export type Handover = {
  opened: OpenedWorkflow
  /** It isn't what the file holds, or there is no file */
  unsaved: boolean
}

/** The first message of a connection. */
export type Hello = {
  type: 'hello'
  version: string
  /** Part of the address of every picture. Changes when they are drawn differently */
  pictures: string
  runs: RunInfo[]
  /** The run that is working now, or the last one */
  current: RunView | null
}

export type Input = {
  name: string
  label: string
  type: WireType
  /** The node runs once and gets every item, instead of once per item */
  all: boolean
  /** Any number of wires can end here, and the node gets what each of them brings, in the order of the workflow file. Only together with `all` */
  several: boolean
  optional: boolean
  picker: Picker | null
  /** The user can choose a model for one of these tasks on the node itself. Only for Model */
  models: ModelTask[]
  help: string
}

/** Opens one page, once. So the key itself never appears in a list of programs or a browser history. */
export type Invitation = {
  key: string
  /** Of the server that is running */
  version: string
}

/** One entry of the collection on a wire. */
export type Item = {
  /** Name of the item, for example "photo_01" or "photo_01/tile_003" */
  key: string
  artifact: Artifact
}

/** All items of a node, as two lists of the same length. */
export type ItemList = {
  keys: string[]
  states: NodeState[]
  /** Items with a warning, and the nodes that say one */
  warnings: Record<string, string[]>
}

/** What one node made of one item. */
export type ItemResult = {
  key: string
  state: NodeState
  /** Why it failed */
  message: string
  hint: string
  log: string
  /** If it was skipped: the node where the trouble began */
  because: string | null
  said: Said[]
  /** An output is empty if the node made something, but nothing of it is about this item */
  outputs: Record<string, ResultItem[]>
  /** Only in a check, and only if there is no result now */
  older: OlderResult | null
}

/** What every node made of the item that somebody is looking at. */
export type ItemView = {
  /** The item. If the request didn't name one, the first. Empty as long as there is none */
  key: string
  /** Nodes that have nothing to do with this item are missing */
  nodes: Record<string, ItemResult>
}

export type JsonValue = unknown

/** Objects of one kind, such as weeds. */
export type LabelClass = {
  name: string
  /** How many there are */
  objects: number
}

export type LengthUnit = 'nm' | 'um' | 'mm' | 'cm' | 'm'

export type Library = {
  /** In the order in which people need them */
  categories: string[]
  nodes: NodeInfo[]
  /** What can be connected to an input, by its type */
  accepts: Record<WireType, WireType[]>
  /** Pages of the manual, and where they are below /manual/. Their names: index, node/<id>, template/<name of the workflow>, and guides such as guide/models. Empty if nobody has built it */
  manual: Record<string, string>
}

/** Where and how a node, note or group is drawn. It never changes a result. */
export type Look = {
  x?: number
  y?: number
  width?: number | null
  height?: number | null
  collapsed?: boolean
  colour?: string | null
}

export type LookAtModel = {
  /** Of a file with a network */
  path: string
  /** That the workflow brings along. One of them may be about this file */
  cards?: ModelCard[]
}

export type ModelCard = {
  /** Number of this format */
  nodoscope_model?: 1
  /** Workflows refer to it. A model with another file gets another id */
  id: string
  name: string
  /** What it finds, and in which images */
  about?: string
  task: ModelTask
  file: ModelFile
  /** In the order of the network. An empty name stands for something that isn't a result, such as the background */
  classes: string[]
  input: ModelInput
  output: ModelOutput
  /** How the images were made with which it was trained. image: whole ones, as small as the input. tiles: parts of larger ones */
  looks_at?: 'image' | 'tiles'
  /** tiles: how large their pixels were on the ground or in the sample, in metres. Every image gets pixels of this size */
  pixel_size?: number | null
  /** tiles: the largest pixels, in metres, with which it is as good as with pixel_size. An image with larger ones is used too, but the node says that small objects will be missing */
  coarsest?: number | null
  /** In which people want to read the pixel size */
  unit?: LengthUnit
  /** Objects or pixels with a lower score don't count, unless the user says so. 0: the most likely class of a pixel always counts */
  score?: number
  /** If two boxes of a class share more than this of their joint area, only the better one counts. Missing: the network takes care of that */
  overlap?: number | null
  /** A box with a longer side than this, in pixels of the input, doesn't count, because no object from which it has learned was so large. Missing: all of them count */
  largest?: number | null
  /** Of the file. An SPDX name where there is one */
  licence?: string
  /** May it be used for commercial work? */
  commercial?: 'yes' | 'unclear' | 'no'
  licence_note?: string
  trained_on?: string
  /** Always with the name of the data, and who measured it */
  accuracy?: string
  page?: string
  /** DOIs */
  cite?: string[]
  /** What it needs while it works, measured without a graphics card */
  memory_mb?: number | null
  /** For one tile, on a laptop with 8 cores */
  seconds?: number | null
}

/** A card, as far as the file tells. The user checks it with an image before the model is added. */
export type ModelDraft = {
  /** Of the file to add. If the network was in two files, this is a copy with everything */
  path: string
  card: ModelCard
  /** Somebody has described this file already, so nothing had to be guessed */
  known: boolean
  /** Parts of the card about which the file says nothing */
  open: ('classes' | 'input' | 'looks_at')[]
  /** There can be more classes. The network only gives the number of each */
  more: boolean
  /** The program that wrote the file, if it says so and always writes it in one way */
  maker: string
  inputs: NetworkPort[]
  outputs: NetworkPort[]
}

export type ModelFile = {
  name?: string
  sha256: string
  /** No ONNX file can be larger */
  bytes: number
  /** Where it can be downloaded. Missing if the user brought it */
  url?: string | null
}

/** The user has removed one of their own models. */
export type ModelGone = {
  type: 'model_gone'
  id: string
}

export type ModelInfo = {
  card: ModelCard
  /** The user has added it */
  own: boolean
  state: 'here' | 'missing' | 'loading' | 'failed'
  /** Bytes that are there */
  done: number
  message: string
  /** Is there enough free memory for it now? Missing if nobody has measured it */
  fits: boolean | null
}

/** What the network gets: images as decimals, N x channels x height x width. */
export type ModelInput = {
  /** Of this input in the file. Empty: the first one */
  name?: string
  /** In pixels */
  width: number
  height: number
  /** In this order. "grey" is the brightness, or the channel that the user has chosen */
  channels?: string[]
  /** What the largest value of an 8-bit image becomes, for example 1 or 255 */
  white?: number
  /** Then this is taken away from each channel */
  mean?: number[]
  /** And each channel is divided by this */
  sd?: number[]
  /** If the whole image is shown and has another shape: stretch it, or keep its shape and pad the rest */
  fit?: 'stretch' | 'pad'
  /** Brightness of what is filled, from 0 to 1. Missing: the mean colour of the image */
  fill?: number | null
  /** How an image is made smaller. smooth: a new pixel is a mean of all that it covers. linear: only of the four in its middle */
  resample?: 'smooth' | 'linear'
}

export type ModelNews = {
  type: 'model'
  model: ModelInfo
}

/** Where the answers are. The names are those of the outputs in the file. */
export type ModelOutput = {
  /** boxes: candidates in two outputs, K x 4 and K x classes. table: candidates in one output, with the box and the scores next to each other. list: finished objects. pixels: classes x height x width, or the number of the class for each pixel */
  layout: 'boxes' | 'table' | 'list' | 'pixels'
  /** Output with the boxes. A table, and a list in one piece, have only this one */
  boxes?: string
  /** Output with the scores */
  scores?: string
  /** list: output with the numbers of the classes */
  labels?: string
  /** Output with the outlines. If the lines of a table or list have more numbers than they need, these say how to mix each outline from the basic shapes in here. Otherwise it holds one picture for each candidate */
  masks?: string
  /** ltrb: left, top, right, bottom. centre: x and y of the middle, width, height */
  corners?: 'ltrb' | 'centre'
  /** share: the width and height of the input are 1. px: pixels of the input */
  unit?: 'share' | 'px'
  /** What is left to do, so that scores go from 0 to 1. sigmoid: each class for itself. softmax: all classes together, because only one can be true. One of them is usually the background */
  finish?: 'none' | 'sigmoid' | 'softmax'
  /** table: a fifth number says how certain it is that there is anything. Scores are multiplied by it */
  certainty?: boolean
}

export type ModelTask = 'detect' | 'segment'

export type ModelTrial = {
  /** With everything that this has found out */
  card: ModelCard
  /** What the network has seen, as the address of an image */
  picture: string
  /** Width by height of what the picture shows. The network may see it in another shape */
  ratio: number
  /** Of the whole image, in pixels */
  width: number
  height: number
  /** Missing: the picture shows the whole image */
  part: SeenPart | null
  seconds: number
  /** At most 500, the best first, also those below the score of the card */
  objects: FoundObject[]
  /** Instead of objects, if the network says of every pixel what it is */
  pixels: SeenPixels | null
  /** Red, green and blue, for the first class with a name, for the second one and so on. Label images have the same ones */
  colours: [number, number, number][]
  said: Said[]
  tried: WaySearch | null
}

/** An input or output of a network, as its file describes it. */
export type NetworkPort = {
  name: string
  /** Of its numbers, such as float32 */
  kind: string
  /** Missing: any size */
  shape: (number | null)[]
}

export type NodeChanged = {
  type: 'node'
  node: string
  state: NodeState
  /** Finished items, including those from the cache */
  done: number
  /** null while it isn't known yet */
  total: number | null
  cached: number
  failed: number
  skipped: number
  /** Finished items about which the node says a warning */
  warned: number
  /** How much is done, from 0 to 1. Items that are in work count in part */
  share: number
  /** Seconds that it will probably still need. null: nobody can say */
  left: number | null
  /** Why, when the state needs an explanation */
  text: string
  /** If it is incomplete: the items without which it goes on only if the user agrees */
  missing: string[]
}

export type NodeInfo = {
  id: string
  /** Higher whenever results change. Part of the cache key */
  version: string
  name: string
  category: string
  help: string
  inputs: Input[]
  params: Param[]
  outputs: Output[]
  /** "gpu" means: uses a graphics card if there is one */
  device: Device
  /** So many of its tasks may run at the same time, and they share all processors. Nodes with a limit wait for each other. 0: as many as there are workers */
  at_once: number
  /** Its files belong in the results folder */
  saves: boolean
  /** As long as somebody still has to draw or count for it, the nodes after it get its first input of the same type, as if it were bypassed */
  passes: boolean
  /** Inputs that decide how it does its work, such as counts by hand. A check behind it needs other ones. Otherwise it looks too good, and the editor and the report say so */
  learns: string[]
  /** DOIs of the methods behind this node. With "[method=otsu]" in front, only for this setting */
  cite: string[]
  /** Sentences for the methods section of a paper, with settings in braces, for example "[method=median] Images were smoothed with a median filter ({size})." See documentation/spec/nodes.md */
  method: string[]
  /** The node gets the story of its inputs: how they were made, and from what */
  story: boolean
  /** The node talks to this program, which has to run. The user starts it with a click */
  program: ProgramName | null
  /** Only then, for example "[photos!=1]". Conditions as in front of a sentence. Empty means always */
  program_when: string
  /** Where the code is: "module:function" */
  function: string
  /** Hash of the node's own source files. Part of the cache key */
  code: string
}

export type NodeRecord = {
  type: string
  version: string
  name: string
  /** All settings, including the defaults */
  params: Record<string, JsonValue>
  device: Device
  state: NodeState
  items: number
  cached: number
  /** Working time of all items, also when they came from the cache */
  seconds: number
  /** Item and message */
  failed: Record<string, string>
  skipped: string[]
  /** Item and messages */
  warnings: Record<string, string[]>
  /** Only for a check: a node before it that has learned from the same counts or marks. So the check looks better than the result is */
  used_by: string | null
}

export type NodeState = 'waiting' | 'running' | 'done' | 'cached' | 'failed' | 'skipped' | 'incomplete' | 'muted' | 'open' | 'blocked' | 'stale'

/** One node on the canvas. */
export type NodeUse = {
  type: string
  /** Version of the node when the workflow was saved */
  version: string
  /** Settings that the user changed. The rest have their default */
  params?: Record<string, JsonValue>
  /** mute: doesn't run. bypass: passes its input on unchanged */
  mode?: 'run' | 'mute' | 'bypass'
  /** A name given by the user */
  title?: string | null
  ui?: Look
}

export type Note = {
  text: string
  ui?: Look
}

/** What a node had made of an item before the last changes. */
export type OlderResult = {
  outputs: Record<string, ResultItem[]>
}

export type OpenedWorkflow = {
  workflow: Workflow
  /** The file it is in. Missing for templates and for files dropped on the page */
  path: string | null
  /** Where its relative paths start */
  folder: string | null
}

export type Output = {
  name: string
  label: string
  type: WireType
  /** One item in, several items out */
  expands: boolean
  help: string
}

export type PackRecord = {
  version: string
  sdk: string
  libraries: Record<string, string>
}

export type Param = {
  name: string
  label: string
  kind: 'number' | 'whole' | 'text' | 'switch' | 'choice' | 'column' | 'columns' | 'classes' | 'areas' | 'points'
  /** null means: not set. If it isn't optional, the user has to set it */
  default: JsonValue
  help: string
  /** null is a valid value */
  optional: boolean
  min: number | null
  max: number | null
  step: number | null
  /** Shown after the field, for example "px" */
  unit: string | null
  slider: boolean
  choices: Choice[]
  /** Height of a text field */
  lines: number
  /** For column and columns: the input that has these columns. For classes, and for numbers with usual: the model. For areas and points: the image that the user draws them on */
  of: string | null
  /** As long as this number isn't set, this entry of the card of the model counts, such as score */
  usual: string | null
  /** For column and columns: only those that hold numbers */
  numbers: boolean
  /** Shown under "More settings" */
  advanced: boolean
}

/** The user can choose files on the node itself instead of connecting a wire. */
export type Picker = {
  /** File name endings in lower case, for example [".tif", ".png"] */
  endings: string[]
  /** A folder or several files, one item each */
  many: boolean
}

export type PixelSize = {
  /** Width of a pixel in metres */
  x: number
  /** Height of a pixel in metres */
  y: number
  /** The unit in which people want to read lengths */
  unit: LengthUnit
}

/** A folder that is offered as a starting point. */
export type Place = {
  name: string
  path: string
  kind: 'home' | 'folder' | 'drive' | 'sample' | 'recent'
}

/** Divides an area with four corners into rows and columns. The first row lies between its first two corners. */
export type Plots = {
  rows?: number
  columns?: number
  /** Width of the gaps, in metres on a map and otherwise in px */
  between_rows?: number
  /** The same between the plots of a row */
  between_columns?: number
  /** Of the first plot. The second one is A2, 2 or 102, and the second row begins with B1 or 201 */
  names?: 'A1' | '1' | '101'
  /** In every second row, the plots are counted in the other direction */
  back?: boolean
}

export type Preview = {
  type: 'preview'
  task: string
  path: string
}

/** Something that is wrong with a workflow before it runs. */
export type Problem = {
  level: 'error' | 'warning'
  /** For programs, for example "missing_input" */
  code: string
  message: string
  hint: string
  node: string | null
  port: string | null
}

/** A separate program that some nodes need, and whether it is ready, which is what `here` means. */
export type ProgramInfo = {
  id: ProgramName
  title: string
  page: string
  licence: string
  /** Size of the download, which is needed only once */
  bytes: number
  state: 'here' | 'missing' | 'loading' | 'failed'
  /** It is installed, and a node starts it. Otherwise it is a service, which has to run */
  installs: boolean
  /** What happens now, as long as it is loading. `docker`: Docker itself starts */
  step: 'docker' | 'download' | 'unpack' | 'start' | 'install' | null
  /** Bytes that are there */
  done: number
  /** Why it can't be started, or why that has failed */
  message: string
  /** A page with something that the user has to install first */
  get: string
  /** Nodoscope can try to start it */
  startable: boolean
}

export type ProgramName = 'opendronemap'

export type ProgramNews = {
  type: 'program'
  program: ProgramInfo
}

/** Where the program is that a node talks to: at an address, or in a folder of this computer. */
export type ProgramPlace = {
  /** Of its service, for example http://127.0.0.1:3000 */
  address: string
  /** Where it is installed. Then the node starts it itself, whenever it needs it */
  folder: string
  /** A folder for what isn't finished, so that the next run can go on there */
  work: string
  /** What to say if nobody answers at the address */
  missing: string
  /** What the user can do then */
  hint: string
}

export type Progress = {
  type: 'progress'
  task: string
  done: number
  total: number
  text: string
}

/** An image in several sizes, cut into tiles. In level n, one pixel covers 2^n pixels of the image. */
export type Pyramid = {
  width: number
  height: number
  /** Width and height of a tile */
  tile: number
  levels: number
  /** Red, green and blue. Otherwise one channel is shown at a time */
  colour: boolean
  /** Are there parts without data, such as around a map? They are transparent */
  gaps: boolean
  /** Longitude and latitude of 17 x 17 places on a map, row by row from corner to corner. All other places are in between. Missing if nobody knows where the image is */
  places: number[] | null
  channels: Channel[]
  /** Of labels, if there are at least two. They decide the colours. Otherwise each object has its own */
  classes: ShownClass[]
}

/** Code that travels with the workflow. It never runs before the user trusts this exact hash. */
export type PythonNode = {
  source: string
  sha256: string
}

/** Image and Labels. */
export type Raster = {
  width: number
  height: number
  /** Channels. A mask isn't one */
  bands: number
  /** numpy name, for example "uint16" */
  dtype: string
  /** Of the channels, for example red or DAPI */
  band_names: string[]
  /** Missing means unknown. It is never guessed */
  pixel_size: PixelSize | null
  /** Map projection as WKT or EPSG code */
  crs: string | null
  /** From pixel to map coordinates, in the order of GDAL and rasterio's Affine: a, b, c, d, e, f */
  transform: [number, number, number, number, number, number] | null
  /** The band of the file that says which pixels hold data. It isn't counted in `bands` */
  mask_band: number | null
  /** A value in the file that stands for no data */
  nodata: number | null
  /** How many pixels hold data. Missing means all of them, as far as anybody knows */
  valid_pixels: number | null
  /** Labels: how many objects there are, if the node knows it */
  objects: number | null
  /** Labels: if objects are of different classes. Those of the first one have the lowest numbers, then come those of the second one, and so on */
  classes: LabelClass[]
}

export type Ready = {
  type: 'ready'
  protocol: number
  sdk: string
  python: string
  pid: number
}

/** One entry of a list of references. */
export type Reference = {
  text: string
  link: string
}

/** The body of every answer that isn't a success. */
export type Refusal = {
  message: string
  hint: string
  /** For programs, for example "gone". They are listed in documentation/spec/http.md */
  code: string
}

export type Requires = {
  /** Pack and the version it was made with */
  packs?: Record<string, string>
  /** Every model that it uses, as it was then. So whoever gets the workflow needs only the file */
  models?: Record<string, ModelCard>
}

/** An item without its place on this computer. */
export type ResultItem = {
  key: string
  /** Of the artifact. The same id always means the same content */
  id: string
  type: WireType
  name: string
  raster: Raster | null
  rows: Rows | null
  /** If it isn't about one of several items: how many of them it was made from. A map of 86 photos has 86, and so has everything that is made from the map. Missing for a table with rows for each item */
  together: number | null
}

/** Objects, Regions and Table. */
export type Rows = {
  count: number
  columns: Column[]
  /** Objects and Regions: the image that x and y refer to */
  raster: Raster | null
}

export type RowsPage = {
  total: number
  /** Place of the first of these rows, in the order that was asked for */
  offset: number
  columns: Column[]
  rows: JsonValue[][]
  /** Place of each row in the table. It connects a row with its outline */
  numbers: number[]
}

export type RunFinished = {
  type: 'run_finished'
  state: RunState
  seconds: number
}

export type RunInfo = {
  id: string
  name: string
  state: RunState | 'queued'
  /** Time in UTC, ISO 8601 */
  created: string
  /** Missing until it has finished */
  seconds: number | null
  only: string[] | null
  /** The folder with its results */
  saved: string | null
  /** Why it ended, if that wasn't the fault of a node */
  message: string
  /** Nobody asked for it, so nobody needs to hear that it was done */
  quiet: boolean
}

export type RunNews = {
  type: 'event'
  event: Event
}

export type RunRecord = {
  nodoscope: 1
  id: string
  name: string
  state: RunState
  started: string
  finished: string
  seconds: number
  system: SystemRecord
  packs: Record<string, PackRecord>
  /** Without folders, user names and keys. It holds the cards of the models */
  workflow: Workflow
  inputs: FileRecord[]
  nodes: Record<string, NodeRecord>
  outputs: FileRecord[]
  /** The run was limited to these items, so its results are partial */
  only: string[] | null
  /** Items that a node left out because the user chose to continue without them */
  continued_without: Record<string, string[]>
  /** Text for the methods section of a paper. Numbers in brackets stand for `references` */
  method: string
  references: Reference[]
}

export type RunRequest = {
  workflow: Workflow
  /** Where relative paths in the workflow start */
  folder?: string | null
  /** Limit it to these items. The results are partial */
  only?: string[] | null
  /** Go on although items are missing. True, or the names of the items that the user gave up */
  continue_without?: boolean | string[]
  /** The item that the user is looking at. It is ready before the others */
  first?: string | null
  /** Nobody asked for it: the page wants to show files that were chosen just now. No history keeps it */
  quiet?: boolean
}

export type RunStarted = {
  type: 'run_started'
  /** Nodes that take part, in the order they run */
  nodes: string[]
}

export type RunState = 'running' | 'done' | 'failed' | 'incomplete' | 'stopped'

export type RunTask = {
  type: 'run'
  /** Key of the task. Results use it in their ids */
  task: string
  /** "module:function" */
  function: string
  /** Name of the item, or "all" for a node that runs once */
  key: string
  params: Record<string, JsonValue>
  inputs: Record<string, Item | Item[] | Bundle[] | null>
  /** An empty folder. The worker writes only here */
  folder: string
  /** "cpu", or for example "cuda:0" */
  device: string
  threads: number
  /** Only for nodes that ask for it */
  story: Story | null
  /** Only for nodes that talk to one */
  program: ProgramPlace | null
}

/** Everything that a client needs to show a run, for example after the page was loaded again. */
export type RunView = {
  info: RunInfo
  nodes: NodeChanged[]
  /** Number of the last event that is part of this */
  n: number
}

export type RunsChanged = {
  type: 'runs'
  runs: RunInfo[]
}

export type Said = {
  level: 'info' | 'warning'
  text: string
}

export type SampleInfo = {
  id: string
  title: string
  about: string
  page: string
  licence: string
  cite: string
  /** Size of the download */
  bytes: number
  state: 'here' | 'missing' | 'loading' | 'failed'
  /** Bytes that are there */
  done: number
  message: string
}

export type SampleNews = {
  type: 'sample'
  sample: SampleInfo
}

export type SaveRequest = {
  /** If it is missing: a new one, next to the workflow */
  folder?: string | null
  /** Replace earlier results in this folder. Other files in it stay */
  replace?: boolean
}

export type SaveWorkflow = {
  workflow: Workflow
  path: string
  /** Where its relative paths start now */
  folder?: string | null
  replace?: boolean
}

export type SavedResults = {
  folder: string
  files: string[]
}

export type Say = {
  type: 'say'
  task: string
  level: 'info' | 'warning'
  text: string
}

export type SeenPart = {
  /** Missing: the user has chosen the place */
  number: number | null
  /** Left, top, right, bottom, as shares of the image */
  box: [number, number, number, number]
}

/** What a network says of every pixel. Both lists are bytes in base64, from left to right and from top to bottom. */
export type SeenPixels = {
  /** Of these lists. The picture can have more pixels */
  width: number
  height: number
  /** The number of the most likely class, with 16 bits each, the lower ones first. 65535: the image has no data there */
  kinds: string
  /** Its score, with 8 bits each. 255 means 1 */
  scores: string
}

export type SeenWay = {
  /** Only the brightness and the order of the colours differ */
  input: ModelInput
  pixels: SeenPixels
}

/** Areas or points that share the kind of place: on the ground if `crs` is there, otherwise pixels of an image. */
export type Sheet = {
  /** The image that it belongs to. Missing means all of them */
  item?: string | null
  /** Places are map coordinates in this projection, an EPSG code or WKT */
  crs?: string | null
  /** Places are pixels of an image that is so wide and so high */
  size?: [number, number] | null
  areas?: Area[]
  points?: [number, number][]
  /** Regions that the user has looked at and found nothing in */
  none?: string[]
}

/** A class of objects in a label image, and how it is painted. */
export type ShownClass = {
  name: string
  objects: number
  /** Red, green and blue. The same in every image with these classes */
  colour: [number, number, number]
}

/** The task has begun. If a worker ends before it says so, the task can run again on another one. */
export type Started = {
  type: 'started'
  task: string
}

export type Stop = {
  type: 'stop'
}

/** All that happened before a node, in the order of the workflow. Without folders. */
export type Story = {
  /** Its name */
  workflow: string
  steps: StoryStep[]
  /** What went in. The models are with the steps */
  files: FileRecord[]
  /** Methods section of a paper. Numbers in brackets stand for `references` */
  method: string
  references: Reference[]
  system: SystemRecord
  packs: Record<string, PackRecord>
  /** The run was limited to these items, so its results are partial */
  only: string[] | null
  /** Checks that couldn't run yet */
  waiting: WaitingCheck[]
}

/** What one node did. */
export type StoryStep = {
  node: string
  type: string
  version: string
  /** As the user sees it on the canvas */
  title: string
  category: string
  /** Names and values as people read them, also the defaults */
  settings: [string, string][]
  /** Its part of the methods section */
  method: string
  device: Device
  items: number
  /** Item and message */
  failed: Record<string, string>
  /** Items that never came here, because something before failed */
  skipped: string[]
  /** Items that are missing in its result, because the user agreed to that */
  left_out: string[]
  /** Item and messages */
  warnings: Record<string, string[]>
  /** What else it said, if it ran once */
  notes: string[]
  /** The network that it used */
  model: ModelCard | null
  /** Only for a check: a node before it that has learned from the same counts or marks. So the check looks better than the result is */
  used_by: string | null
}

export type SystemInfo = {
  system: SystemRecord
  workers: number
  cache_bytes: number
  cache_limit: number
  /** Where the server was started. New files are saved here unless the user says so */
  folder: string
}

export type SystemRecord = {
  app: string
  python: string
  system: string
  processor: string
  memory_gb: number
  gpu: string | null
}

export type TaskFailed = {
  type: 'failed'
  node: string
  key: string
  message: string
  hint: string
  /** Traceback, or the last lines a crashed worker wrote */
  log: string
}

export type TaskPreview = {
  type: 'preview'
  node: string
  key: string
  path: string
}

export type TaskProgress = {
  type: 'progress'
  node: string
  key: string
  done: number
  total: number
  text: string
}

export type TaskSays = {
  type: 'say'
  node: string
  key: string
  level: 'info' | 'warning'
  text: string
}

export type TemplateInfo = {
  id: string
  name: string
  description: string
  nodes: number
  samples: string[]
  /** Bytes of its models and sample data that aren't on this computer yet */
  download: number
  /** There is a small picture of its result */
  picture: boolean
}

/** What does a network find in an image? */
export type TryModel = {
  card: ModelCard
  /** Of its file. Missing: the model is on this computer already */
  path?: string | null
  /** Of the image */
  file?: string | null
  /** Instead of a file: an image that a node has made */
  artifact?: string | null
  /** If the network looks at parts of a larger image: which one. 0 is in the middle, and the others are spread over the image. Those without data are left out */
  part?: number
  /** Instead of a number: the part around this place, from the left and from the top */
  place?: [number, number] | null
  /** Look at parts of an image if it is a map, or larger than any photo, whatever the card says. For as long as nobody has decided that */
  map_in_parts?: boolean
  /** First find out which brightness and order of colours the network needs */
  search?: boolean
}

/** Let go of loaded models, because another worker needs the graphics card. */
export type Unload = {
  type: 'unload'
}

/** A new folder for files that were dropped on the page. */
export type Upload = {
  id: string
  folder: string
}

/** It is connected to the node, but can't run before somebody has drawn or counted. */
export type WaitingCheck = {
  /** As the user sees it on the canvas */
  title: string
  /** What somebody has to press, and the titles of the nodes with it */
  first: [string, string][]
}

export type WaySearch = {
  /** So many were looked at, or parts of one */
  images: number
  /** In at least one way, the network finds the same things in mirrored images */
  found: boolean
  /** Another way than that of the card is better */
  changed: boolean
  /** What a network for pixels says of the picture in each of the usual ways, in fewer pixels. Often only a person can see which one is right */
  ways: SeenWay[]
}

export type Wire = {
  from: [string, string]
  to: [string, string]
}

export type WireType = 'Image' | 'Labels' | 'Objects' | 'Regions' | 'Table' | 'Model' | 'File'

export type Workflow = {
  /** Number of this file format */
  nodoscope?: 1
  name?: string
  description?: string
  requires?: Requires
  nodes?: Record<string, NodeUse>
  wires?: Wire[]
  groups?: Group[]
  notes?: Note[]
  python_nodes?: Record<string, PythonNode>
}
