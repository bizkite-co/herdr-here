import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from herdr_here.dash import (
    CTRL_B,
    KEY_TIMEOUT,
    ClosePrompt,
    WorkspaceItem,
    close_prompt_text,
    close_workspace,
    handle_close_key,
    workspace_close_message,
)


def workspace(label: str, workspace_id: str) -> WorkspaceItem:
    return WorkspaceItem(
        number=1,
        workspace_id=workspace_id,
        label=label,
        root="/tmp/example",
        branch="",
        dirty=False,
        ahead=0,
        behind=0,
        agents=[],
        attached=False,
        terminal_ids=[],
    )


class WorkspaceCloseMessageTests(unittest.TestCase):
    def test_success_names_the_workspace(self) -> None:
        ok, text = workspace_close_message(0, "", "", "beta-app")
        self.assertTrue(ok)
        self.assertEqual(text, "Closed beta-app.")

    def test_json_error_uses_the_server_message(self) -> None:
        raw = '{"error":{"code":"workspace_group_close_required","message":"linked worktrees are open"}}\n'
        ok, text = workspace_close_message(1, "", raw, "beta-app")
        self.assertFalse(ok)
        self.assertEqual(text, "Could not close beta-app: linked worktrees are open")

    def test_json_error_falls_back_to_the_code(self) -> None:
        raw = 'noise {"error":{"code":"workspace_group_close_required"}}'
        ok, text = workspace_close_message(1, "", raw, "beta-app")
        self.assertFalse(ok)
        self.assertEqual(text, "Could not close beta-app: workspace_group_close_required")

    def test_plain_error_is_kept(self) -> None:
        ok, text = workspace_close_message(1, "", "connection refused", "beta-app")
        self.assertFalse(ok)
        self.assertEqual(text, "Could not close beta-app: connection refused")

    def test_empty_failure_has_a_fallback(self) -> None:
        ok, text = workspace_close_message(1, "", "   ", "beta-app")
        self.assertFalse(ok)
        self.assertEqual(text, "Could not close beta-app: herdr workspace close failed")

    def test_long_error_is_shortened(self) -> None:
        ok, text = workspace_close_message(1, "", "x" * 200, "beta-app")
        self.assertFalse(ok)
        self.assertLessEqual(len(text), len("Could not close beta-app: ") + 160)
        self.assertTrue(text.endswith("..."))


class CloseChordTests(unittest.TestCase):
    def setUp(self) -> None:
        self.items = [workspace("alpha-app", "w1B"), workspace("beta-app", "w1J")]

    def test_ctrl_b_then_shift_d_asks_to_close_the_selected_workspace(self) -> None:
        prompt, effect, target = handle_close_key(ClosePrompt(), CTRL_B, self.items, 1)
        self.assertEqual(effect, "consumed")
        self.assertIsNone(target)
        self.assertEqual(close_prompt_text(prompt), "Prefix: D closes the selected workspace")

        prompt, effect, target = handle_close_key(prompt, ord("D"), self.items, 1)
        self.assertEqual(effect, "consumed")
        self.assertIsNone(target)
        self.assertEqual(prompt.pending, self.items[1])
        self.assertEqual(
            close_prompt_text(prompt),
            "Close beta-app? The shell in it stops. [y/N]",
        )

    def test_lowercase_d_does_not_ask_to_close(self) -> None:
        armed, _, _ = handle_close_key(ClosePrompt(), CTRL_B, self.items, 1)
        prompt, effect, target = handle_close_key(armed, ord("d"), self.items, 1)
        self.assertEqual(effect, "pass")
        self.assertIsNone(prompt.pending)
        self.assertIsNone(target)
        self.assertFalse(prompt.prefix_armed)

    def test_shift_d_without_the_prefix_does_not_ask(self) -> None:
        prompt, effect, _ = handle_close_key(ClosePrompt(), ord("D"), self.items, 1)
        self.assertEqual(effect, "pass")
        self.assertIsNone(prompt.pending)

    def test_y_confirms_and_other_keys_leave_it_open(self) -> None:
        asking = ClosePrompt(pending=self.items[1])
        prompt, effect, target = handle_close_key(asking, ord("y"), self.items, 0)
        self.assertEqual((effect, target, prompt.pending), ("confirm", self.items[1], None))

        prompt, effect, target = handle_close_key(asking, ord("Y"), self.items, 0)
        self.assertEqual(effect, "confirm")
        self.assertEqual(target, self.items[1])

        for key in (ord("n"), ord("q"), ord("D"), 27):
            prompt, effect, target = handle_close_key(asking, key, self.items, 0)
            self.assertEqual(effect, "cancel")
            self.assertEqual(target.label, "beta-app")
            self.assertIsNone(prompt.pending)

    def test_timeout_keeps_the_prefix_and_the_question(self) -> None:
        armed = ClosePrompt(prefix_armed=True)
        prompt, effect, _ = handle_close_key(armed, KEY_TIMEOUT, self.items, 1)
        self.assertEqual((effect, prompt), ("wait", armed))

        asking = ClosePrompt(pending=self.items[1])
        prompt, effect, _ = handle_close_key(asking, KEY_TIMEOUT, self.items, 1)
        self.assertEqual((effect, prompt.pending), ("wait", self.items[1]))

    def test_shift_d_with_nothing_selected_does_not_close(self) -> None:
        armed = ClosePrompt(prefix_armed=True)
        prompt, effect, target = handle_close_key(armed, ord("D"), [], 0)
        self.assertEqual(effect, "none")
        self.assertIsNone(prompt.pending)
        self.assertIsNone(target)


class CloseWorkspaceCommandTests(unittest.TestCase):
    def test_close_runs_workspace_close_for_that_id_only(self) -> None:
        item = workspace("beta-app", "w1J")
        completed = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
        with patch("herdr_here.dash.subprocess.run", return_value=completed) as run:
            ok, text = close_workspace("/usr/bin/herdr", item)
        self.assertTrue(ok)
        self.assertEqual(text, "Closed beta-app.")
        run.assert_called_once_with(
            ["/usr/bin/herdr", "workspace", "close", "w1J"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
        self.assertNotIn("--group", run.call_args.args[0])

    def test_close_reports_a_timeout_without_claiming_success(self) -> None:
        item = workspace("beta-app", "w1J")
        with patch(
            "herdr_here.dash.subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd="herdr", timeout=5),
        ):
            ok, text = close_workspace("/usr/bin/herdr", item)
        self.assertFalse(ok)
        self.assertIn("beta-app", text)
        self.assertNotIn("Closed", text)


if __name__ == "__main__":
    unittest.main()
