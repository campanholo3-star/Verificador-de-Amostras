import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from sample_monitor.config import load_settings
from sample_monitor.ui_main import SampleVerifierApp


class AppBlankBaselineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.folder_x = tmp / "x"
        self.folder_y = tmp / "y"
        self.folder_x.mkdir()
        self.folder_y.mkdir()
        self.cfg = tmp / "config.json"
        self.cfg.write_text(
            json.dumps(
                {
                    "folder_path": str(self.folder_x),
                    "start_sample": "1000",
                    "blank_interval_samples": 15,
                    "blank_baseline_completed": 8,
                    "blank_baseline_folder": str(self.folder_x),
                }
            ),
            encoding="utf-8",
        )
        try:
            self.app = SampleVerifierApp(config_path=self.cfg)
        except tk.TclError as exc:
            self._tmp.cleanup()
            raise unittest.SkipTest(f"Tk indisponivel: {exc}")
        self.app.withdraw()

    def tearDown(self) -> None:
        self.app.destroy()
        self._tmp.cleanup()

    def test_base_is_restored_for_same_folder(self) -> None:
        self.assertEqual(self.app._blank_baseline_completed, 8)

    def test_base_is_not_carried_to_another_folder(self) -> None:
        self.app.var_folder.set(str(self.folder_y))
        self.app._save_current_settings()
        saved = load_settings(self.cfg)
        self.assertEqual(self.app._blank_baseline_completed, 0)
        self.assertEqual(saved.blank_baseline_completed, 0)

    def test_base_saved_for_old_folder_is_not_valid_for_new_one(self) -> None:
        self.app.var_folder.set(str(self.folder_y))
        self.app._save_current_settings()
        saved = load_settings(self.cfg)
        self.assertEqual(Path(saved.blank_baseline_folder), self.folder_y)
        self.assertEqual(saved.blank_baseline_completed, 0)

    def test_interval_edit_before_first_analysis_keeps_restored_base(self) -> None:
        self.app._on_blank_interval_changed()
        self.assertEqual(self.app._blank_baseline_completed, 8)


if __name__ == "__main__":
    unittest.main()
