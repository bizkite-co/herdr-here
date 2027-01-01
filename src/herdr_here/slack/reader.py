"""A small web page, served by the bridge, that reads one reply aloud.

`HERDR_SLACK_SERVE=address:port` turns it on. Bind it to a private network
address, such as this machine's Tailscale address: anyone who can reach it and
has a reply's link can read that reply. The page offers the device's own voice,
and an Edge voice when `HERDR_SLACK_VOICE` names one.
"""

from __future__ import annotations

import asyncio
import html
import logging
import os
import re
import secrets
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .speech import speakable

log = logging.getLogger(__name__)
PAGES = Path.home() / ".local/share/herdr-slack/reader"
TEMPLATE = Path(__file__).resolve().parent.parent / "share/slack/read.html"
KEPT = 500
PATH = re.compile(r"^/r/([A-Za-z0-9_-]{16,})(/audio)?$")


def edge_voice() -> str:
    spec = os.environ.get("HERDR_SLACK_VOICE", "")
    return spec[len("edge:") :] if spec.startswith("edge:") else ""


def save(text: str) -> str:
    """Keep a reply's spoken text and return the unguessable name of its page."""
    PAGES.mkdir(parents=True, exist_ok=True, mode=0o700)
    token = secrets.token_urlsafe(16)
    (PAGES / f"{time.time_ns()}-{token}.txt").write_text(speakable(text))
    for old in sorted(PAGES.glob("*.txt"))[:-KEPT]:
        old.unlink()
    return token


def load(token: str) -> str | None:
    found = next(PAGES.glob(f"*-{token}.txt"), None)
    return found.read_text() if found else None


def button(address: str, token: str) -> dict:
    return {
        "type": "actions",
        "elements": [
            {
                "type": "button",
                "action_id": "read",
                "url": f"http://{address}/r/{token}",
                "text": {"type": "plain_text", "text": "▶ Read"},
            }
        ],
    }


def page(text: str, voice: str) -> str:
    name = re.sub(r"(Multilingual)?Neural$", "", voice.split("-")[-1])
    filled = TEMPLATE.read_text().replace("{{CLOUD_HIDDEN}}", "" if voice else "hidden")
    return filled.replace("{{VOICE}}", html.escape(name)).replace("{{TEXT}}", html.escape(text))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:  # request paths are secrets
        pass

    def do_GET(self) -> None:
        found = PATH.match(self.path.split("?")[0])
        text = load(found[1]) if found else None
        if text is None:
            self.send_error(404)
        elif not found[2]:
            body = page(text, edge_voice()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)
        elif edge_voice():
            asyncio.run(self.stream(text, edge_voice()))
        else:
            self.send_error(404)

    async def stream(self, text: str, voice: str) -> None:
        """Pass the audio on as it arrives, so playing starts before it is all made."""
        started = False
        try:
            import edge_tts

            async for chunk in edge_tts.Communicate(text, voice).stream():
                if chunk["type"] != "audio":
                    continue
                if not started:
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/mpeg")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    started = True
                self.wfile.write(chunk["data"])
        except (BrokenPipeError, ConnectionResetError):
            pass  # the listener stopped
        except Exception as error:
            log.warning("could not make audio: %s", error)
            if not started:
                self.send_error(502)


def serve(address: str) -> None:
    """Serve until the process ends, waiting for the network address to exist."""
    host, _, port = address.rpartition(":")
    while True:
        try:
            ThreadingHTTPServer((host, int(port)), Handler).serve_forever()
        except OSError as error:
            log.warning("cannot serve the reader on %s yet: %s", address, error)
            time.sleep(30)
