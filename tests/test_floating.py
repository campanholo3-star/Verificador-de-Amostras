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

    def test_blank_box_click_is_ignored_before_limit(self) -> None:
        clicks: list[int] = []
        widget = FloatingMonitorWidget(
            self.root, lambda: None, lambda x, y: None, on_confirm_blank=lambda: clicks.append(1)
        )
        try:
            widget.set_blank_state(3, 1, 2)
            widget._handle_blank_click()
            self.assertEqual(clicks, [])
            self.assertNotEqual(str(widget._btn_blank.cget("cursor")), "hand2")
            widget.set_blank_state(3, 3, 0)
            widget._handle_blank_click()
            self.assertEqual(clicks, [1])
            self.assertEqual(str(widget._btn_blank.cget("cursor")), "hand2")
        finally:
            widget.destroy()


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


    def test_previous_number_sits_below_its_caption(self) -> None:
        self._update(previous_sample="1001")
        self.widget.update_idletasks()
        self.assertEqual(self.widget._lbl_prev_caption.cget("text"), "Anterior")
        self.assertEqual(self.widget._lbl_prev.cget("text"), "1001")
        self.assertGreater(self.widget._lbl_prev_caption.winfo_rooty(), self.widget._lbl_curr_val.winfo_rooty())
        self.assertGreater(self.widget._lbl_prev.winfo_rooty(), self.widget._lbl_prev_caption.winfo_rooty())

    def test_history_button_disabled_without_history(self) -> None:
        self._update(previous_sample="-", history=())
        self.assertEqual(str(self.widget._btn_hist.cget("state")), "disabled")
        self._update(history=("1001", "1000"))
        self.assertEqual(str(self.widget._btn_hist.cget("state")), "normal")

    def test_history_list_is_most_recent_first_and_toggles(self) -> None:
        hist = ("1004", "1003", "1002")
        self._update(history=hist)
        self.widget._toggle_history()
        self.assertIsNotNone(self.widget._hist_popup)
        self.assertEqual(self.widget._hist_list.get(0, "end"), hist)
        self.widget._toggle_history()
        self.assertIsNone(self.widget._hist_popup)

    def test_history_shows_ten_rows_and_scrolls_when_more(self) -> None:
        self._update(history=tuple(f"{n:04d}" for n in range(1015, 1000, -1)))
        self.widget._toggle_history()
        self.widget.update_idletasks()
        self.assertEqual(int(self.widget._hist_list.cget("height")), 10)
        self.assertEqual(self.widget._hist_list.size(), 15)
        self.assertEqual(self.widget._hist_scroll.winfo_manager(), "pack")

    def test_history_with_few_items_shows_all_without_scroll(self) -> None:
        self._update(history=("1002", "1001", "1000"))
        self.widget._toggle_history()
        self.widget.update_idletasks()
        self.assertEqual(int(self.widget._hist_list.cget("height")), 3)
        self.assertEqual(self.widget._hist_scroll.winfo_manager(), "")

    def test_open_history_refreshes_on_update(self) -> None:
        self._update(history=("1001", "1000"))
        self.widget._toggle_history()
        self._update(history=("1002", "1001", "1000"))
        self.assertEqual(self.widget._hist_list.get(0, "end"), ("1002", "1001", "1000"))

    def test_history_popup_closes_when_widget_is_destroyed(self) -> None:
        self._update(history=("1001",))
        self.widget._toggle_history()
        popup = self.widget._hist_popup
        self.widget.destroy()
        self.assertFalse(popup.winfo_exists())
        self.widget = FloatingMonitorWidget(self.root, lambda: None, lambda x, y: None)

    def test_total_samples_text(self) -> None:
        self._update(completed_count=7)
        self.assertEqual(self.widget._lbl_meta.cget("text"), "Total de amostras: 7")
        self._update(completed_count=1)
        self.assertEqual(self.widget._lbl_meta.cget("text"), "Total de amostras: 1")

    def test_total_is_below_error_actions(self) -> None:
        self._update(has_error=True, extra_count=0, has_repeat_problem=True, completed_count=3)
        self.widget.update_idletasks()
        self.assertTrue(self.widget._btn_repeat.winfo_ismapped())
        self.assertTrue(self.widget._lbl_meta.winfo_ismapped())
        self.assertGreater(self.widget._lbl_meta.winfo_rooty(), self.widget._btn_repeat.winfo_rooty())

    def test_files_total_is_number_with_caption_beside_blank_box(self) -> None:
        self._update(total_folder_files=14, blank_interval=10, blank_since=2, blank_remaining=8)
        self.widget.update_idletasks()
        self.assertEqual(self.widget._lbl_files.cget("text"), "14")
        self.assertEqual(self.widget._lbl_files_caption.cget("text"), "T. arquivos")
        blank = self.widget._btn_blank
        self.assertGreaterEqual(self.widget._lbl_files.winfo_rootx(), blank.winfo_rootx() + blank.winfo_width())
        self.assertGreater(self.widget._lbl_files_caption.winfo_rooty(), self.widget._lbl_files.winfo_rooty())

    def test_secondary_info_is_large_enough_to_read(self) -> None:
        self._update()
        self.assertGreaterEqual(self._font_size(self.widget._lbl_prev), 14)
        self.assertGreaterEqual(self._font_size(self.widget._lbl_prev_caption), 10)
        self.assertGreaterEqual(self._font_size(self.widget._lbl_meta), 11)
        self.assertGreaterEqual(self._font_size(self.widget._lbl_files), 14)
        self.assertGreaterEqual(self._font_size(self.widget._lbl_files_caption), 10)
    def test_repeat_is_green_and_ignore_is_red_side_by_side(self) -> None:
        self._update(has_error=True, has_repeat_problem=True, show_fix_button=True, status_text="Erro: Amostra incompleta")
        self.widget.update_idletasks()
        repeat, ignore = self.widget._btn_repeat, self.widget._btn_fix
        self.assertEqual(ignore.cget("text"), "Ignorar")
        self.assertEqual(repeat.cget("text"), "Repetir")
        self.assertEqual(repeat.cget("bg"), "#16A34A")
        self.assertEqual(ignore.cget("bg"), "#DC2626")
        self.assertTrue(repeat.winfo_ismapped() and ignore.winfo_ismapped())
        self.assertGreater(ignore.winfo_rootx(), repeat.winfo_rootx())
        self.assertEqual(ignore.winfo_rooty(), repeat.winfo_rooty())

    def test_panel_button_fills_its_column(self) -> None:
        self._update()
        self.widget.update_idletasks()
        self.assertGreaterEqual(self.widget._btn_open.winfo_width(), self.widget._right_col.winfo_width() - 2)

    def test_blank_title_is_never_clipped(self) -> None:
        for kwargs in (
            dict(blank_interval=100, blank_since=1, blank_remaining=99),
            dict(blank_interval=10, blank_since=10, blank_remaining=0),
        ):
            self._update(**kwargs)
            self.widget.update_idletasks()
            title = self.widget._lbl_blank_title
            self.assertGreaterEqual(title.winfo_width(), title.winfo_reqwidth(), title.cget("text"))
            blank = self.widget._btn_blank
            self.assertLessEqual(
                blank.winfo_rootx() + blank.winfo_width(), self.widget.winfo_rootx() + self.widget.winfo_width()
            )

    def test_current_and_status_columns_are_close(self) -> None:
        self._update()
        self.widget.update_idletasks()
        curr, status = self.widget._curr_col, self.widget._status_col
        self.assertLessEqual(curr.winfo_width(), self.widget._px(170))
        gap = status.winfo_rootx() - (curr.winfo_rootx() + curr.winfo_width())
        self.assertLessEqual(gap, self.widget._px(20))

if __name__ == "__main__":
    unittest.main()
