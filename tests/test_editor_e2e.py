"""The editor's success suite, run through headless Chrome over CDP.

``tests/e2e/editor_e2e.mjs`` starts its own server and browser, so this wrapper
only decides whether the machine can run it. The assertion that matters is the
exit code: the runner fails when any promise in the file's header stops holding.
"""

from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tests" / "e2e" / "editor_e2e.mjs"
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")

NODE = shutil.which("node")


@unittest.skipUnless(NODE, "node is not installed")
@unittest.skipUnless(CHROME.exists(), "Google Chrome is not installed")
class EditorSuccessSuite(unittest.TestCase):
    def test_every_editor_promise_still_holds(self) -> None:
        node = NODE
        assert node is not None  # guaranteed by the class-level skip
        proc = subprocess.run(
            [node, str(RUNNER)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=900,
        )
        output = f"{proc.stdout}\n{proc.stderr}"
        self.assertNotIn("not ok", output, output[-6000:])
        self.assertEqual(proc.returncode, 0, output[-6000:])
        self.assertRegex(output, r"# pass \d+ / \d+")


if __name__ == "__main__":
    unittest.main()
