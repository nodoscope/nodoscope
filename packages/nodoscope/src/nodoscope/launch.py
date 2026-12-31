"""The first thing that runs. If this Python can't run Nodoscope, it starts Nodoscope again with one that can.

`uvx nodoscope` takes whatever Python it finds. That may be a new one, for which some libraries don't exist yet, or that
of Anaconda, which can't load parts of itself outside of its own environments. Then uv, which is installed together with
Nodoscope, gets a suitable Python once. Nothing may be imported here that needs more than a bare Python.
"""

from __future__ import annotations

import os
import sys

from nodoscope import __version__

OLDEST, NEWEST = (3, 12), (3, 14)  # the same in pyproject.toml and scripts/build.py; a test compares them
NEWEST_ON_INTEL_MACS = (3, 13)  # ONNX Runtime has no packages for them any more
RESTARTED = "NODOSCOPE_RESTARTED"
CHOICES = ("UV_PYTHON", "UV_PYTHON_PREFERENCE", "UV_MANAGED_PYTHON", "UV_NO_MANAGED_PYTHON")  # they led to this Python


def main() -> None:
    why = reason()
    if why and RESTARTED not in os.environ:
        raise SystemExit(restart(why))
    from nodoscope.cli import app

    app()


def reason() -> str:
    """Why this Python can't be used. Empty if it can."""
    if sys.version_info[:2] > NEWEST:
        return "Nodoscope isn't ready for Python {}.{} yet".format(*sys.version_info)
    if sys.version_info[:2] > _newest():
        return "Some libraries don't exist for Python {}.{} on a Mac with an Intel processor".format(*sys.version_info)
    if sys.platform == "win32" and os.path.isdir(os.path.join(sys.base_prefix, "conda-meta")):
        return "Anaconda's Python only works in Anaconda's own environments"
    if _is_windows_on_arm():
        return "Some libraries don't exist for this kind of processor"
    return ""


def restart(why: str) -> int:
    """Start this version again with another Python, and wait until it has finished."""
    from uv import find_uv_bin

    now = sys.version_info[:2]
    version = "{}.{}".format(*(now if OLDEST <= now <= _newest() else _newest()))
    python = f"cpython-{version}-windows-x86_64" if _is_windows_on_arm() else version  # Windows can translate these
    print(f"{why}, so it runs with its own Python {version}.", file=sys.stderr, flush=True)
    options = ["--isolated", "--managed-python", "--python", python, "--from", _source()]
    command = [find_uv_bin(), "tool", "run", *options, "nodoscope", *sys.argv[1:]]
    environment = {name: value for name, value in os.environ.items() if name not in CHOICES} | {RESTARTED: "1"}
    if sys.platform != "win32":
        os.execve(command[0], command, environment)  # noqa: S606

    import signal
    import subprocess

    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C reaches both, and is meant for the one that works
    return subprocess.run(command, env=environment).returncode


def _newest() -> tuple[int, int]:
    return NEWEST_ON_INTEL_MACS if sys.platform == "darwin" and os.uname().machine == "x86_64" else NEWEST


def _is_windows_on_arm() -> bool:
    return sys.platform == "win32" and "(ARM64)" in sys.version


def _source() -> str:
    """This version on PyPI, or the file that it was installed from."""
    import json

    about = os.path.join(os.path.dirname(os.path.dirname(__file__)), f"nodoscope-{__version__}.dist-info")
    try:
        with open(os.path.join(about, "direct_url.json"), encoding="utf-8") as file:
            return json.load(file)["url"]
    except OSError:
        return f"nodoscope=={__version__}"
