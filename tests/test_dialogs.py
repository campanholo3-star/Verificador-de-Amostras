import tkinter as tk
import unittest
from typing import Callable

from sample_monitor.dialogs import (
    ConfirmBlankDialog,
    ConfirmCombineDialog,
    ConfirmDialog,
    ConfirmRepeatDialog,
    ConfirmRepeatManyDialog,
    ConfirmResetDialog,
)


class ConfirmDialogTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest(f"Tk indisponivel: {exc}")
        self.root.geometry("300x200+50+50")

    def tearDown(self) -> None:
        self.root.destroy()

    def _open(self, factory: Callable[[tk.Misc], ConfirmDialog], action: str) -> bool:
        """Abre o diálogo (modal), executa `action` nele depois de 50 ms e devolve `confirmed`."""
        holder: list[ConfirmDialog] = []

        def act() -> None:
            dialog = next(w for w in self.root.winfo_children() if isinstance(w, ConfirmDialog))
            holder.append(dialog)
            if action == "close":
                dialog.tk.call(dialog.protocol("WM_DELETE_WINDOW"))
            else:
                getattr(dialog, action)()

        self.root.after(50, act)
        dialog = factory(self.root)
        return dialog.confirmed

    def test_reset_dialog_yes(self) -> None:
        self.assertTrue(self._open(lambda m: ConfirmResetDialog(m), "_choose_yes"))

    def test_repeat_dialog_yes(self) -> None:
        self.assertTrue(self._open(lambda m: ConfirmRepeatDialog(m, "1003", 2, "3"), "_choose_yes"))

    def test_combine_dialog_yes(self) -> None:
        self.assertTrue(
            self._open(lambda m: ConfirmCombineDialog(m, ("a_combine.csv", "b_combine.csv")), "_choose_yes")
        )

    def test_blank_dialog_yes(self) -> None:
        self.assertTrue(self._open(lambda m: ConfirmBlankDialog(m, 15, 15), "_choose_yes"))

    def test_no_returns_false(self) -> None:
        self.assertFalse(self._open(lambda m: ConfirmBlankDialog(m, 15, 15), "_choose_no"))

    def test_closing_window_returns_false(self) -> None:
        self.assertFalse(self._open(lambda m: ConfirmResetDialog(m), "close"))

    def test_combine_dialog_lists_at_most_six_names(self) -> None:
        names = tuple(f"{i}_combine.csv" for i in range(9))
        texts: list[str] = []

        def act() -> None:
            dialog = next(w for w in self.root.winfo_children() if isinstance(w, ConfirmDialog))
            texts.extend(
                lbl.cget("text") for lbl in dialog.winfo_children()[0].winfo_children()
                if isinstance(lbl, tk.Label)
            )
            dialog._choose_no()

        self.root.after(50, act)
        ConfirmCombineDialog(self.root, names)
        body = "\n".join(texts)
        self.assertIn("5_combine.csv", body)
        self.assertNotIn("6_combine.csv", body)
        self.assertIn("mais 3", body)


    def test_dialog_is_visible_when_master_is_minimized(self) -> None:
        """Repetir/Excluir/Branco partem da caixa flutuante: o painel pode estar minimizado."""
        self.root.update()
        self.root.iconify()
        self.root.update()
        seen: list[tuple[int, bool]] = []

        def act() -> None:
            dialog = next(w for w in self.root.winfo_children() if isinstance(w, ConfirmDialog))
            seen.append((dialog.winfo_viewable(), bool(dialog.attributes("-topmost"))))
            dialog._choose_yes()

        self.root.after(250, act)
        dialog = ConfirmRepeatDialog(self.root, "1003", 2, "3")
        self.assertEqual(seen, [(1, True)])
        self.assertTrue(dialog.confirmed)

    def test_dialog_stays_above_topmost_floating_box(self) -> None:
        seen: list[bool] = []

        def act() -> None:
            dialog = next(w for w in self.root.winfo_children() if isinstance(w, ConfirmDialog))
            seen.append(bool(dialog.attributes("-topmost")))
            dialog._choose_no()

        self.root.after(100, act)
        ConfirmBlankDialog(self.root, 3, 3)
        self.assertEqual(seen, [True])

    def test_repeat_many_dialog_lists_samples(self) -> None:
        texts: list[str] = []

        def act() -> None:
            dialog = next(w for w in self.root.winfo_children() if isinstance(w, ConfirmDialog))
            for label in dialog.winfo_children()[0].winfo_children():
                if isinstance(label, tk.Label):
                    texts.append(label.cget("text"))
            dialog._choose_yes()

        self.root.after(80, act)
        dialog = ConfirmRepeatManyDialog(self.root, (("1001", 1), ("1003", 2)), "3")
        self.assertTrue(dialog.confirmed)
        joined = "\n".join(texts)
        self.assertIn("2 amostras", joined)
        self.assertIn("1001", joined)
        self.assertIn("1003", joined)

if __name__ == "__main__":
    unittest.main()
