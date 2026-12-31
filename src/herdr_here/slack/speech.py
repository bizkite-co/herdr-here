"""Turn a reply into speech: Kokoro on this machine, or a Microsoft Edge voice.

Set `HERDR_SLACK_VOICE=edge:en-US-AndrewNeural` for Edge, which sends the text to
Microsoft. Kokoro is the default, and takes over if the Edge service fails.

Run as `python -m herdr_here.slack.speech TEXT_FILE OUT_PREFIX`. It prints each MP3
as it is finished. It is a separate process so the model's memory is freed afterwards.
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
from pathlib import Path

VOICES = Path.home() / ".local/share/herdr-slack/voices/kokoro"
MODEL_FILES = ("kokoro-v1.0.onnx", "voices-v1.0.bin")
MODEL_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
DEFAULT_VOICE = "am_michael:0.6,am_fenrir:0.4"
PART = 900  # characters in one audio file, so the first one arrives early


def speakable(text: str) -> str:
    """Drop the marks that would be read out as noise."""
    text = re.sub(r"```.*?(```|$)", " Code omitted. ", text, flags=re.S)
    text = re.sub(r"<[^|>\s]+\|([^>]*)>", r"\1", text)  # Slack link with a label
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)  # Markdown link
    text = re.sub(r"<?https?://[^\s>]+>?", "a link", text)
    text = re.sub(r"^\s*\|?[\s:|-]+\|[\s:|-]*$", "", text, flags=re.M)  # table rule
    text = re.sub(r"^\s*(#+|>|[-•*]|\|)\s*", "", text, flags=re.M)
    text = re.sub(r"\s*\|\s*", ", ", text)
    text = re.sub(r":[a-z0-9_+-]+:", "", text)
    text = re.sub(r"(?<!\w)[*_~`]+|[*_~`]+(?!\w)", "", text)
    lines = [line.strip(" ,") for line in text.splitlines()]
    return "\n".join(line if line.endswith((".", "!", "?", ":", ";")) else line + "." for line in lines if line)


def parts(text: str, limit: int = PART) -> list[str]:
    """Split at sentence ends into pieces of about `limit` characters."""
    out = [""]
    for sentence in re.split(r"(?<=[.!?:;])\s+", text.strip()):
        while len(sentence) > limit:
            cut = sentence.rfind(" ", 0, limit) + 1 or limit
            out.append(sentence[:cut].strip())
            sentence = sentence[cut:]
        if out[-1] and len(out[-1]) + len(sentence) >= limit:
            out.append("")
        out[-1] = f"{out[-1]} {sentence}".strip()
    return [part for part in out if part]


def voice_mix(spec: str) -> list[tuple[str, float]]:
    """`name` or `name:weight,name:weight`, with the weights scaled to add up to 1."""
    mix = [(name.strip(), float(weight or 1)) for name, _, weight in (item.partition(":") for item in spec.split(","))]
    total = sum(weight for _, weight in mix)
    return [(name, weight / total) for name, weight in mix]


def edge(voice: str, text: str, path: str) -> None:
    import edge_tts

    for last in (False, True):  # the service drops the odd request
        try:
            asyncio.run(asyncio.wait_for(edge_tts.Communicate(text, voice).save(path), 30))
            return
        except Exception:
            if last:
                raise


def kokoro_voice(spec: str):
    """A function that writes one piece of text to an MP3 with Kokoro."""
    try:
        import soundfile
        from kokoro_onnx import Kokoro
    except ImportError:
        sys.exit("Reading aloud needs the voice extra: uv tool install 'herdr-here[slack,voice]'")
    missing = [name for name in MODEL_FILES if not (VOICES / name).exists()]
    if missing:
        sys.exit(f"Download {', '.join(missing)} from {MODEL_URL} into {VOICES}")
    kokoro = Kokoro(str(VOICES / MODEL_FILES[0]), str(VOICES / MODEL_FILES[1]))
    style = sum(kokoro.get_voice_style(name) * weight for name, weight in voice_mix(spec))

    def say(text: str, path: str) -> None:
        audio, rate = kokoro.create(text, voice=style, speed=1.0, lang="en-us")
        soundfile.write(path, audio, rate, format="MP3")

    return say


def render(text: str, prefix: str, spec: str):
    """Write one MP3 for each part of the text, yielding each path when it is ready."""
    online = spec[len("edge:") :] if spec.startswith("edge:") else ""
    local = None
    for number, part in enumerate(parts(speakable(text)), 1):
        path = f"{prefix}-{number:02d}.mp3"
        if online:
            try:
                edge(online, part, path)
                yield path
                continue
            except Exception as error:  # an unofficial service: keep reading without it
                print(f"Edge voice failed, using Kokoro: {error}", file=sys.stderr)
                online = ""
        local = local or kokoro_voice(DEFAULT_VOICE if spec.startswith("edge:") else spec)
        local(part, path)
        yield path


def main() -> None:
    source, prefix = sys.argv[1], sys.argv[2]
    spec = os.environ.get("HERDR_SLACK_VOICE") or DEFAULT_VOICE
    for path in render(Path(source).read_text(), prefix, spec):
        print(path, flush=True)


if __name__ == "__main__":
    main()
