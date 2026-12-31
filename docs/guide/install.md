# Install it

!!! warning "Version 0.1 isn't released yet"

    Testers get a zip file from us, and start it [without a terminal](#without-a-terminal). Everybody else can start
    Nodoscope [from the source](#from-the-source). The way with a terminal will work after the release.

You need Windows 10 or 11, macOS 15 or newer, or Linux. Nobody has to be an administrator, and no graphics card is
needed. It takes 3 GB on the disk, and more if you have many or large images. Most work needs less than 2 GB of memory.
Only [one map from many photos](drone-photos.md#one-map-of-a-whole-flight) needs a computer with 16 GB.

## With a terminal

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), a small program that brings everything else.
   On Windows:

        winget install --id=astral-sh.uv -e

    On macOS and Linux:

        curl -LsSf https://astral.sh/uv/install.sh | sh

2. Open a new terminal, and type:

        uvx nodoscope

The first start downloads up to 350 MB, or 440 MB on Linux. Then the editor opens in your browser. Leave the terminal
open while you work, because closing it stops Nodoscope. The next time, the same line starts it in seconds, also without
the internet.

`uvx nodoscope@latest` brings a newer version, if there is one.

## Without a terminal

There is a zip file with a file that you double-click. Beside it is a short guide, *Read me first*.

**On Windows:**

1. Right-click the zip file and choose *Properties*. If you see *Unblock* at the bottom, tick it, and press *OK*.
   Without this, Windows may refuse to start Nodoscope.
2. Right-click the zip file again and choose *Extract All…*.
3. In the new folder, double-click *Start Nodoscope*.

**On a Mac:**

1. Double-click the zip file. A new folder appears.
2. Open the program *Terminal*. Type `sh` and a space.
3. Drag the file *Start Nodoscope.command* from the new folder into the window of Terminal, and press Enter.

A window says what is happening. When the editor opens in your browser, leave this window open while you work.

A new zip file brings a new version, and your results and models are there as before. You can delete the old folder then.

## From the source

You need [Git](https://git-scm.com), [uv](https://docs.astral.sh/uv/getting-started/installation/) and
[Node](https://nodejs.org) 22.12 or newer.

    git clone https://github.com/nodoscope/nodoscope
    cd nodoscope
    uv sync
    cd frontend && npm ci && npm run build && cd ..
    uv run python scripts/website.py
    uv run nodoscope

The line before the last makes the manual, which you find under **Help**.

[CONTRIBUTING.md](../../CONTRIBUTING.md) says how to change something.

## If it doesn't start

- **No page opens:** the window shows an address. Copy it into your browser.
- **The download stops:** start it again. It goes on where it stopped.
- **Something else is wrong with the computer:** `uvx nodoscope doctor` checks it, and says what to do about each
  problem.
- **Your institute blocks it:** show the next lines to its IT department.

> Nodoscope needs no administrator rights, and everything lies in one folder of the user. It opens a server for this
> computer only (127.0.0.1), and no port to the network. The first start needs pypi.org, files.pythonhosted.org,
> github.com, release-assets.githubusercontent.com and releases.astral.sh. After that, it needs no network. Models are
> downloaded from huggingface.co, and only after a click.

## Where it keeps its files

| System | Folder |
|---|---|
| Windows | `%LOCALAPPDATA%\nodoscope` |
| macOS | `~/Library/Application Support/nodoscope` |
| Linux | `~/.local/share/nodoscope` |

In this folder are the results of earlier runs (up to 20 GB, then the oldest go), models, sample images and logs. Your
own images stay where they are. If this disk is too small, set the variable `NODOSCOPE_HOME` to another folder before
you start Nodoscope.

## Remove it

Close Nodoscope and delete the folder above. Then type `uv cache clean`, which also removes what uv has downloaded for
other programs. If you had the zip file, delete it and its folder instead. If you let Nodoscope install OpenDroneMap,
remove it in the settings of Windows, like any other program.
