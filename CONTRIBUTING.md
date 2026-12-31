# Contributing

Thank you. The most useful contribution is a real counting or measuring job: images, how you count today, and what goes
wrong. Open an issue for that, no code needed.

## Set up

You need [uv](https://docs.astral.sh/uv/) and [Node](https://nodejs.org/) 22.12 or newer. If your own Node is older, unpack
a newer one into `.tools/node`. The scripts prefer it, and Git ignores it.

    git clone https://github.com/nodoscope/nodoscope
    cd nodoscope
    git config core.hooksPath .githooks
    uv sync
    cd frontend && npm ci && npm run build && cd ..
    uv run python scripts/website.py                            # the manual that the editor opens

`uv run nodoscope doctor` then shows whether everything is in place, and `uv run nodoscope` opens the editor.

## Check your change

    powershell -ExecutionPolicy Bypass -File scripts/ci.ps1     # Windows
    scripts/ci.sh                                               # macOS and Linux

This runs what GitHub runs. Tests need no network, graphics card or model. Tests that do are marked `live` and don't run
by default. After a change to a core node or a file format, run `uv run python scripts/generate.py` first.

## Rules

- **One topic per pull request,** in small commits with honest messages.
- **A bug gets a test first.** The test fails without the fix.
- **If a node's results change, raise its version.** Old results stay reproducible that way.
- **Every measurement has a unit** or says `px`. Never guess a scale.
- **Licences.** Your contribution is under GPL-3.0, like the project. Don't paste code of other projects that is GPL, AGPL or
  without a licence, or from React Flow Pro.
- **AI assistants are welcome.** You are the author: read, test and understand what you send, and say in the pull request
  that you used one.

[The specification](docs/spec/README.md) describes the formats of files and messages, and has to change together with them.
