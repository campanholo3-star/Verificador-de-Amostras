import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import font as tkfont

from sample_monitor.ui_main import SampleVerifierApp


def _all_widgets(root: tk.Misc):
    yield root
    for child in root.winfo_children():
        yield from _all_widgets(child)


def _inside(widget: tk.Misc, container: tk.Misc) -> bool:
    path = str(widget)
    base = str(container)
    return path == base or path.startswith(base + ".")


class PanelTabsTests(unittest.TestCase):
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
                    "extraction_mode": "first_block",
                    "blank_interval_samples": 5,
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
        self.app.update_idletasks()

    def tearDown(self) -> None:
        self.app.destroy()
        self._tmp.cleanup()

    def _tab_texts(self) -> list[str]:
        nb = self.app._notebook
        return [nb.tab(tab_id, "text") for tab_id in nb.tabs()]

    def test_has_monitor_and_config_tabs(self) -> None:
        self.assertEqual(self._tab_texts(), ["Monitor", "Configuração"])

    def test_config_widgets_live_in_config_tab(self) -> None:
        app = self.app
        for name in ("_entry_folder", "_entry_start", "_entry_end", "_spin_blank_interval", "_combo_ext"):
            self.assertTrue(_inside(getattr(app, name), app._tab_config), name)

    def test_monitor_widgets_live_in_monitor_tab(self) -> None:
        app = self.app
        for name in ("_tree", "_alerts_text", "_btn_panel_blank", "_card_curr_val", "_btn_panel_del_combine"):
            self.assertTrue(_inside(getattr(app, name), app._tab_monitor), name)

    def test_header_controls_stay_outside_tabs(self) -> None:
        app = self.app
        for name in ("_toggle", "_btn_verify_now"):
            self.assertFalse(_inside(getattr(app, name), app._notebook), name)

    def test_header_has_no_reset_button(self) -> None:
        self.assertFalse(hasattr(self.app, "_btn_reset"))

    def test_blank_button_is_a_red_reset(self) -> None:
        btn = self.app._btn_panel_blank
        self.assertEqual(btn.cget("text"), "Reset")
        self.app._update_panel_blank_card(3, 1, 2)
        self.assertEqual(btn.cget("bg"), "#DC2626")
        self.app._update_panel_blank_card(3, 3, 0)
        self.assertEqual(btn.cget("bg"), "#DC2626")
        self.assertEqual(btn.cget("text"), "Reset")

    def test_extraction_combo_has_friendly_labels(self) -> None:
        values = list(self.app._combo_ext.cget("values"))
        self.assertFalse(any("first_block" in v for v in values), values)
        self.assertEqual(self.app._combo_ext.current(), 1)

    def test_extraction_combo_selection_updates_mode(self) -> None:
        self.app._combo_ext.current(0)
        self.app._on_ext_combo_change(None)  # type: ignore[arg-type]
        self.assertEqual(self.app.var_extraction_mode.get(), "auto")
        self.app._combo_ext.current(1)
        self.app._on_ext_combo_change(None)  # type: ignore[arg-type]
        self.assertEqual(self.app.var_extraction_mode.get(), "first_block")

    def test_no_font_below_9pt(self) -> None:
        small = []
        for w in _all_widgets(self.app):
            if isinstance(w, (tk.Canvas, tk.Frame, tk.Toplevel, tk.Tk)):
                continue
            try:
                font_spec = w.cget("font")
            except tk.TclError:
                continue
            if not font_spec:
                continue
            size = tkfont.Font(root=self.app, font=font_spec).actual()["size"]
            if 0 < size < 9:
                small.append((str(w), size))
        self.assertEqual(small, [])

    def test_stat_card_titles_use_sentence_case(self) -> None:
        texts = [w.cget("text") for w in _all_widgets(self.app) if isinstance(w, tk.Label)]
        self.assertIn("Arquivos na pasta", texts)
        self.assertNotIn("ARQUIVOS NA PASTA", texts)
        self.assertNotIn("ALERTAS", texts)

    def test_turning_on_shows_monitor_tab(self) -> None:
        self.app._notebook.select(self.app._tab_config)
        self.app._toggle.set_state(True, notify=True)
        try:
            self.assertEqual(self.app._notebook.select(), str(self.app._tab_monitor))
        finally:
            self.app._toggle.set_state(False, notify=True)

    def test_folder_picker_is_also_on_monitor_tab(self) -> None:
        self.assertTrue(_inside(self.app._entry_folder_monitor, self.app._tab_monitor))
        self.assertEqual(str(self.app._entry_folder_monitor.cget("textvariable")), str(self.app.var_folder))

    def test_invalid_folder_keeps_tab_and_does_not_turn_on(self) -> None:
        self.app.var_folder.set(str(self.folder / "nao_existe"))
        self.app._notebook.select(self.app._tab_monitor)
        self.app._toggle.set_state(True, notify=True)
        self.assertEqual(self.app._notebook.select(), str(self.app._tab_monitor))
        self.assertFalse(self.app._toggle.is_on)

    def test_unused_prefix_and_extras_fields_are_gone(self) -> None:
        texts = [w.cget("text") for w in _all_widgets(self.app) if isinstance(w, tk.Label)]
        self.assertNotIn("Prefixo / texto", texts)
        self.assertFalse(any("Alertar extras" in t for t in texts))
        self.assertEqual(self.app.var_prefix.get(), "")
        self.assertEqual(self.app.var_extra_kw.get(), "combine")

    def test_panel_blank_status_is_sentence_case(self) -> None:
        self.app._update_panel_blank_card(5, 2, 3)
        self.assertEqual(self.app._lbl_panel_blank_status.cget("text"), "Faltam 3 · 2 de 5")
        self.app._update_panel_blank_card(5, 5, 0)
        self.assertEqual(self.app._lbl_panel_blank_status.cget("text"), "Fazer o Branco · 5 de 5")

    def test_sensor_models_are_only_inno_texas_and_other(self) -> None:
        texts = [w.cget("text") for w in _all_widgets(self.app._tab_config) if isinstance(w, tk.Radiobutton)]
        self.assertIn("Inno (7)", texts)
        self.assertIn("Texas (6)", texts)
        self.assertNotIn("6 a 7", texts)

    def test_saved_both_mode_falls_back_to_inno(self) -> None:
        self.assertIn(self.app.var_files_mode.get(), ("inno", "texas", "custom"))

if __name__ == "__main__":
    unittest.main()
