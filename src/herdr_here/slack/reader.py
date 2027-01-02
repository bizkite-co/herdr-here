"""A small web page, served by the bridge, that reads one reply aloud.

`HERDR_SLACK_SERVE=address:port` turns it on. Bind it to a private network
address, such as this machine's Tailscale address: anyone who can reach it and
has a reply's link can read that reply. The page uses the device's own voice.
"""

from __future__ import annotations

import html
import logging
import re
import secrets
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

log = logging.getLogger(__name__)
PAGES = Path.home() / ".local/share/herdr-slack/reader"
TEMPLATE = Path(__file__).resolve().parent.parent / "share/slack/read.html"
KEPT = 500
PATH = re.compile(r"^/r/([A-Za-z0-9_-]{16,})$")


def save(text: str) -> str:
    """Keep a reply's Markdown and return the unguessable name of its page."""
    PAGES.mkdir(parents=True, exist_ok=True, mode=0o700)
    token = secrets.token_urlsafe(16)
    (PAGES / f"{time.time_ns()}-{token}.txt").write_text(text)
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
                "url": f"{address.rstrip('/') if '://' in address else 'http://' + address}/r/{token}",
                "text": {"type": "plain_text", "text": "▶ Read"},
            }
        ],
    }


def formatted(text: str) -> str:
    """The reply as HTML. Raw HTML in it stays text, and images show only their label."""
    try:
        from markdown_it import MarkdownIt
    except ImportError:  # installed without the `slack` extra's renderer
        return f'<p class="plain">{html.escape(text)}</p>'
    markdown = MarkdownIt("js-default")  # no raw HTML, no javascript: links, tables on
    markdown.add_render_rule("image", lambda self, tokens, i, options, env: html.escape(tokens[i].content))
    return markdown.render(text)


def page(text: str) -> str:
    return TEMPLATE.read_text().replace("{{TEXT}}", formatted(text))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:  # request paths are secrets
        pass

    def do_GET(self) -> None:
        found = PATH.match(self.path.split("?")[0])
        text = load(found[1]) if found else None
        if text is None:
            self.send_error(404)
            return
        body = page(text).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)


def serve(address: str) -> None:
    """Serve until the process ends, waiting for the network address to exist."""
    host, _, port = address.rpartition(":")
    while True:
        try:
            ThreadingHTTPServer((host, int(port)), Handler).serve_forever()
        except OSError as error:
            log.warning("cannot serve the reader on %s yet: %s", address, error)
            time.sleep(30)
