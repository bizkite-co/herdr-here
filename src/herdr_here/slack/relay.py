"""Relay agents to Slack: one channel per project, one thread per session."""

from __future__ import annotations

import hashlib
import html
import json
import logging
import re
import threading
import time
import urllib.request
from pathlib import Path

from .herdr import agents, herdr, screen
from .questions import answer, format_questions, parse_answers, pending_question
from .transcripts import agy_reply, claude_reply, codex_match, grok_reply, project_dir

DATA = Path.home() / ".local/share/herdr-slack"


log = logging.getLogger(__name__)
CHUNK = 11000  # Slack caps a markdown block at 12000 characters.


# How each agent signs its messages: display name, and the icon to use unless the
# workspace has a custom emoji named agent-<herdr agent name>, e.g. :agent-claude:.
AGENTS = {
    "claude": ("Claude", ":large_orange_circle:"),
    "codex": ("Codex", ":large_green_circle:"),
    "grok": ("Grok", ":black_circle:"),
    "agy": ("Antigravity", ":large_blue_circle:"),
    "opencode": ("OpenCode", ":large_purple_circle:"),
    "copilot": ("Copilot", ":large_yellow_circle:"),
}


def session_key(agent: dict) -> str:
    session = (agent.get("agent_session") or {}).get("value")
    return session or f"{agent['pane_id']}:{agent['terminal_id']}:{agent['agent']}"


def channel_name(project: str) -> str:
    return ("h-" + re.sub(r"[^a-z0-9_-]+", "-", project.lower()).strip("-"))[:80]


def latest_output(agent: dict) -> tuple[str, str]:
    """What to post, plus an id that tells two identical replies apart."""
    questions, call = pending_question(agent)
    if questions:
        return format_questions(questions), call
    if agent["agent_status"] != "blocked" and agent["agent"] == "claude":
        session = (agent.get("agent_session") or {}).get("value")
        if session:
            reply, turn = claude_reply(session)
            if reply:
                return reply, turn
    if agent["agent_status"] != "blocked" and agent["agent"] == "codex":
        reply, turn = codex_match(agent)
        if reply:
            return reply, turn
    if agent["agent_status"] != "blocked" and agent["agent"] == "grok":
        session = (agent.get("agent_session") or {}).get("value")
        if session:
            reply, turn = grok_reply(session)
            if reply:
                return reply, turn
    if agent["agent_status"] != "blocked" and agent["agent"] == "agy":
        session = (agent.get("agent_session") or {}).get("value")
        if session:
            reply, turn = agy_reply(session)
            if reply:
                return reply, turn
    return f"```\n{screen(agent['pane_id'])[-CHUNK + 100:]}\n```", ""


def plain(text: str) -> str:
    """Undo Slack's link and entity escaping."""
    text = re.sub(r"<((?:https?|mailto):[^|>]+)(\|[^>]*)?>", r"\1", text)
    return html.unescape(text)


class Bridge:
    def __init__(self, web, user: str, projects: set[str]):
        self.web, self.user, self.projects = web, user, projects
        self.lock = threading.Lock()
        try:
            self.emoji = set(web.emoji_list()["emoji"])
        except Exception:  # no emoji:read yet
            self.emoji = set()
        path = DATA / "state.json"
        self.path = path
        self.state = json.loads(path.read_text()) if path.exists() else {"channels": {}, "sessions": {}}

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1))
        tmp.replace(self.path)

    def channel(self, project: str) -> str:
        name = channel_name(project)
        if name not in self.state["channels"]:
            created = self.web.conversations_create(name=name, is_private=True)
            self.state["channels"][name] = created["channel"]["id"]
            self.save()
        channel = self.state["channels"][name]
        invited = self.state.setdefault("invited", [])
        if channel not in invited:
            self.web.conversations_invite(channel=channel, users=self.user)
            invited.append(channel)
            self.save()
        return channel

    def post(self, channel: str, text: str, thread: str | None = None, agent: str = "") -> str:
        first = None
        name, icon = AGENTS.get(agent, (agent, ":white_circle:"))
        if f"agent-{agent}" in self.emoji:
            icon = f":agent-{agent}:"
        identity = {"username": name, "icon_emoji": icon} if agent else {}
        for start in range(0, len(text) or 1, CHUNK):
            part = text[start : start + CHUNK] or "(no output)"
            message = {"channel": channel, "thread_ts": thread or first, "markdown_text": part}
            try:
                sent = self.web.chat_postMessage(**message, **identity)
            except Exception as error:
                if "missing_scope" not in str(error):
                    raise
                sent = self.web.chat_postMessage(**message)  # no chat:write.customize yet
            first = first or sent["ts"]
        return first

    def sync(self) -> None:
        for agent in agents():
            project = Path(project_dir(agent)).name
            if "*" not in self.projects and project not in self.projects:
                continue
            if agent["agent_status"] not in ("idle", "done", "blocked"):
                continue
            try:  # one failing session must not hide the others
                with self.lock:
                    self.sync_agent(agent, project)
            except Exception as error:
                log.warning("sync failed for %s: %s", project, error)

    def sync_agent(self, agent: dict, project: str) -> None:
        key = session_key(agent)
        record = self.state["sessions"].get(key)
        blocked = agent["agent_status"] == "blocked"
        mark = f"{blocked}:{agent.get('state_change_seq')}"
        channel = self.channel(project)
        if record and record["channel"] != channel:
            record = None  # filed under another folder before: start a thread in the right one
        if record and record.get("mark") == mark:
            record["pane"] = agent["pane_id"]
            return
        output, turn = latest_output(agent)
        digest = hashlib.sha256(f"{turn}\0{output}".encode()).hexdigest()
        if not record:
            title = agent.get("terminal_title_stripped") or project
            thread = self.post(channel, f"**{agent['agent']}** · {title}", agent=agent["agent"])
            record = {"channel": channel, "thread": thread, "digest": ""}
            self.state["sessions"][key] = record
            self.save()
        if digest != record["digest"]:
            note = "**Waiting for you.** Reply with `!keys …`\n\n" if blocked else ""
            if pending_question(agent)[0]:
                note = "**Waiting for you.**\n\n"
            self.post(channel, note + output, record["thread"], agent["agent"])
        elif record.get("tries", 0) < 3:
            # herdr can report a finished turn before the transcript is written: look again.
            record["tries"] = record.get("tries", 0) + 1
            return
        record.update(pane=agent["pane_id"], mark=mark, digest=digest, tries=0)
        self.save()

    def download(self, event: dict) -> list[Path]:
        """Save a message's files where the agent can read them."""
        folder = DATA / "uploads" / re.sub(r"[^0-9]", "", event["ts"])
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        saved = []
        for number, item in enumerate(event["files"], 1):
            url = item.get("url_private_download") or item.get("url_private") or ""
            if not url.startswith("https://files.slack.com/"):
                raise RuntimeError("Slack did not give a download link for a file.")
            request = urllib.request.Request(url, headers={"Authorization": f"Bearer {self.web.token}"})
            with urllib.request.urlopen(request, timeout=60) as response:
                # Without files:read, Slack answers with its sign-in page.
                if response.headers.get_content_type() == "text/html" and item.get("mimetype") != "text/html":
                    raise RuntimeError("The Slack app needs the files:read permission. Add it and reinstall.")
                name = re.sub(r"[^A-Za-z0-9._-]+", "_", item.get("name") or "file").lstrip(".")[-80:]
                path = folder / f"{number:02d}-{name}"
                path.write_bytes(response.read())
            saved.append(path)
        return saved

    def handle(self, event: dict) -> None:
        if event.get("type") != "message" or event.get("subtype") not in (None, "file_share") or event.get("user") != self.user:
            return
        with self.lock:
            match = next(
                (
                    (key, record)
                    for key, record in self.state["sessions"].items()
                    if record["thread"] == event.get("thread_ts") and record["channel"] == event["channel"]
                ),
                None,
            )
        if not match:
            return
        key, record = match
        channel, thread = record["channel"], record["thread"]
        try:
            # Never type into a pane that now holds a different session.
            agent = next((a for a in agents() if session_key(a) == key), None)
            if not agent:
                self.post(channel, "That session is no longer running.", thread)
                return
            pane, text = agent["pane_id"], plain(event.get("text", "")).strip()
            if event.get("files"):
                if pending_question(agent)[0]:
                    self.post(channel, "Answer the open question first, then send the files again.", thread)
                    return
                saved = " ".join(str(path) for path in self.download(event))
                herdr("agent", "prompt", pane, f"{text or 'See the attached files.'} [Attached files: {saved}]")
                self.post(channel, f"Sent {len(event['files'])} file(s) to the agent.", thread)
                return
            if text == "!screen":
                self.post(channel, f"```\n{screen(pane)[-CHUNK + 100:]}\n```", thread)
            elif text.startswith("!keys "):
                herdr("agent", "send-keys", pane, *text.split()[1:])
                time.sleep(2)
                self.post(channel, f"```\n{screen(pane, 30)}\n```", thread)
            elif text and (questions := pending_question(agent)[0]):
                answers = parse_answers(text, questions)
                if answers is None:
                    self.post(channel, "I could not read that.\n\n" + format_questions(questions), thread)
                else:
                    answer(pane, questions, answers)
                    self.post(channel, "Answers sent.", thread)
            elif text:
                herdr("agent", "prompt", pane, f" {text}" if text.startswith("-") else text)
        except Exception as error:  # report it where the user is looking
            self.post(channel, f"Could not do that: `{error}`", thread)
