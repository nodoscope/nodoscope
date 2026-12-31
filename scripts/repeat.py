"""Repeat tests for some minutes, and count how often each one fails. For mistakes that happen only now and then.

    uv run python scripts/repeat.py python 10 tests/engine
    uv run python scripts/repeat.py browser 10 keyboard

GitHub's computers find more of them, because they are slow: gh workflow run repeat.yml -f tests=browser
The browser tests need the built editor and the manual: `npm run build` in frontend/, then `scripts/website.py`.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import time
from collections import Counter

from ci import EDITOR, ROOT, environment

PYTEST = "uv run --no-sync pytest -q -n 3 --dist loadgroup -p no:cacheprovider"
#: The command, its folder, and what the name of a failed test looks like in its output
KINDS = {
    "python": (PYTEST, ROOT, r"^(?:FAILED|ERROR) (\S+)"),
    "browser": ("npx playwright test", EDITOR, r"^ +\d+\) (.+?)[ ─]*$"),
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Repeat tests, and count how often each one fails.")
    parser.add_argument("tests", choices=KINDS)
    parser.add_argument("minutes", type=float)
    parser.add_argument("only", nargs="*", help="some of them, as pytest or Playwright understand it")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    command, folder, failure = KINDS[args.tests]
    env = environment()
    program, *rest = command.split()
    begin, rounds, failed = time.monotonic(), 0, Counter()
    while time.monotonic() - begin < args.minutes * 60:
        rounds += 1
        started = time.monotonic()
        done = subprocess.run(
            [shutil.which(program, path=env["PATH"]) or program, *rest, *args.only],
            cwd=folder, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
        )  # fmt: skip
        names = set(re.findall(failure, done.stdout, re.MULTILINE))
        if done.returncode and not names:
            names = {"the test program itself"}
        print(f"{rounds}. {time.monotonic() - started:.0f} s, {len(names)} failed", flush=True)
        if names:
            print("\n".join(done.stdout.splitlines()[-150:]), flush=True)
            failed.update(names)
            if args.tests == "browser":  # the next round removes the recordings and logs of this one
                kept = ROOT / ".cache" / "repeat" / str(rounds)
                shutil.copytree(EDITOR / "test-results", kept, dirs_exist_ok=True)
                for logs in (ROOT / ".cache" / "browser tests").glob("*/home/logs"):
                    shutil.copytree(logs, kept / "logs" / logs.parts[-3], dirs_exist_ok=True)
    print(f"\nRounds: {rounds}.", "Nothing failed." if not failed else "Failed:")
    for name, count in failed.most_common():
        print(f"{count:4} x {name}")
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
