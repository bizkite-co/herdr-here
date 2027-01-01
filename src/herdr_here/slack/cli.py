"""The herdr-slack command."""

from __future__ import annotations

import argparse
import fcntl
import logging
import os
import sys
import threading
import time
from pathlib import Path

from . import reader
from .relay import DATA, Bridge

SHARE = Path(__file__).resolve().parent.parent / "share" / "slack"
REQUIRED = ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "SLACK_USER_ID", "HERDR_SLACK_PROJECTS")
MISSING_EXTRA = "herdr-slack needs the Slack extra: uv tool install 'herdr-here[slack]'"


def load_env() -> None:
    env = DATA / "env"
    if env.exists():
        for line in env.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.startswith("#"):
                os.environ.setdefault(key.strip(), value.strip())


def run() -> None:
    logging.basicConfig(format="%(message)s")
    load_env()
    missing = [k for k in REQUIRED if not os.environ.get(k)]
    if missing:
        sys.exit(f"Set {', '.join(missing)} in {DATA / 'env'}")
    try:
        from slack_sdk import WebClient
        from slack_sdk.http_retry.builtin_handlers import RateLimitErrorRetryHandler
        from slack_sdk.socket_mode import SocketModeClient
        from slack_sdk.socket_mode.response import SocketModeResponse
    except ImportError:
        sys.exit(MISSING_EXTRA)

    DATA.mkdir(parents=True, exist_ok=True)
    lock = (DATA / "lock").open("w")  # held until the process exits
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("The bridge is already running. See: systemctl --user status herdr-slack")

    web = WebClient(token=os.environ["SLACK_BOT_TOKEN"])
    web.retry_handlers.append(RateLimitErrorRetryHandler(max_retry_count=3))
    projects = {p.strip() for p in os.environ["HERDR_SLACK_PROJECTS"].split(",") if p.strip()}
    bridge = Bridge(web, os.environ["SLACK_USER_ID"], projects)
    socket = SocketModeClient(app_token=os.environ["SLACK_APP_TOKEN"], web_client=web)
    seen: set[str] = set()
    threading.Thread(target=bridge.read_aloud, daemon=True).start()
    if os.environ.get("HERDR_SLACK_SERVE"):
        threading.Thread(target=reader.serve, args=(os.environ["HERDR_SLACK_SERVE"],), daemon=True).start()

    def listen(client, request):
        client.send_socket_mode_response(SocketModeResponse(envelope_id=request.envelope_id))
        event_id = request.payload.get("event_id")
        if request.type == "events_api" and event_id not in seen:  # Slack may redeliver
            seen.add(event_id)
            bridge.handle(request.payload["event"])
        elif request.type == "interactive":
            bridge.button(request.payload)

    socket.socket_mode_request_listeners.append(listen)
    socket.connect()
    print(f"Bridge running for: {', '.join(sorted(projects))}", flush=True)
    while True:
        try:
            bridge.sync()
        except Exception as error:
            print(f"sync failed: {error}", file=sys.stderr, flush=True)
        time.sleep(5)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="herdr-slack", description="Continue herdr agent sessions from Slack.")
    parser.add_argument(
        "command", nargs="?", default="run", choices=("run", "manifest", "service"),
        help="run the relay (default), or print the Slack app manifest or the systemd user unit",
    )
    command = parser.parse_args(argv).command
    if command == "run":
        run()
    else:
        name = {"manifest": "manifest.yaml", "service": "herdr-slack.service"}[command]
        print((SHARE / name).read_text(), end="")
