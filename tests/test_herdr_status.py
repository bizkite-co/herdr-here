import os
import subprocess
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "src" / "herdr_here" / "share" / "herdr-here"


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


if __name__ == "__main__":
    unittest.main()
