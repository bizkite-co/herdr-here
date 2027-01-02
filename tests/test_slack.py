import urllib.request
import urllib.error
import threading
import json
import sys
import tempfile
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from herdr_here.slack import reader
from herdr_here.slack import herdr as herdr_cli
from herdr_here.slack import cli, images, questions, relay, speech, transcripts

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
        bridge.user, bridge.lock, bridge.projects = "U", __import__("threading").RLock(), {"*"}
        bridge.state = {"channels": {"h-p": "C"}, "sessions": {"s": {"thread": "1", "channel": "C"}}}
        agent = {"agent": "codex", "agent_status": "idle", "agent_session": {"value": "s"}, "pane_id": "p"}
        sent = []
        with patch.object(relay, "agents", return_value=[agent]), patch.object(relay, "herdr", lambda *a: sent.append(a)), \
                patch.object(bridge, "download", return_value=[Path("/tmp/a.jpg")], create=True), patch.object(bridge, "post", create=True), \
                patch.object(bridge, "remember", create=True):
            bridge.handle({"type": "message", "subtype": "file_share", "user": "U", "channel": "C",
                           "thread_ts": "1", "text": "Scans", "files": [{}]})
        self.assertEqual(sent[0][-1], "Scans [Attached files: /tmp/a.jpg]")


class CompactionTests(unittest.TestCase):
    def test_compaction_keeps_the_last_reply(self):
        entries = [
            {"type": "user", "message": {"content": "hello"}},
            {"type": "assistant", "uuid": "a1", "message": {"content": [{"type": "text", "text": "Hi."}]}},
            {"type": "user", "isCompactSummary": True, "message": {"content": "This session is being continued"}},
            {"type": "user", "isMeta": True, "message": {"content": "caveat"}},
            {"type": "user", "message": {"content": "<command-name>/compact</command-name>"}},
        ]
        with tempfile.TemporaryDirectory() as home:
            folder = Path(home) / ".claude/projects/x"
            folder.mkdir(parents=True)
            (folder / "s1.jsonl").write_text("\n".join(json.dumps(e) for e in entries))
            with patch.object(Path, "home", return_value=Path(home)):
                self.assertEqual(transcripts.claude_reply("s1"), ("Hi.", "a1"))


class ReaderAddressTests(unittest.TestCase):
    def test_button_accepts_a_bare_address_or_an_https_url(self):
        def url(address):
            return reader.button(address, "t")["elements"][0]["url"]

        self.assertEqual(url("127.0.0.1:1"), "http://127.0.0.1:1/r/t")
        self.assertEqual(url("https://host.example/"), "https://host.example/r/t")


class ScreenTests(unittest.TestCase):
    def test_blocked_agent_is_read_from_the_visible_screen(self):
        def fake(*args):
            if args[-1] != "visible":
                raise RuntimeError('{"error":{"code":"agent_not_idle"}}')
            return "Do you want to proceed?\n"

        with patch.object(herdr_cli, "herdr", fake):
            self.assertEqual(herdr_cli.screen("p"), "Do you want to proceed?")


class FlatChannelTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.posts, self.sent, self.running = [], [], []
        for target, replacement in (
            ("agents", lambda: self.running),
            ("herdr", lambda *a: self.sent.append(a)),
            ("latest_output", lambda agent: ("Reply " + agent["pane_id"], "t")),
            ("pending_question", lambda agent: ([], "")),
        ):
            patcher = patch.object(relay, target, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)
        web = type("Web", (), {})()
        web.chat_postMessage = lambda **m: self.posts.append(m) or {"ts": str(len(self.posts))}
        web.conversations_create = lambda **m: {"channel": {"id": "C"}}
        web.conversations_invite = lambda **m: None
        web.emoji_list = lambda: {"emoji": {}}
        with patch.object(relay, "DATA", Path(temp.name)):
            self.bridge = relay.Bridge(web, "U", {"*"})

    def agent(self, pane):
        return {"agent": "codex", "agent_status": "idle", "agent_session": {"value": pane}, "pane_id": pane,
                "cwd": "/work/app", "terminal_title_stripped": "Title " + pane}

    def say(self, text, thread=None):
        event = {"type": "message", "user": "U", "channel": "C", "text": text, "ts": "99"}
        self.bridge.handle({**event, "thread_ts": thread} if thread else event)

    def test_one_session_needs_no_thread(self):
        self.running = [self.agent("a")]
        self.bridge.sync()
        self.assertEqual([p["username"] for p in self.posts], ["Codex", "Codex"])
        self.assertFalse(any("thread_ts" in p for p in self.posts))
        self.say("go on")
        self.assertEqual(self.sent[-1], ("agent", "prompt", "a", "go on"))

    def test_waiting_agent_mentions_you(self):
        self.running = [{**self.agent("a"), "agent_status": "blocked"}]
        self.bridge.sync()
        self.assertEqual(self.posts[-1]["text"], "<@U> app is waiting for you.")

    def test_two_sessions_need_a_thread(self):
        self.running = [self.agent("a"), self.agent("b")]
        self.bridge.sync()
        self.assertIn("Codex · Title b", [p["username"] for p in self.posts])
        self.say("which one")
        self.assertEqual(self.sent, [])
        self.assertIn("More than one session", self.posts[-1]["markdown_text"])
        first_from_b = next(str(n) for n, p in enumerate(self.posts, 1) if p.get("username", "").endswith("b"))
        self.say("you", thread=first_from_b)
        self.assertEqual(self.sent[-1], ("agent", "prompt", "b", "you"))

    def test_ended_session_is_not_replaced(self):
        self.running = [self.agent("a")]
        self.bridge.sync()
        self.running = [self.agent("b")]
        self.say("still there?", thread="1")
        self.assertEqual(self.sent, [])


class SpeechTests(unittest.TestCase):
    def test_marks_are_not_spoken(self):
        text = speech.speakable("## Done\n- *Fixed* `bridge.py`\n```\nx = 1\n```\nSee <https://a.example|the docs>")
        for noise in ("#", "*", "`", "x = 1", "https"):
            self.assertNotIn(noise, text)
        for words in ("Done.", "Fixed bridge.py.", "Code omitted.", "the docs"):
            self.assertIn(words, text)

    def test_failed_edge_voice_falls_back_to_the_local_one(self):
        def down(*args):
            raise OSError("no service")

        said = []
        with patch.object(speech, "edge", down), patch.object(
            speech, "kokoro_voice", lambda spec: lambda text, path: said.append((spec, path))
        ):
            paths = list(speech.render("Hello.", "out", "edge:en-US-AndrewNeural"))
        self.assertEqual(said, [(speech.DEFAULT_VOICE, "out-01.mp3")])
        self.assertEqual(paths, ["out-01.mp3"])

    def test_long_text_is_split_without_losing_words(self):
        text = "One two three. " * 100 + "x" * 50
        pieces = speech.parts(text, 100)
        self.assertTrue(all(len(piece) <= 100 for piece in pieces))
        self.assertEqual(" ".join(pieces).split(), text.split())

    def test_voice_blend(self):
        self.assertEqual(speech.voice_mix("am_a"), [("am_a", 1.0)])
        self.assertEqual(speech.voice_mix("a:3,b:1"), [("a", 0.75), ("b", 0.25)])

    def test_only_my_speaker_reaction_is_queued(self):
        bridge = relay.Bridge.__new__(relay.Bridge)
        bridge.user, bridge.state, bridge.to_read = "U", {"channels": {"h-p": "C"}}, __import__("queue").Queue()
        item = {"type": "message", "channel": "C", "ts": "1"}
        for user, name in (("X", "loud_sound"), ("U", "thumbsup"), ("U", "loud_sound")):
            bridge.handle({"type": "reaction_added", "user": user, "reaction": name, "item": item})
        self.assertEqual(bridge.to_read.qsize(), 1)


class ImageTests(unittest.TestCase):
    def test_only_images_from_allowed_folders(self):
        with tempfile.TemporaryDirectory() as root:
            project, other, temp = (Path(root) / name for name in ("project", "other", "temp"))
            for folder in (project / "out", other, temp):
                folder.mkdir(parents=True)
            for path in (project / "out/a.png", project / "my chart.jpg", other / "secret.png", temp / "t.gif"):
                path.write_bytes(b"x")
            (project / "link.png").symlink_to(other / "secret.png")
            text = (f"Saved out/a.png. See [chart](my chart.jpg), `{temp}/t.gif`, {other}/secret.png, "
                    "link.png, ../other/secret.png and missing.png")
            with patch.object(tempfile, "gettempdir", return_value=str(temp)):
                found = images.image_paths(text, str(project))
            self.assertEqual(sorted(p.name for p in found), ["a.png", "my chart.jpg", "t.gif"])

    def test_only_my_tap_is_queued(self):
        bridge = relay.Bridge.__new__(relay.Bridge)
        bridge.user, bridge.state, bridge.to_read = "U", {"channels": {"h-p": "C"}}, __import__("queue").Queue()
        for user in ("X", "U"):
            bridge.button({"type": "block_actions", "user": {"id": user}, "channel": {"id": "C"},
                           "message": {"ts": "1"}, "actions": [{"action_id": "listen"}]})
        self.assertEqual(bridge.to_read.qsize(), 1)


class ReaderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = patch.object(reader, "PAGES", Path(temp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        server = ThreadingHTTPServer(("127.0.0.1", 0), reader.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = "http://127.0.0.1:%d" % server.server_port

    def test_a_reply_has_its_own_page(self):
        url = reader.button(self.base[7:], reader.save("Use <b> tags & stop."))["elements"][0]["url"]
        body = urllib.request.urlopen(url).read().decode()
        self.assertIn("Use &lt;b&gt; tags &amp; stop.", body)

    def test_formatting_is_kept_and_raw_html_is_not_run(self):
        body = reader.formatted("## Title\n\n- **one**\n\n<script>x</script> [bad](javascript:alert(1)) ![shot](/tmp/a.png)")
        self.assertIn("<h2>Title</h2>", body)
        self.assertIn("<li><strong>one</strong></li>", body)
        self.assertNotIn("<script>", body)
        self.assertNotIn('href="javascript', body)
        self.assertNotIn("<img", body)

    def test_unknown_page_is_not_found(self):
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(self.base + "/r/" + "x" * 22)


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
