"""Copying text from the window through wl-copy / xclip / xsel."""
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

try:
    import _sandbox  # noqa: F401  keeps every store out of the real home
except ImportError:
    from tests import _sandbox  # noqa: F401

from vice.app import copy_text_to_clipboard


def _tool(directory: Path, name: str, body: str) -> None:
    path = directory / name
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


class TextClipboardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bin = Path(self.tmp.name)
        self.out = self.bin / "clipboard"
        patcher = mock.patch.dict(os.environ, {"PATH": str(self.bin)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_tool_that_keeps_serving_in_the_background_is_a_success(self) -> None:
        # wl-copy reads its input, forks, and the child keeps the clipboard
        # (and the inherited stderr) until something else is copied. That
        # copy worked, and must not wait for the child or be called failed.
        _tool(self.bin, "wl-copy", f'/bin/cat > "{self.out}"\n(/bin/sleep 5) &\nexit 0\n')
        started = time.monotonic()
        self.assertTrue(copy_text_to_clipboard("sudo dnf swap ffmpeg-free ffmpeg"))
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(self.out.read_text(), "sudo dnf swap ffmpeg-free ffmpeg")

    def test_a_failing_tool_falls_through_to_the_next(self) -> None:
        _tool(self.bin, "wl-copy", 'echo "no wayland display" >&2\nexit 1\n')
        _tool(self.bin, "xclip", f'/bin/cat > "{self.out}"\nexit 0\n')
        with self.assertLogs("vice-app", level="DEBUG") as logs:
            self.assertTrue(copy_text_to_clipboard("a\nb"))
        self.assertEqual(self.out.read_text(), "a\nb")
        self.assertTrue(any("no wayland display" in line for line in logs.output))

    def test_no_tool_at_all_is_a_failure(self) -> None:
        with self.assertLogs("vice-app", level="WARNING"):
            self.assertFalse(copy_text_to_clipboard("x"))
