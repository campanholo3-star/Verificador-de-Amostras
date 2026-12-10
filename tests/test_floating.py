import tkinter as tk
import tkinter.font as tkfont
import unittest

from sample_monitor.ui_floating import FloatingMonitorWidget


class FloatingBlankTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest(f"Tk indisponivel: {exc}")
        self.root.withdraw()
        self.widget = FloatingMonitorWidget(self.root, lambda: None, lambda x, y: None)

    def tearDown(self) -> None:
        self.widget.destroy()
        self.root.destroy()

    def test_ok_button_visible_at_limit(self) -> None:
        self.widget.set_blank_state(15, 15, 0)
        self.widget.update()
        ok = self.widget._btn_blank_ok
        self.assertTrue(ok.winfo_ismapped())
        self.assertLessEqual(
            ok.winfo_x() + ok.winfo_width(), self.widget._blank_vals_row.winfo_width()
        )

    def test_ok_button_hidden_before_limit(self) -> None:
        self.widget.set_blank_state(15, 3, 12)
        self.widget.update()
        self.assertFalse(self.widget._btn_blank_ok.winfo_ismapped())

    def test_disabled_interval_hides_blank_block(self) -> None:
        self.widget.set_blank_state(15, 15, 0)
        self.widget.update()
        self.widget.set_blank_state(0, 0, 0)
        self.widget.update()
        self.assertFalse(self.widget._btn_blank.winfo_ismapped())


class FloatingLayoutTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest(f"Tk indisponivel: {exc}")
        self.root.withdraw()
        self.widget = FloatingMonitorWidget(self.root, lambda: None, lambda x, y: None)

    def tearDown(self) -> None:
        self.widget.destroy()
        self.root.destroy()

    def _font_size(self, widget: tk.Misc) -> int:
        return int(tkfont.Font(root=self.root, font=widget.cget("font")).actual()["size"])

    def _all_widgets(self, parent: tk.Misc) -> list[tk.Misc]:
        found: list[tk.Misc] = []
        for child in parent.winfo_children():
            found.append(child)
            found.extend(self._all_widgets(child))
        return found

    def _update(self, **overrides: object) -> None:
        args: dict[str, object] = dict(
            current_sample="1002",
            previous_sample="1001",
            file_count=3,
            expected_label="3",
            total_folder_files=9,
            has_error=False,
            extra_count=0,
            status_text="Em sequência · 2 concluídas",
        )
        args.update(overrides)
        self.widget.update_state(**args)  # type: ignore[arg-type]
        self.widget.update()

    def test_no_font_below_9pt(self) -> None:
        self._update()
        small = []
        for w in self._all_widgets(self.widget):
            try:
                spec = w.cget("font")
            except tk.TclError:
                continue
            if self._font_size(w) < 9:
                small.append((w.winfo_class(), spec))
        self.assertEqual(small, [])

    def test_window_is_opaque(self) -> None:
        self.assertEqual(float(self.widget.attributes("-alpha")), 1.0)

    def test_hero_sample_font_at_least_28pt(self) -> None:
        self.assertGreaterEqual(self._font_size(self.widget._lbl_curr_val), 28)

    def test_error_action_button_is_prominent(self) -> None:
        self._update(has_error=True, extra_count=1, status_text="Erro: 1 arquivo combine na pasta")
        button = self.widget._btn_del_combine
        self.assertTrue(button.winfo_ismapped())
        self.assertGreaterEqual(self._font_size(button), 10)

    def test_long_status_text_is_not_truncated(self) -> None:
        text = "Erro: amostra fora de ordem na sequência 1002"
        self._update(has_error=True, status_text=text)
        self.assertEqual(self.widget._lbl_status.cget("text"), text)

    def test_blank_bar_is_proportional(self) -> None:
        self.widget.set_blank_state(10, 5, 5)
        self.assertEqual(self.widget._blank_bar.coords(self.widget._blank_bar_fill)[2], 60)
        self.widget.set_blank_state(10, 12, 0)
        self.assertEqual(self.widget._blank_bar.coords(self.widget._blank_bar_fill)[2], 120)

    def test_error_and_blank_due_show_both_actions(self) -> None:
        self._update(has_error=True, extra_count=1, status_text="Erro: 1 arquivo combine na pasta")
        self.widget.set_blank_state(3, 3, 0)
        self.widget.update()
        self.assertTrue(self.widget._btn_del_combine.winfo_ismapped())
        self.assertTrue(self.widget._btn_blank_ok.winfo_ismapped())


if __name__ == "__main__":
    unittest.main()
