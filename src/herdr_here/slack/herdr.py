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
    listed = json.loads(herdr("agent", "list"))["result"]["agents"]
    return [a for a in listed if a.get("agent")]  # a pane can lose its agent mid-listing


def screen(pane: str, lines: int = 60) -> str:
    read = ("agent", "read", pane, "--lines", str(lines), "--source")
    try:
        return herdr(*read, "recent-unwrapped").rstrip()
    except RuntimeError as error:
        # A full-screen agent that is waiting for an answer has no readable history.
        if "agent_not_idle" not in str(error):
            raise
        return herdr(*read, "visible").rstrip()
