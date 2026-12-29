"""Find, show and answer Claude Code's question dialog."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from .herdr import herdr, screen
from .transcripts import squash


def pending_question(agent: dict) -> tuple[list[dict], str]:
    """Unanswered questions of a Claude session, and the id of that call."""
    session = (agent.get("agent_session") or {}).get("value")
    # herdr does not report every dialog as blocked, so the transcript decides.
    if agent["agent_status"] == "working" or agent["agent"] != "claude" or not session:
        return [], ""
    asked: dict[str, list[dict]] = {}
    for path in (Path.home() / ".claude/projects").glob(f"*/{session}.jsonl"):
        for line in path.read_text(errors="replace").splitlines():
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            content = (entry.get("message") or {}).get("content")
            if entry.get("isSidechain") or not isinstance(content, list):
                continue
            for block in content:
                if block.get("type") == "tool_use" and block.get("name") == "AskUserQuestion":
                    asked[block["id"]] = block["input"]["questions"]
                elif block.get("type") == "tool_result":
                    asked.pop(block.get("tool_use_id"), None)
    for call, questions in reversed(asked.items()):
        return questions, call
    return [], ""


def format_questions(questions: list[dict]) -> str:
    out = []
    for number, question in enumerate(questions, 1):
        many = " _(choose one or more)_" if question.get("multiSelect") else ""
        out.append(f"**Question {number}: {question['question']}**{many}")
        out.append("\n".join(
            f"{i}. {option['label']}" + (f" — {option['description']}" if option.get("description") else "")
            for i, option in enumerate(question["options"], 1)
        ))
    example = " ".join("1,2" if q.get("multiSelect") else "1" for q in questions)
    how = "one number per question, separated by spaces; commas for several choices"
    out.append(f"Reply with {how}. Example: `{example}`")
    return "\n\n".join(out)


def parse_answers(text: str, questions: list[dict]) -> list[list[str]] | None:
    groups = re.sub(r"\s*,\s*", ",", text).replace(";", " ").split()
    if len(groups) != len(questions):
        return None
    answers = []
    for group, question in zip(groups, questions):
        picks = group.split(",")
        valid = {str(i) for i in range(1, len(question["options"]) + 1)}
        if not set(picks) <= valid or len(set(picks)) != len(picks):
            return None
        if len(picks) > 1 and not question.get("multiSelect"):
            return None
        answers.append(picks)
    return answers


def dialog(pane: str) -> str:
    """The screen below the last horizontal rule, where Claude Code draws its dialog."""
    return screen(pane, 60).split("─" * 20)[-1].lstrip("─")


def expect(pane: str, ready, what: str) -> str:
    """Wait for the dialog to reach a state, so no key lands in the wrong place."""
    deadline = time.monotonic() + 10
    while True:
        time.sleep(0.3)
        shown = dialog(pane)
        if ready(shown):
            return shown
        if time.monotonic() > deadline:
            raise RuntimeError(f"Stopped: {what} did not appear. Check with !screen, finish with !keys.")


def answer(pane: str, questions: list[dict], answers: list[list[str]]) -> None:
    """Drive Claude Code's question wizard: a number selects or toggles, right moves on."""

    def showing(question: dict):
        return lambda shown: squash(question["question"]) in squash(shown)

    def press(key: str) -> None:
        herdr("agent", "send-keys", pane, key)

    shown = dialog(pane)
    if not showing(questions[0])(shown) or "✔" in shown:
        raise RuntimeError("The dialog is not at its first question. Use !screen and !keys.")
    for number, (question, picks) in enumerate(zip(questions, answers), 1):
        expect(pane, showing(question), f"question {number}")
        for pick in picks:
            press(pick)
            if question.get("multiSelect"):
                expect(pane, lambda shown: f"{pick}. [✔]" in shown, f"the tick on choice {pick}")
        if question.get("multiSelect"):
            press("right")
    if len(questions) > 1:
        expect(pane, lambda shown: "Submit answers" in shown, "the review page")
        press("1")
    elif questions[0].get("multiSelect"):
        expect(pane, lambda shown: re.search(r"❯\s*Submit", shown), "the Submit button")
        press("enter")
    expect(pane, lambda shown: "to navigate" not in shown, "the closed dialog")
