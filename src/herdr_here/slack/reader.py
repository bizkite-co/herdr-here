"""Links to a page that reads a reply aloud on your own device.

The text travels in the part of the link after `#`, which the browser does not
send to the web host. The page is `share/slack/read.html`.
"""

from __future__ import annotations

import base64
import zlib

from .speech import parts, speakable

LIMIT = 3000  # Slack's longest button link
MOST = 20  # buttons; an actions block holds 25


def link(page: str, text: str) -> str:
    packer = zlib.compressobj(9, zlib.DEFLATED, -15)
    packed = packer.compress(text.encode()) + packer.flush()
    return f"{page}#z={base64.urlsafe_b64encode(packed).decode().rstrip('=')}"


def links(page: str, text: str) -> list[str]:
    """As few links as will hold the spoken text, split at sentence ends."""
    spoken = speakable(text)
    size = 6000
    while spoken:
        found = [link(page, piece) for piece in parts(spoken, size)]
        if all(len(url) <= LIMIT for url in found) or size <= 200:
            return [url for url in found if len(url) <= LIMIT][:MOST]
        size = size * 3 // 4
    return []


def buttons(page: str, text: str) -> dict | None:
    found = links(page, text)
    if not found:
        return None
    return {
        "type": "actions",
        "elements": [
            {
                "type": "button",
                "action_id": f"read-{number}",
                "url": url,
                "text": {"type": "plain_text", "text": "▶ Read" if len(found) == 1 else f"▶ Read {number}/{len(found)}"},
            }
            for number, url in enumerate(found, 1)
        ],
    }
