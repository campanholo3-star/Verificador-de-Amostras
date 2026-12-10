import json
import tempfile
import unittest
from pathlib import Path

from sample_monitor.config import (
    AppSettings,
    load_settings,
    resolve_blank_baseline,
    save_settings,
)


class BlankBaselineTests(unittest.TestCase):
    def test_same_folder_keeps_saved_baseline(self) -> None:
        self.assertEqual(resolve_blank_baseline(8, "C:/x/y", "C:/x/y"), 8)

    def test_different_folder_returns_zero(self) -> None:
        self.assertEqual(resolve_blank_baseline(8, "C:/x/y", "C:/x/z"), 0)

    def test_path_spelling_is_normalized(self) -> None:
        self.assertEqual(resolve_blank_baseline(8, "C:/x/y", "C:\\x\\y\\"), 8)

    def test_empty_saved_folder_returns_zero(self) -> None:
        self.assertEqual(resolve_blank_baseline(8, "", "C:/x/y"), 0)

    def test_negative_saved_baseline_returns_zero(self) -> None:
        self.assertEqual(resolve_blank_baseline(-3, "C:/x/y", "C:/x/y"), 0)

    def test_old_config_without_new_fields_loads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"start_sample": "1000"}), encoding="utf-8")
            loaded = load_settings(path)
        self.assertEqual(loaded.blank_baseline_completed, 0)
        self.assertEqual(loaded.blank_baseline_folder, "")

    def test_new_fields_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            save_settings(
                AppSettings(blank_baseline_completed=5, blank_baseline_folder="C:/x/y"),
                path,
            )
            loaded = load_settings(path)
        self.assertEqual(loaded.blank_baseline_completed, 5)
        self.assertEqual(loaded.blank_baseline_folder, "C:/x/y")


if __name__ == "__main__":
    unittest.main()
