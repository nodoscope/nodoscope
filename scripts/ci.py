"""Everything CI checks. The same steps run on your computer and on GitHub.

    powershell -ExecutionPolicy Bypass -File scripts/ci.ps1     # Windows
    scripts/ci.sh                                               # macOS and Linux

    --only python|editor     one half
    --skip-e2e               leave out the browser tests

The Python half and the editor half run side by side. The browser tests and the wheel need both, so they come later,
also side by side. On GitHub's small computers they wait for each other, because browser tests watch the clock.
Output is shown only for a step that fails. Only the standard library is used.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
EDITOR = ROOT / "frontend"
MIN_NODE = (22, 12)
printing = threading.Lock()


class Step(NamedTuple):
    name: str
    command: str
    folder: Path = ROOT


SITE = Step("docs: the site builds, and no link leads nowhere", "uv run --no-sync python scripts/website.py")
PYTHON = [
    # Bytecode at install time. Otherwise the first test compiles every module, and may time out on a slow disk.
    Step("python: install (locked)", "uv sync --locked --compile-bytecode"),
    Step("python: lint", "uv run --no-sync ruff check ."),
    Step("python: format", "uv run --no-sync ruff format --check ."),
    Step("workflows: nothing that others could misuse", "uv run --no-sync zizmor --offline -q .github"),
    Step("python: tests", "uv run --no-sync pytest -q -n 3 --dist loadgroup"),
    Step("python: no private terms", "uv run --no-sync python scripts/check_private.py --all"),
    SITE,
]
NODE_INSTALL = Step("editor: install (locked)", "npm ci --no-audit --no-fund --ignore-scripts", EDITOR)
NODE = [
    Step("editor: lint", "npm run lint", EDITOR),
    Step("editor: tests", "npm test", EDITOR),
    Step("editor: types and build", "npm run build", EDITOR),
]
BROWSER = [
    Step("browser: install", "npx playwright install chromium", EDITOR),
    Step("browser: tests", "npm run e2e", EDITOR),
]
WHEEL = [Step("package: installs and starts", "uv run --no-sync python scripts/check_wheel.py")]


def say(text: str) -> None:
    with printing:
        print(text, flush=True)


def environment() -> dict[str, str]:
    """A Node in .tools/node wins over the one on the PATH, for computers whose own Node is too old."""
    env = {**os.environ, "PYTHONUTF8": "1", "NO_COLOR": "1"}
    for name in ("VIRTUAL_ENV", "FORCE_COLOR"):  # Python tools read FORCE_COLOR=0 as "yes"
        env.pop(name, None)
    local = ROOT / ".tools" / "node"
    if local.is_dir():
        env["PATH"] = os.pathsep.join([str(local if os.name == "nt" else local / "bin"), env["PATH"]])
    return env


def run(step: Step, env: dict[str, str]) -> bool:
    program, *rest = step.command.split()
    found = shutil.which(program, path=env["PATH"])
    if not found:
        say(f"FAILED  {step.name}: {program} isn't installed")
        return False
    started = time.perf_counter()
    done = subprocess.run(
        [found, *rest], cwd=step.folder, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
        errors="replace",
    )  # fmt: skip
    seconds = time.perf_counter() - started
    if done.returncode:
        tail = "\n".join(done.stdout.splitlines()[-120:])
        say(f"FAILED  {step.name} (exit {done.returncode}, {seconds:.0f} s)\n{tail}\n")
        return False
    say(f"ok      {step.name} ({seconds:.0f} s)")
    return True


def install_node_packages(env: dict[str, str]) -> bool:
    """`npm ci` deletes and reinstalls everything, which takes a minute. Skip it while the lock file is unchanged."""
    lock = hashlib.sha256((EDITOR / "package-lock.json").read_bytes()).hexdigest()
    mark = EDITOR / "node_modules" / ".installed-from"
    if mark.is_file() and mark.read_text() == lock:
        say("ok      editor: packages match the lock file")
        return True
    if not run(NODE_INSTALL, env):
        return False
    mark.write_text(lock)
    return True


def node_is_new_enough(env: dict[str, str]) -> bool:
    node = shutil.which("node", path=env["PATH"])
    version = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip() if node else "none"
    numbers = re.match(r"v(\d+)\.(\d+)", version)
    if numbers and (int(numbers[1]), int(numbers[2])) >= MIN_NODE:
        return True
    say(f"FAILED  editor: needs Node {MIN_NODE[0]}.{MIN_NODE[1]} or newer, found {version}. See CONTRIBUTING.md.")
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Everything CI checks.")
    parser.add_argument("--only", choices=["python", "editor"])
    parser.add_argument("--skip-e2e", action="store_true")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows can't print every sign that a test prints
    env = environment()
    started = time.perf_counter()
    passed: dict[str, bool] = {}

    def work(name: str, steps: list[Step]) -> None:
        passed[name] = False  # until it has, also if this function itself breaks
        ready = name != "editor" or install_node_packages(env)
        passed[name] = ready and all(run(step, env) for step in steps)  # stops at the first failure

    def side_by_side(parts: list[tuple[str, list[Step]]]) -> None:
        threads = [threading.Thread(target=work, args=part) for part in parts]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    first, then = [], []
    if args.only != "editor":
        first.append(("python", PYTHON))
    if args.only != "python":
        if not node_is_new_enough(env):
            return 1
        first.append(("editor", NODE))
        if not args.skip_e2e:
            manual = [PYTHON[0], SITE] if args.only else []  # otherwise the Python half has made it
            then.append(("browser", [*manual, *BROWSER]))
    if args.only is None:
        then.append(("package", WHEEL))
    for parts in [first, *([part] for part in then)] if "CI" in os.environ else [first, then]:
        if all(passed.values()):
            side_by_side(parts)

    good = all(passed.values())
    say(f"\n{'All checks passed' if good else 'Some checks FAILED'} in {time.perf_counter() - started:.0f} s.")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
