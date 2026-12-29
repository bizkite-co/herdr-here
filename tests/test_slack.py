import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from herdr_here.slack import cli, questions, relay, transcripts

QUESTIONS = [
    {"question": "Colour?", "options": [{"label": "Red"}, {"label": "Blue", "description": "Cool"}]},
    {"question": "Snacks?", "multiSelect": True, "options": [{"label": "Fig"}, {"label": "Nut"}]},
]


def write(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return path


class QuestionTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(questions.parse_answers("2 1, 2", QUESTIONS), [["2"], ["1", "2"]])
        for bad in ("2", "3 1", "1,2 1", "1 1,1", "yes no"):
            self.assertIsNone(questions.parse_answers(bad, QUESTIONS), bad)

    def test_format(self):
        text = questions.format_questions(QUESTIONS)
        self.assertIn("2. Blue — Cool", text)
        self.assertIn("Example: `1 1,2`", text)


class TranscriptTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        patcher = patch.object(Path, "home", return_value=self.home)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_claude(self):
        write(self.home / ".claude/projects/p/s.jsonl", [
            {"type": "user", "message": {"content": "hi"}},
            {"type": "assistant", "uuid": "u1", "message": {"content": [{"type": "text", "text": "Hello"}]}},
        ])
        self.assertEqual(transcripts.claude_reply("s"), ("Hello", "u1"))

    def test_codex_prefers_final_answer(self):
        def message(phase, text):
            return {"timestamp": phase, "payload": {"type": "message", "role": "assistant", "phase": phase,
                                                    "content": [{"type": "output_text", "text": text}]}}
        path = write(self.home / "rollout.jsonl", [message("commentary", "Looking"), message("final_answer", "Done")])
        self.assertEqual(transcripts.codex_reply(path)[0], "Done")

    def test_grok(self):
        write(self.home / ".grok/sessions/p/s/chat_history.jsonl", [
            {"type": "assistant", "content": "Old"},
            {"type": "user", "content": []},
            {"type": "assistant", "content": "New"},
        ])
        self.assertEqual(transcripts.grok_reply("s")[0], "New")

    def test_antigravity(self):
        write(self.home / ".gemini/antigravity-cli/brain/s/.system_generated/logs/transcript.jsonl", [
            {"type": "USER_INPUT"},
            {"type": "PLANNER_RESPONSE", "content": "Ready", "step_index": 3},
        ])
        self.assertEqual(transcripts.agy_reply("s"), ("Ready", "3"))


class ProjectTests(unittest.TestCase):
    def test_claude_project_comes_from_the_session(self):
        with tempfile.TemporaryDirectory() as home, patch.object(Path, "home", return_value=Path(home)):
            write(Path(home) / ".claude/projects/p/s.jsonl", [{"type": "mode"}, {"cwd": "/work/books"}])
            agent = {"agent": "claude", "agent_session": {"value": "s"}, "cwd": "/work/settings"}
            self.assertEqual(transcripts.project_dir(agent), "/work/books")
            self.assertEqual(transcripts.project_dir({"agent": "codex", "cwd": "/work/other"}), "/work/other")

    def test_attached_files_are_not_ignored(self):
        bridge = relay.Bridge.__new__(relay.Bridge)
        bridge.user, bridge.lock = "U", __import__("threading").Lock()
        bridge.state = {"sessions": {"s": {"thread": "1", "channel": "C"}}}
        agent = {"agent": "codex", "agent_status": "idle", "agent_session": {"value": "s"}, "pane_id": "p"}
        sent = []
        with patch.object(relay, "agents", return_value=[agent]), patch.object(relay, "herdr", lambda *a: sent.append(a)), \
                patch.object(bridge, "download", return_value=[Path("/tmp/a.jpg")], create=True), patch.object(bridge, "post", create=True):
            bridge.handle({"type": "message", "subtype": "file_share", "user": "U", "channel": "C",
                           "thread_ts": "1", "text": "Scans", "files": [{}]})
        self.assertEqual(sent[0][-1], "Scans [Attached files: /tmp/a.jpg]")


class CliTests(unittest.TestCase):
    def test_missing_extra_is_explained(self):
        env = dict.fromkeys(cli.REQUIRED, "x")
        with patch.dict("os.environ", env), patch.object(cli, "load_env"), patch.dict(sys.modules, {"slack_sdk": None}):
            with self.assertRaises(SystemExit) as raised:
                cli.run()
        self.assertEqual(raised.exception.code, cli.MISSING_EXTRA)

    def test_shared_files_are_packaged(self):
        for name in ("manifest.yaml", "herdr-slack.service"):
            self.assertTrue((cli.SHARE / name).is_file())

    def test_channel_name(self):
        self.assertEqual(relay.channel_name("My.Repo"), "h-my-repo")


if __name__ == "__main__":
    unittest.main()
