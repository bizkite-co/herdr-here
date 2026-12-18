import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).parents[1] / "src" / "herdr_here" / "share" / "herdr-here"
HAS = Path(__file__).parents[1] / "src" / "herdr_here" / "share" / "has"
sys.path.insert(0, str(SCRIPT.parents[2]))

from herdr_here.install import install_scripts


class HerdrStatusTests(unittest.TestCase):
    def run_status(
        self, attached: bool, flag: str = "--status"
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        if attached:
            env["HERDR_ENV"] = "1"
        else:
            env.pop("HERDR_ENV", None)
        return subprocess.run(
            ["bash", str(SCRIPT), flag],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_reports_attached_session(self) -> None:
        result = self.run_status(attached=True)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "herdr-here: attached\n")

    def test_reports_plain_shell(self) -> None:
        result = self.run_status(attached=False)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "herdr-here: not attached\n")

    def test_short_flag_reports_attached_session(self) -> None:
        result = self.run_status(attached=True, flag="-s")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "herdr-here: attached\n")

    def test_installer_copies_status_launcher(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("herdr_here.install.shutil.which", return_value=None):
                scripts = install_scripts(Path(temp_dir), dry_run=False)
            self.assertTrue(scripts["has"].is_file())
            env = os.environ.copy()
            env["HERDR_ENV"] = "1"
            result = subprocess.run(
                ["bash", str(scripts["herdr-here"]), "-s"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "herdr-here: attached\n")

    def test_has_update_runs_codex_updater_before_agent(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            fake_bin = temp / "bin"
            fake_bin.mkdir()
            log = temp / "codex-calls"
            codex = fake_bin / "codex"
            codex.write_text(
                "#!/bin/sh\nprintf '%s\\n' \"$*\" >>\"$CODEX_CALL_LOG\"\n",
                encoding="utf-8",
            )
            codex.chmod(0o755)
            env = os.environ.copy()
            env.update(
                HERDR_ENV="1",
                CODEX_CALL_LOG=str(log),
                XDG_STATE_HOME=str(temp / "state"),
                PATH=f"{fake_bin}{os.pathsep}{env['PATH']}",
            )
            for command in (
                ["--update", "codex", "--model", "gpt"],
                ["codex", "--update", "--model", "gpt"],
            ):
                with self.subTest(command=command):
                    log.write_text("", encoding="utf-8")
                    result = subprocess.run(
                        ["bash", str(HAS), *command],
                        env=env,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(
                        log.read_text(encoding="utf-8").splitlines(),
                        ["update", "--model gpt"],
                    )


if __name__ == "__main__":
    unittest.main()
