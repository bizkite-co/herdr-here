"""Read the last reply from each agent's own log."""

from __future__ import annotations

import json
from pathlib import Path

from .herdr import screen


def squash(text: str) -> str:
    """Letters and digits only, so terminal wrapping and markdown marks do not matter."""
    return "".join(c for c in text.lower() if c.isalnum())


def project_dir(agent: dict) -> str:
    """The folder a session belongs to, which can differ from its process folder."""
    session = (agent.get("agent_session") or {}).get("value")
    if agent["agent"] == "claude" and session:
        for path in (Path.home() / ".claude/projects").glob(f"*/{session}.jsonl"):
            with path.open(errors="replace") as log:
                for line in log:
                    try:
                        cwd = json.loads(line).get("cwd")
                    except json.JSONDecodeError:
                        continue
                    if cwd:
                        return cwd
    return agent["cwd"]


def _housekeeping(entry: dict, content) -> bool:
    """A user entry Claude Code wrote itself, such as a compaction summary. Not a prompt."""
    if entry.get("isCompactSummary") or entry.get("isMeta"):
        return True
    return isinstance(content, str) and content.startswith(("<command-name>", "<local-command-"))


def claude_reply(session: str) -> tuple[str, str]:
    """Text and last entry id of the last assistant turn in a Claude Code transcript."""
    for path in (Path.home() / ".claude/projects").glob(f"*/{session}.jsonl"):
        texts: list[str] = []
        turn = ""
        for line in path.read_text(errors="replace").splitlines():
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            content = (entry.get("message") or {}).get("content")
            if entry.get("isSidechain"):
                continue
            if entry.get("type") == "assistant" and isinstance(content, list):
                new = [b["text"] for b in content if b.get("type") == "text"]
                if new:
                    texts += new
                    turn = entry.get("uuid", "")
            elif entry.get("type") == "user" and not _housekeeping(entry, content) and (
                isinstance(content, str) or any(b.get("type") == "text" for b in content or [])
            ):
                texts = []  # a new prompt starts a new turn
        return "\n\n".join(texts).strip(), turn
    return "", ""


def codex_reply(path: Path) -> tuple[str, str]:
    """Text and timestamp of the last turn's answer in a Codex transcript."""
    final: list[str] = []
    other: list[str] = []
    turn = ""
    with path.open(errors="replace") as log:
        for line in log:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            item = entry.get("payload") or {}
            if item.get("type") == "task_started":
                final, other = [], []
            elif item.get("type") == "message" and item.get("role") == "assistant":
                texts = [b["text"] for b in item.get("content") or [] if b.get("type") == "output_text"]
                (final if item.get("phase") == "final_answer" else other).extend(texts)
                turn = entry.get("timestamp", "")
    return "\n\n".join(final or other).strip(), turn


def codex_match(agent: dict) -> tuple[str, str]:
    """The reply, among recent Codex logs for this folder, that the pane is showing.

    herdr gives no session id for Codex, and several sessions can share a folder.
    Returns nothing unless the screen confirms the match.
    """
    logs = sorted(
        (Path.home() / ".codex/sessions").glob("*/*/*/rollout-*.jsonl"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    shown = squash(screen(agent["pane_id"], 200))
    best, score, tried = ("", ""), 0, 0
    for path in logs:
        try:
            with path.open(errors="replace") as log:
                meta = json.loads(log.readline())["payload"]
        except (ValueError, KeyError):
            continue
        source = meta.get("source")
        if meta.get("cwd") != agent["cwd"] or (isinstance(source, dict) and "subagent" in source):
            continue
        reply, turn = codex_reply(path)
        tail = squash(reply)[-600:]
        pieces = [tail[i : i + 25] for i in range(0, max(len(tail) - 24, 1), 25)] if tail else []
        hits = sum(piece in shown for piece in pieces)
        if hits > score and hits >= min(3, len(pieces)):
            best, score = (reply, turn), hits
        tried += 1
        if tried == 8:
            break
    return best


def grok_reply(session: str) -> tuple[str, str]:
    """Text and position of the last turn in a Grok transcript."""
    for path in (Path.home() / ".grok/sessions").glob(f"*/{session}/chat_history.jsonl"):
        texts: list[str] = []
        turn = ""
        with path.open(errors="replace") as log:
            for number, line in enumerate(log):
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if entry.get("type") == "user" and not entry.get("synthetic_reason"):
                    texts = []  # a new prompt starts a new turn
                elif entry.get("type") == "assistant" and entry.get("content"):
                    texts.append(entry["content"])
                    turn = str(number)
        return "\n\n".join(texts).strip(), turn
    return "", ""


def agy_reply(session: str) -> tuple[str, str]:
    """Text and step of the last turn in an Antigravity transcript."""
    path = Path.home() / ".gemini/antigravity-cli/brain" / session / ".system_generated/logs/transcript.jsonl"
    texts: list[str] = []
    turn = ""
    if path.exists():
        for line in path.read_text(errors="replace").splitlines():
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if entry.get("type") == "USER_INPUT":
                texts = []  # a new prompt starts a new turn
            elif entry.get("type") == "PLANNER_RESPONSE" and entry.get("content"):
                texts.append(entry["content"])
                turn = str(entry.get("step_index"))
    return "\n\n".join(texts).strip(), turn
