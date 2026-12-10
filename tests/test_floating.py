import tkinter as tk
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


if __name__ == "__main__":
    unittest.main()
