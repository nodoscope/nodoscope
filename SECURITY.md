# Security

**Report a problem privately:** on GitHub, open **Security → Report a vulnerability**. Please don't open a public issue
first. We aim to answer within a week.

Only the newest release receives fixes.

## What we protect against

Node editors run code from strangers, and that has gone wrong before in other projects. Nodoscope is still being built, and
these are the rules it is built to. They apply to every change.

| Risk | Rule |
|---|---|
| Someone else on the network uses your server | It listens on `127.0.0.1` only. Requests need a random key, which is new at each start, and the `Host` and `Origin` headers are checked. Another address needs an explicit flag and a password. |
| A workflow file runs code | A workflow is data. Python inside it is shown to you and stays off until you trust that exact code. |
| A workflow makes Windows send a proof of your password to a stranger's computer | Nodoscope contacts another computer only after you have named it. It reads the text of every path before it looks there. A link can't open a file. |
| A workflow passes a command to another program | Settings for OpenDroneMap are plain words and numbers. Nothing goes through a shell. |
| A photo, a map or a list of plots makes your computer call somebody | The libraries that read files know only the formats we need and can't reach the internet. They open the file you chose and those that belong to it, such as the .dbf of a shapefile. A test offers them prepared files and a server that waits for a call. |
| A model file runs code | Models are ONNX or safetensors. Files that can hide code, such as `.pt` and `.pkl`, are never loaded. A network that takes its numbers from other files is refused. |
| A table that you pass on calculates something in Excel | Texts that would begin a formula in a CSV file get a `'` in front. |
| Somebody replaces a library or our own files | Every release names the exact version of each library. The zip file also has the checksums, and installs nothing else. A person has to agree before something is published, and what is published is compared with what was built and tried. |
| A node pack brings malware | Before you install it, you see its source, licence and packages. Packages come from a lock file with hashes. |
| A node pack breaks the app | Each pack runs in its own process with its own packages. The server never imports pack code. |
| Your images are damaged | Input files are never changed, and nothing is written next to them. |
| Private details leak through shared files | Results carry their workflow without full paths, user names or keys. |

**What this doesn't do:** a node pack that you installed runs with your own user rights. Separate processes stop
accidents, not a determined attacker. Install packs from people you trust.

**On a computer that several people use,** these limits stay:

- Browsers send a cookie to every port of a computer. If you open a page that another user of this computer serves, in the
  browser in which Nodoscope is open, that user gets your key. It works until you close Nodoscope.
- Other users can see the arguments of programs that start. The link that opens your browser is one. It works only once, and
  no longer than two minutes, but somebody could be faster than your browser.
- OpenDroneMap in the folder `C:\ODM`, where its own installer puts it, can be changed by other users. If Nodoscope installs
  it for you, it lies in a folder of yours.
