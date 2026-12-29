"""Talk to herdr through its command line."""

from __future__ import annotations

import json
import subprocess


def herdr(*args: str) -> str:
    done = subprocess.run(["herdr", *args], capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise RuntimeError((done.stderr or done.stdout).strip()[:500])
    return done.stdout


def agents() -> list[dict]:
    return json.loads(herdr("agent", "list"))["result"]["agents"]


def screen(pane: str, lines: int = 60) -> str:
    return herdr("agent", "read", pane, "--source", "recent-unwrapped", "--lines", str(lines)).rstrip()
