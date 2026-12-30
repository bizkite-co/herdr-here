"""Find the image files a reply names, so they can be shown in Slack."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

SUFFIXES = r"\.(?:png|jpe?g|gif|webp)"
# A Markdown link target or a code span may hold spaces; a bare path may not.
PATTERNS = (
    rf"\]\(<?([^)<>\n]+?{SUFFIXES})>?\)",
    rf"`([^`\n]+?{SUFFIXES})`",
    rf"(?<![\w/.~-])((?:~|\.{{1,2}})?/?(?:[\w.@-]+/)*[\w@-][\w.@-]*{SUFFIXES})(?![\w/])",
)
LIMIT = 5
LARGEST = 20 * 1024 * 1024


def image_paths(text: str, project: str) -> list[Path]:
    """Existing images named in the text, only from the project folder or the temp folder.

    The reply is written by an agent, so a path elsewhere is never uploaded.
    """
    allowed = [Path(project).resolve(), Path(tempfile.gettempdir()).resolve()]
    found: list[Path] = []
    for pattern in PATTERNS:
        for name in re.findall(pattern, text, flags=re.I):
            try:
                path = Path(name.strip()).expanduser()
                path = (path if path.is_absolute() else Path(project) / path).resolve()
                if (
                    path not in found
                    and path.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".webp")
                    and path.is_file()
                    and path.stat().st_size <= LARGEST
                    and any(root in path.parents for root in allowed)
                ):
                    found.append(path)
            except (OSError, RuntimeError, ValueError):
                continue
    return found[:LIMIT]
