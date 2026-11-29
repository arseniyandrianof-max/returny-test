import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import config


class ReleaseFilesTest(unittest.TestCase):
    def test_windows_update_keeps_previous_mac_files_and_honors_explicit_directory(self):
        with TemporaryDirectory() as temp:
            root = Path(temp) / "checkout"
            old = root.parent / "outputs" / "returny-1.1.0"
            new = root.parent / "outputs" / f"returny-{config.WINDOWS_RELEASE}"
            old.mkdir(parents=True)
            new.mkdir()
            (old / "returny-1.1.0-Windows-x64.zip").write_bytes(b"old")
            for name in ("returny-1.1.0-Apple-Silicon.dmg", "returny-1.1.0-Intel.dmg"):
                (old / name).write_bytes(b"mac")
            windows = new / f"returny-{config.WINDOWS_RELEASE}-Windows-x64.zip"
            with patch.object(config, "ROOT", root), patch.dict(os.environ, {}, clear=True):
                demo = config.Settings.load()
                self.assertIsNone(demo.artifact("windows"))
                windows.write_bytes(b"new")
                self.assertEqual(demo.artifact("windows"), windows)
                self.assertEqual(demo.artifact("mac-arm"), old / "returny-1.1.0-Apple-Silicon.dmg")
                self.assertEqual(demo.artifact("mac-intel"), old / "returny-1.1.0-Intel.dmg")
                os.environ["RETURNY_RELEASE_DIR"] = str(old)
                self.assertIsNone(config.Settings.load().artifact("windows"))
