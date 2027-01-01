"""Relay agents to Slack: one channel per project, with every session posting in it.

A message typed in the channel goes to the only session running there. With more
than one, a reply in a message's thread goes to the session that posted it.
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from .herdr import agents, herdr, screen
from .images import image_paths
from .questions import answer, format_questions, parse_answers, pending_question
from .reader import buttons
from .transcripts import agy_reply, claude_reply, codex_match, grok_reply, project_dir

DATA = Path.home() / ".local/share/herdr-slack"


log = logging.getLogger(__name__)
CHUNK = 11000  # Slack caps a markdown block at 12000 characters.
READ_ALOUD = ("loud_sound", "sound", "speaker")  # reactions that ask for audio
LISTEN = {
    "type": "actions",
    "elements": [{"type": "button", "action_id": "listen", "text": {"type": "plain_text", "text": "▶ Listen"}}],
}
REMEMBERED = 5000  # messages whose session is kept, for replies in their threads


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


def project_of(agent: dict) -> str:
    return Path(project_dir(agent)).name


def signature(agent: dict) -> str:
    """What tells this session from another of the same agent in one channel."""
    return agent.get("terminal_title_stripped") or agent["pane_id"]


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
        self.lock = threading.RLock()
        self.to_read: queue.Queue = queue.Queue()
        self.reader = os.environ.get("HERDR_SLACK_READER", "")  # address of the read-aloud page
        # projects whose replies get audio without being asked
        self.audio = {p.strip() for p in os.environ.get("HERDR_SLACK_AUDIO", "").split(",") if p.strip()}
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

    def remember(self, channel: str, ts: str, key: str) -> None:
        """Note which session a message belongs to, so a reply to it finds that session."""
        with self.lock:
            messages = self.state.setdefault("messages", {})
            messages[f"{channel}:{ts}"] = key
            for old in list(messages)[:-REMEMBERED]:
                del messages[old]
            self.save()

    def kept(self, ts: str) -> Path:
        return self.path.parent / "replies" / f"{re.sub(r'[^0-9.]', '', ts)}.md"

    def keep(self, ts: str, text: str) -> None:
        """Keep a reply as written: Slack hands it back with the line breaks gone."""
        path = self.kept(ts)
        path.parent.mkdir(mode=0o700, exist_ok=True)
        path.write_text(text)
        for old in sorted(path.parent.glob("*.md"))[:-500]:
            old.unlink(missing_ok=True)

    def post(
        self, channel: str, text: str, thread: str | None = None, agent: str = "", key: str = "", title: str = "",
        listen: bool = False,
    ) -> list[str]:
        name, icon = AGENTS.get(agent, (agent, ":white_circle:"))
        if f"agent-{agent}" in self.emoji:
            icon = f":agent-{agent}:"
        if title:
            name = f"{name} · {title}"[:80]
        identity = {"username": name, "icon_emoji": icon} if agent else {}
        posted = []
        for start in range(0, len(text) or 1, CHUNK):
            part = text[start : start + CHUNK] or "(no output)"
            message = {"channel": channel, "markdown_text": part}
            if listen:  # a button needs blocks; `text` is what notifications and read-aloud use
                action = buttons(self.reader, part) if self.reader else LISTEN
                blocks = [{"type": "markdown", "text": part}] + ([action] if action else [])
                message = {"channel": channel, "text": part, "blocks": blocks}
            if thread:
                message["thread_ts"] = thread
            try:
                sent = self.web.chat_postMessage(**message, **identity)
            except Exception as error:
                if "missing_scope" not in str(error):
                    raise
                sent = self.web.chat_postMessage(**message)  # no chat:write.customize yet
            if key:
                self.remember(channel, sent["ts"], key)
            if listen:
                self.keep(sent["ts"], part)
            posted.append(sent["ts"])
        return posted

    def show_images(self, channel: str, record: dict, output: str, agent: dict) -> None:
        """Upload the images a reply names, each once."""
        shown = record.setdefault("images", [])
        for path in image_paths(output, project_dir(agent)):
            stamp = f"{path}:{path.stat().st_mtime_ns}"
            if stamp in shown:
                continue
            try:
                self.web.files_upload_v2(channel=channel, file=str(path), title=path.name)
                shown.append(stamp)
            except Exception as error:  # the reply itself is already posted
                log.warning("could not upload %s: %s", path.name, error)
        del shown[:-200]

    def sync(self) -> None:
        running = [(agent, project_of(agent)) for agent in agents()]
        sessions: dict[str, int] = {}
        for _, project in running:
            sessions[channel_name(project)] = sessions.get(channel_name(project), 0) + 1
        for agent, project in running:
            if "*" not in self.projects and project not in self.projects:
                continue
            if agent["agent_status"] not in ("idle", "done", "blocked"):
                continue
            try:  # one failing session must not hide the others
                with self.lock:
                    self.sync_agent(agent, project, shared=sessions[channel_name(project)] > 1)
            except Exception as error:
                log.warning("sync failed for %s: %s", project, error)

    def sync_agent(self, agent: dict, project: str, shared: bool = False) -> None:
        key = session_key(agent)
        record = self.state["sessions"].get(key)
        blocked = agent["agent_status"] == "blocked"
        mark = f"{blocked}:{agent.get('state_change_seq')}"
        channel = self.channel(project)
        if record and record["channel"] != channel:
            record = None  # filed under another folder before: announce it in the right one
        if record and record.get("mark") == mark:
            record["pane"] = agent["pane_id"]
            return
        output, turn = latest_output(agent)
        digest = hashlib.sha256(f"{turn}\0{output}".encode()).hexdigest()
        who = {"agent": agent["agent"], "key": key, "title": signature(agent) if shared else ""}
        if not record:
            self.post(channel, f"**New session** · {signature(agent)}", **who)
            record = {"channel": channel, "digest": ""}
            self.state["sessions"][key] = record
            self.save()
        if digest != record["digest"]:
            note = "**Waiting for you.** Reply with `!keys …`\n\n" if blocked else ""
            if pending_question(agent)[0]:
                note = "**Waiting for you.**\n\n"
            sent = self.post(channel, note + output, listen=True, **who)
            if turn and not note and (project in self.audio or "*" in self.audio):
                for ts in sent:
                    self.to_read.put({"channel": channel, "ts": ts})
            if note:  # Slack only pushes a channel message to the phone when it names you
                self.web.chat_postMessage(channel=channel, text=f"<@{self.user}> {project} is waiting for you.")
            if turn:  # an agent's own words, not a copy of the screen
                self.show_images(channel, record, output, agent)
        elif record.get("tries", 0) < 3:
            # herdr can report a finished turn before the transcript is written: look again.
            record["tries"] = record.get("tries", 0) + 1
            return
        record.update(pane=agent["pane_id"], mark=mark, digest=digest, tries=0)
        self.save()

    def mark(self, channel: str, ts: str, name: str) -> None:
        """React to a message. Needs reactions:write, and is only a courtesy."""
        try:
            self.web.reactions_add(channel=channel, timestamp=ts, name=name)
        except Exception as error:
            log.debug("could not react: %s", error)

    def read_aloud(self) -> None:
        """Post audio for the queued messages, one at a time."""
        while True:
            item = self.to_read.get()
            try:
                self.speak(item["channel"], item["ts"])
            except Exception as error:
                self.post(item["channel"], f"Could not read that aloud: `{error}`")

    def speak(self, channel: str, ts: str) -> None:
        found = self.web.conversations_replies(channel=channel, ts=ts, limit=1, inclusive=True)["messages"]
        message = next((m for m in found if m["ts"] == ts), None)
        if not message:
            return
        text = self.kept(ts).read_text() if self.kept(ts).exists() else plain(message.get("text", ""))
        if not text:
            return
        self.mark(channel, ts, "headphones")
        thread = message.get("thread_ts") if message.get("thread_ts") != ts else None
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "text.txt"
            source.write_text(text)
            command = [sys.executable, "-m", "herdr_here.slack.speech", str(source), str(Path(folder) / "reply")]
            with (Path(folder) / "errors").open("w+") as errors:
                with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors, text=True) as speech:
                    for line in speech.stdout:  # upload each part as soon as it exists
                        self.web.files_upload_v2(channel=channel, thread_ts=thread, file=line.strip(), title="Read aloud")
                if speech.returncode:
                    errors.seek(0)
                    raise RuntimeError(errors.read().strip().splitlines()[-1][:300])

    def reaction(self, event: dict) -> None:
        item = event.get("item") or {}
        if event.get("user") != self.user or event.get("reaction") not in READ_ALOUD or item.get("type") != "message":
            return
        if item.get("channel") in self.state["channels"].values():
            self.to_read.put(item)

    def button(self, payload: dict) -> None:
        """A tap on ▶ Listen under a reply."""
        if payload.get("type") != "block_actions" or (payload.get("user") or {}).get("id") != self.user:
            return
        channel = (payload.get("channel") or {}).get("id")
        if channel in self.state["channels"].values():
            for action in payload.get("actions", []):
                if action.get("action_id") == "listen":
                    self.to_read.put({"channel": channel, "ts": payload["message"]["ts"]})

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

    def session_for(self, channel: str, thread: str | None) -> tuple[dict | None, str]:
        """The running agent a message is meant for, or why there is none."""
        running = agents()
        if thread:
            with self.lock:
                key = self.state.get("messages", {}).get(f"{channel}:{thread}") or next(
                    (  # threads started by earlier versions
                        key
                        for key, record in self.state["sessions"].items()
                        if record.get("thread") == thread and record["channel"] == channel
                    ),
                    None,
                )
            if not key:
                return None, "I don't know which session that thread belongs to. Reply to a newer message."
            agent = next((a for a in running if session_key(a) == key), None)
            return agent, "" if agent else "That session is no longer running."
        here = [a for a in running if self.state["channels"].get(channel_name(project_of(a))) == channel]
        here = [a for a in here if "*" in self.projects or project_of(a) in self.projects]
        if len(here) == 1:
            return here[0], ""
        if not here:
            return None, "No session is running for this project."
        names = "\n".join(f"- {AGENTS.get(a['agent'], (a['agent'],))[0]} · {signature(a)}" for a in here)
        return None, f"More than one session is running here:\n{names}\n\nReply in a thread on a message from the one you mean."

    def handle(self, event: dict) -> None:
        if event.get("type") == "reaction_added":
            self.reaction(event)
            return
        if event.get("type") != "message" or event.get("user") != self.user:
            return
        if event.get("subtype") not in (None, "file_share", "thread_broadcast"):
            return
        channel, thread = event["channel"], event.get("thread_ts")
        if channel not in self.state["channels"].values():
            return
        try:
            # Never type into a pane that now holds a different session.
            agent, problem = self.session_for(channel, thread)
            if not agent:
                self.post(channel, problem, thread)
                return
            key = session_key(agent)
            self.remember(channel, event.get("ts", ""), key)  # so a thread on your own message works
            pane, text = agent["pane_id"], plain(event.get("text", "")).strip()

            def reply(message: str) -> None:
                self.post(channel, message, thread, key=key)

            if event.get("files"):
                if pending_question(agent)[0]:
                    reply("Answer the open question first, then send the files again.")
                    return
                saved = " ".join(str(path) for path in self.download(event))
                herdr("agent", "prompt", pane, f"{text or 'See the attached files.'} [Attached files: {saved}]")
                reply(f"Sent {len(event['files'])} file(s) to the agent.")
                self.mark(channel, event.get("ts", ""), "white_check_mark")
            elif text == "!screen":
                reply(f"```\n{screen(pane)[-CHUNK + 100:]}\n```")
            elif text.startswith("!keys "):
                herdr("agent", "send-keys", pane, *text.split()[1:])
                time.sleep(2)
                reply(f"```\n{screen(pane, 30)}\n```")
            elif text and (questions := pending_question(agent)[0]):
                answers = parse_answers(text, questions)
                if answers is None:
                    reply("I could not read that.\n\n" + format_questions(questions))
                else:
                    answer(pane, questions, answers)
                    reply("Answers sent.")
            elif text:
                herdr("agent", "prompt", pane, f" {text}" if text.startswith("-") else text)
                self.mark(channel, event.get("ts", ""), "white_check_mark")
        except Exception as error:  # report it where the user is looking
            self.post(channel, f"Could not do that: `{error}`", thread)
