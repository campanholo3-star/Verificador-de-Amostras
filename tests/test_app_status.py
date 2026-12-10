import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from sample_monitor.ui_main import SampleVerifierApp


class FloatingStatusTextTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.folder = tmp / "amostras"
        self.folder.mkdir()
        cfg = tmp / "config.json"
        cfg.write_text(
            json.dumps(
                {
                    "folder_path": str(self.folder),
                    "start_sample": "1000",
                    "files_per_sample_mode": "custom",
                    "custom_min_files": 3,
                    "custom_max_files": 3,
                    "extraction_mode": "first_block",
                    "blank_interval_samples": 0,
                }
            ),
            encoding="utf-8",
        )
        try:
            self.app = SampleVerifierApp(config_path=cfg)
        except tk.TclError as exc:
            self._tmp.cleanup()
            raise unittest.SkipTest(f"Tk indisponivel: {exc}")
        self.app.withdraw()
        self.app._ensure_floating_widget()

    def tearDown(self) -> None:
        self.app.destroy()
        self._tmp.cleanup()

    def _make(self, *names: str) -> None:
        for name in names:
            (self.folder / name).write_text("x")

    def _status(self) -> str:
        self.app._run_analysis_and_update()
        return self.app._floating._lbl_status.cget("text")

    def test_combine_error_text(self) -> None:
        self._make("1000_0.csv", "1000_1.csv", "1000_2.csv", "1000_combine.csv")
        self.assertEqual(self._status(), "Erro: 1 arquivo combine na pasta")

    def test_reading_text(self) -> None:
        self._make("1000_0.csv", "1000_1.csv", "1000_2.csv", "1001_0.csv", "1001_1.csv")
        self.assertEqual(self._status(), "Lendo 1001 (2/3) · aguardando")

    def test_in_sequence_text(self) -> None:
        self._make(*[f"{n}_{i}.csv" for n in (1000, 1001) for i in range(3)])
        self.assertEqual(self._status(), "Em sequência · 2 concluídas")


    def test_history_and_total_labels(self) -> None:
        self._make(*[f"{n}_{i}.csv" for n in (1000, 1001) for i in range(3)], "1002_0.csv", "1002_1.csv")
        self.app._run_analysis_and_update()
        fl = self.app._floating
        self.assertEqual(fl._lbl_prev.cget("text"), "1001")
        fl._toggle_history()
        self.assertEqual(fl._hist_list.get(0, "end"), ("1001", "1000"))
        fl._toggle_history()
        self.assertEqual(fl._lbl_meta.cget("text"), "Total de amostras: 2")
        self.assertEqual(fl._lbl_files.cget("text"), "8")
    def test_incomplete_sample_offers_repeat_and_ignore(self) -> None:
        self._make("1000_0.csv", "1000_1.csv", "1000_2.csv", "1001_0.csv", "1002_0.csv", "1002_1.csv", "1002_2.csv")
        self.app._run_analysis_and_update()
        self.app.update()
        self.assertTrue(self.app._floating._btn_repeat.winfo_ismapped())
        self.assertTrue(self.app._floating._btn_fix.winfo_ismapped())

    GREEN, ORANGE, RED = "#22C55E", "#F59E0B", "#EF4444"

    def _border(self) -> str:
        self.app._run_analysis_and_update()
        return self.app._floating._outer.cget("bg")

    def test_box_is_green_when_everything_is_ok(self) -> None:
        self._make(*[f"{n}_{i}.csv" for n in (1000, 1001) for i in range(3)])
        self.assertEqual(self._border(), self.GREEN)

    def test_box_is_orange_while_counting_files_of_a_sample(self) -> None:
        self._make(*[f"1000_{i}.csv" for i in range(3)], "1001_0.csv", "1001_1.csv")
        self.assertEqual(self._border(), self.ORANGE)

    def test_box_is_red_on_error(self) -> None:
        self._make("1000_0.csv", "1000_1.csv", "1000_2.csv", "1000_combine.csv")
        self.assertEqual(self._border(), self.RED)

    def test_box_turns_orange_for_a_new_sample_even_with_ignored_errors_in_panel(self) -> None:
        self._make(
            *[f"1000_{i}.csv" for i in range(3)],
            "1001_0.csv",
            *[f"1002_{i}.csv" for i in range(3)],
        )
        self.assertEqual(self._border(), self.RED)
        self.app._ignore_from_panel()
        self.assertEqual(self.app._floating._outer.cget("bg"), self.GREEN)
        self._make("1003_0.csv", "1003_1.csv")
        self.assertEqual(self._border(), self.ORANGE)
        self.assertIn("Lendo 1003", self.app._floating._lbl_status.cget("text"))

if __name__ == "__main__":
    unittest.main()
