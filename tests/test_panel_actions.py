import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from sample_monitor.ui_main import SampleVerifierApp


class PanelActionsTests(unittest.TestCase):
    """Alertas com escopo Todos/Individual e filtro da tabela (Todas / Só erros)."""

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
        names = (
            [f"1000_{i}.csv" for i in range(3)]
            + ["1001_0.csv"]
            + [f"1002_{i}.csv" for i in range(3)]
            + ["1003_0.csv"]
            + [f"1004_{i}.csv" for i in range(3)]
        )
        for name in names:
            (self.folder / name).write_text("x")
        self.app._run_analysis_and_update()
        self.app.update()
        self.alerts = list(self.app._last_result.alerts)

    def tearDown(self) -> None:
        self.app.destroy()
        self._tmp.cleanup()

    def _files(self, prefix: str) -> list[str]:
        return sorted(p.name for p in self.folder.iterdir() if p.name.startswith(prefix))

    def _selected_count(self) -> int:
        text = self.app._alerts_text
        count = 0
        for i in range(len(self.alerts)):
            span = text.tag_ranges(f"alert_{i}")
            if span and "alert_sel" in text.tag_names(span[0]):
                count += 1
        return count

    def _set_scope(self, scope: str) -> None:
        self.app.var_alert_scope.set(scope)
        self.app._on_alert_scope_changed()

    def test_two_incomplete_samples_raise_two_alerts(self) -> None:
        self.assertEqual([a.sample_id for a in self.alerts], ["1001", "1003"])

    def test_repeat_is_green_and_ignore_is_red_without_fix_button(self) -> None:
        self.assertEqual(self.app._btn_panel_repeat.cget("text"), "Repetir")
        self.assertEqual(self.app._btn_panel_repeat.cget("bg"), "#16A34A")
        self.assertEqual(self.app._btn_panel_fix.cget("text"), "Ignorar")
        self.assertEqual(self.app._btn_panel_fix.cget("bg"), "#DC2626")

    def test_scope_defaults_to_all_and_highlights_every_alert(self) -> None:
        self.assertEqual(self.app.var_alert_scope.get(), "all")
        self.assertEqual(self._selected_count(), 2)

    def test_individual_scope_highlights_only_the_selected_alert(self) -> None:
        self._set_scope("one")
        self.assertEqual(self._selected_count(), 1)
        self.app._select_alert(1)
        self.assertEqual(self._selected_count(), 1)
        self.assertEqual(self.app._selected_alert_key, (self.alerts[1].kind, self.alerts[1].detail))

    def test_clicking_an_alert_switches_to_individual(self) -> None:
        self.app._select_alert(1)
        self.assertEqual(self.app.var_alert_scope.get(), "one")
        self.assertEqual(self._selected_count(), 1)

    def test_repeat_all_removes_every_incomplete_sample(self) -> None:
        self.app._repeat_from_panel(confirm_override=True)
        self.assertEqual(self._files("1001_"), [])
        self.assertEqual(self._files("1003_"), [])
        self.assertEqual(len(self._files("1002_")), 3)

    def test_repeat_individual_removes_only_the_selected_sample(self) -> None:
        self._set_scope("one")
        self.app._select_alert(1)
        self.app._repeat_from_panel(confirm_override=True)
        self.assertEqual(self._files("1003_"), [])
        self.assertEqual(len(self._files("1001_")), 1)

    def test_repeat_declined_keeps_files(self) -> None:
        self.app._repeat_from_panel(confirm_override=False)
        self.assertEqual(len(self._files("1001_")), 1)
        self.assertEqual(len(self._files("1003_")), 1)

    def test_ignore_individual_mutes_only_the_selected_alert(self) -> None:
        self._set_scope("one")
        self.app._select_alert(0)
        self.app._ignore_from_panel()
        self.assertEqual(self.app._floating_muted_alerts, {(self.alerts[0].kind, self.alerts[0].detail)})
        self.assertEqual(len(self.app._last_result.alerts), 2)  # continua no Painel

    def test_ignore_all_clears_the_floating_box_error(self) -> None:
        self.app._ensure_floating_widget()
        self.app._run_analysis_and_update()
        self.assertTrue(self.app._floating._has_error)
        self.app._ignore_from_panel()
        self.assertFalse(self.app._floating._has_error)

    def test_table_filter_shows_only_errors_or_everything(self) -> None:
        tree = self.app._tree
        self.assertEqual(len(tree.get_children()), 5)
        self.app.var_table_filter.set("errors")
        self.app._on_table_filter_changed()
        rows = tree.get_children()
        self.assertEqual(len(rows), 2)
        self.assertTrue(all("error" in tree.item(r, "tags") for r in rows))
        self.app.var_table_filter.set("all")
        self.app._on_table_filter_changed()
        self.assertEqual(len(tree.get_children()), 5)

    def test_table_filter_shows_placeholder_when_there_are_no_errors(self) -> None:
        for name in self._files("1001_") + self._files("1003_"):
            (self.folder / name).unlink()
        self.app.var_table_filter.set("errors")
        self.app._run_analysis_and_update()
        rows = self.app._tree.get_children()
        self.assertEqual(len(rows), 1)
        self.assertIn("Nenhum erro", self.app._tree.item(rows[0], "values"))


if __name__ == "__main__":
    unittest.main()
